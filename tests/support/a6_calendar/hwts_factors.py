# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare four independent A6 changes against the same full-HWTS control."""

import argparse
import copy
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean

import exit_poll as poll
import field_hscb as field
import full_calendar as full
import hscb_limits as limits
import hwts_compare as hwts
import lowlat
import mixed_suite as mixed
from hscb_suite_report import save_json, write_report
from peer_ipc0 import fingerprint, read_json

CHAIN, LOW = full.CHAIN, full.LOW
CASES = {CHAIN: "BFSI", LOW: "BFVIR"}
BACKEND = full.MODES["F"]
PROBES = {"F": "Off", "S": "Stage", "I": "Preload", "R": "SampleProgress"}
BUDGETS = {f"{name}/schedule.bin" for name in lowlat.PASSES}
CORE = "lib/" + poll.CORE


def specialize(code, arm):
    original = "inline constexpr auto calendar_probe = A6CalendarProbe::Off;"
    if arm not in PROBES or code.count(original) != 1:
        raise ValueError("Expected the unmodified calendar probe selector")
    return code.replace(original, original.replace("::Off;", f"::{PROBES[arm]};"))


def vector_rows(rows):
    # Keep the frozen max(V0,V1) orchestrator. Cap only the second budget.
    return [row._replace(v1=min(row.v1, row.v0)) for row in rows]


def compile_probe(folder, arm):
    image, header = poll.compile_core(folder, "C", backend=BACKEND, specialize=lambda src: specialize(src, arm))
    expected = specialize(poll.overlay((poll.REPO / poll.HEADER).read_text(encoding="utf-8"), "C"), arm)
    if fingerprint(header) != hashlib.sha256(expected.encode()).hexdigest():
        raise ValueError("Device header does not match the selected control")
    return image, header


def load_source(base):
    previous = read_json(base / "full.json")
    original = previous["arms"]["F"]
    for case in CASES:
        if mixed.manifest_hash(base / "F", case) != original["packages"][case]:
            raise ValueError("Select the original full-calendar F packages")
    low = full.package(base, "F", LOW)
    data = read_json(low / "build.json")
    chain = limits._read_prepared(full.package(base, "F", CHAIN), backend=BACKEND)
    if (
        data["revision"] != previous["revision"]
        or data["runtime"] != chain["runtime_receipt"]
        or data["runtime"]["pto_isa_pin"] != (poll.REPO / "pto_isa.pin").read_text().strip()
        or data["inputs"] != lowlat.files(lowlat.SOURCE)
        or data["files"] != lowlat.files(low)
        or data["files"][lowlat.NATIVE_RUNNER] != chain["runner_sha256"]
        or chain["case"]["case"] != CHAIN
        or poll.text_digest(low / CORE) != original["text"]
    ):
        raise ValueError("Changed F inputs, runtime, runner or PTO-ISA pin")
    return previous["revision"], {CHAIN: chain, LOW: data}


def validate_delta(case, arm, reference, files):
    changed = {p for p in reference.keys() | files.keys() if reference.get(p) != files.get(p)}
    if arm == "B":
        expected = {CORE} if files[CORE] != reference[CORE] else set()
    elif arm == "V":
        expected = BUDGETS
    else:
        expected = {CORE} if arm != "F" else set()
    if changed != expected:
        raise ValueError(f"{case}/{arm}: unexpected changed files {sorted(changed)}")


def check_package(root, arm, case):
    dest = full.package(root, arm, case)
    if case == LOW:
        return lowlat.verify(dest, BACKEND)
    return limits._read_prepared(dest, backend=BACKEND)


def write_package(src, dest, case, arm, original, receipt, image):
    shutil.copytree(src, dest)
    data = copy.deepcopy(original)
    shutil.copyfile(image, dest / CORE)
    data["files"][CORE] = receipt["runtime_sha256"][poll.CORE]
    if case == CHAIN:
        data["runtime_receipt"] = receipt
        save_json(dest / "a6-runtime.json", receipt)
        save_json(dest / limits.PREPARED_MANIFEST, data)
        return
    if arm == "V":
        rows, _, _ = lowlat.schedule()
        for name in BUDGETS:
            if (dest / name).read_bytes() != lowlat.pack(rows):
                raise ValueError(f"Unexpected frozen schedule in {name}")
            (dest / name).write_bytes(lowlat.pack(vector_rows(rows)))
            data["files"][name] = fingerprint(dest / name)
    data.update(runtime=receipt, revision=lowlat.revision(), frozen_revision=original["revision"])
    save_json(dest / "build.json", data)


def check_matrix(root, matrix):
    if matrix["revision"] != lowlat.revision():
        raise ValueError("Use the original comparison checkout")
    for case, arms in CASES.items():
        reference = check_package(root, "F", case)["files"]
        for arm in arms:
            expected = matrix["arms"][arm]["packages"][case]
            if mixed.manifest_hash(root / arm, case) != expected:
                raise ValueError(f"{case}/{arm}: changed package manifest")
            data = check_package(root, arm, case)
            validate_delta(case, arm, reference, data["files"])
            if arm == "V":
                rows, _, _ = lowlat.schedule()
                packed = lowlat.pack(vector_rows(rows))
                if any((full.package(root, arm, case) / name).read_bytes() != packed for name in BUDGETS):
                    raise ValueError("Expected V0-only budgets")


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    if root.is_relative_to(base) or base.is_relative_to(root):
        raise ValueError("Use an output independent of full-calendar")
    original, packages = load_source(base)
    source_stamp = _runtime_source_stamp(poll.REPO)
    if not source_stamp:
        raise ValueError("Missing source identity")
    path = root / "factors.json"
    root.mkdir(parents=True, exist_ok=True)
    if path.exists():
        saved = read_json(path)
        if saved["baseline"] != original or saved["source"] != source_stamp:
            raise ValueError("Source or baseline changed, select a new directory")
        check_matrix(root, saved)
        print("READY: chain B/F/S/I, Lowlat B/F/V/I/R")
        return
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        data = {}
        for arm in ["B", *PROBES, "V"]:
            print("Preparing", arm, flush=True)
            receipt = copy.deepcopy(packages[LOW]["runtime"])
            if arm == "B":
                image = full.package(base, "F", LOW) / CORE
            elif arm == "V":
                image = full.package(stage, "F", LOW) / CORE
                receipt = read_json(full.package(stage, "F", LOW) / "build.json")["runtime"]
            else:
                image, header = compile_probe(stage / "compile" / arm, arm)
                receipt["base_runtime_source_sha256"] = source_stamp
                receipt["override_sha256"] = {poll.HEADER.as_posix(): fingerprint(header)}
                receipt["runtime_sha256"][poll.CORE] = fingerprint(image)
                receipt["revision"] = lowlat.revision()
            cases = [case for case, arms in CASES.items() if arm in arms]
            for case in cases:
                src = full.package(base, "F", case)
                dest = full.package(stage, arm, case)
                write_package(src, dest, case, arm, packages[case], receipt, image)
            info = hwts.disassembly(full.package(stage, arm, cases[0]), "P", inspect_preload=True)
            if bool(info["preload_sites"]) != (arm == "I"):
                raise ValueError(f"{arm}: unexpected PRELOAD instructions")
            data[arm] = dict(packages={c: mixed.manifest_hash(stage / arm, c) for c in cases}, **info)
            print(arm, info["text"][:12], flush=True)
        if len({data[arm]["text"] for arm in PROBES}) != len(PROBES) or data["F"]["text"] != data["V"]["text"]:
            raise ValueError("The isolated AICore variants did not specialize as expected")
        matched = data["F"]["text"] == read_json(base / "full.json")["arms"]["F"]["text"]
        matrix = dict(revision=lowlat.revision(), baseline=original, source=source_stamp, arms=data, matched=matched)
        check_matrix(stage, matrix)
        for arm in data:
            (stage / arm).rename(root / arm)
        save_json(path, matrix)
    print("READY: chain B/F/S/I, Lowlat B/F/V/I/R")


def one(root, case, arm, stage):
    matrix = read_json(root / "factors.json")
    if matrix["revision"] != lowlat.revision() or arm not in CASES[case]:
        raise ValueError("Unexpected checkout or comparison arm")
    full.one(root, case, arm, stage, matrix=matrix, control="F")


def verify_plans(case, arms):
    control = arms["F"]["trace"]
    expected = (5, 1, [0, 0, 5, 0]) if case == CHAIN else (367, 29, [1, 175, 191, 0])
    binding = control["bind"]
    if (binding["barriers"], binding["groups"], binding["kinds"]) != expected:
        raise ValueError(f"{case}: unexpected HWTS binding {binding}")
    for arm, result in arms.items():
        trace = result["trace"]
        if trace["order"] != control["order"] or trace["bind"] != binding:
            raise ValueError(f"{case}/{arm}: different lane order, plan, or binding")
        if case == LOW and any(r["hscb_waits"] != 17628 for r in trace["rounds"]):
            raise ValueError(f"{case}/{arm}: changed Lowlat HSCB waits")


def collect(root, device, *, submit):
    matrix = read_json(root / "factors.json")
    check_matrix(root, matrix)
    queue = field.select_queue(device) if submit else None
    cohort, results = {}, {}
    for case, order in CASES.items():
        arms = {k: {} for k in order}
        for stage in full.STAGES:
            for arm in order[::-1] if stage == "reverse" else order:
                print(case, arm, stage, flush=True)
                args = (root, case, arm, stage, matrix, device, cohort)
                step = full.read_step(*args, control="F")
                if step is None and submit:
                    folder = full.step_dir(root, case, arm, stage)
                    if folder.exists():
                        raise ValueError(f"Incomplete or interrupted task, preserve {folder}")
                    field.submit(
                        queue,
                        device,
                        [sys.executable, str(Path(__file__).resolve()), "one", str(root), case, arm, stage],
                    )
                    step = full.read_step(*args, control="F")
                if step is None:
                    raise ValueError(f"Missing {case}/{arm}/{stage}")
                if stage != "trace" and step["bind"] != arms[arm]["trace"]["bind"]:
                    raise ValueError(f"{case}/{arm}: different L0 and L2 bindings")
                arms[arm][stage] = step
            if stage == "trace":
                verify_plans(case, arms)
        results[case] = arms
        save_json(root / "details.json", dict(manifest=matrix, cohort=cohort, cases=results))
        write_report(root / "feedback.md", summary(matrix, cohort["board"], results))
    print((root / "feedback.md").read_text(encoding="utf-8"))


def summary(matrix, board, results):
    status = "一致" if matrix["matched"] else "不同"
    lines = [
        f"# A6 HWTS 单项对照 · {matrix['revision'][:10]} · {board['soc']} · 设备 {board['device']}",
        "",
        f"单位 µs，关闭在线 PGO。B 复用 {matrix['baseline'][:10]} 的 F，F 为本次重编对照，B/F 设备代码段{status}。",
        "S 提前准备整核调用，V 使用 V0 时长，I 预取 kernel 指令，R 降低进度检查频率。",
        "负差表示比本次 F 更快。正反序各 10 轮，L2 单独采集。",
    ]
    for case, arms in results.items():
        order = CASES[case]
        lines += [
            "",
            f"## {case}",
            "",
            f"L0 顺序 {order} / {order[::-1]}。逐核任务顺序、绑定和正确性核对通过。",
            "",
            "| 组 | AICore 正序 / 逆序 | AICore 均值 / P50 / P95 | Device 均值 | 相对 F 正序 / 逆序 | 相对 F 均值 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        samples = {
            a: [[r["aicore_us"] for r in rec[k]["samples"]] for k in ("forward", "reverse")] for a, rec in arms.items()
        }
        base = list(map(mean, samples["F"]))
        for a, runs in samples.items():
            x, y = map(mean, runs)
            dx, dy = x - base[0], y - base[1]
            diff = (dx + dy) / 2
            note = "，方向不一致或持平" if a != "F" and dx * dy <= 0 else ""
            wall = mean(r["device_us"] for k in ("forward", "reverse") for r in arms[a][k]["samples"])
            lines.append(
                f"| {a} | {x:.3f} / {y:.3f} | {hwts.describe(runs[0] + runs[1])} | {wall:.3f} | "
                f"{dx:+.3f} / {dy:+.3f} | {diff:+.3f}（{diff / mean(base):+.2%}）{note} |"
            )
        lines += [
            "",
            "| 组 | L2 核窗口 / 全卡空白 / 关键路径下界 | HWTS 位置 / HSCB 组 | HWTS / HSCB 等待事件"
            " | 窗口行/轮 | PRELOAD 位置 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        traces = {a: v["trace"]["rounds"] for a, v in arms.items()}
        for a, rows in traces.items():
            binding = arms[a]["trace"]["bind"]
            avg = {
                k: mean(r[k] for r in rows)
                for k in ("window_us", "blank_us", "critical_us", "hwts_waits", "hscb_waits", "prebound")
            }
            lines.append(
                f"| {a} | {avg['window_us']:.3f} / {avg['blank_us']:.3f} / {avg['critical_us']:.3f} | "
                f"{binding['barriers']} / {binding['groups']} | {avg['hwts_waits']:.1f} / {avg['hscb_waits']:.1f} | "
                f"{avg['prebound']:.1f} | {matrix['arms'][a]['preload_sites']} |"
            )
        lines.append("")
        if case == CHAIN:
            lines.append("S 的整核预绑定仅在 L0 尝试。L2 窗口行数只反映执行中的批量绑定。")
            lines.append("")
            for a, rows in traces.items():
                edges = " / ".join(f"{mean(v):.3f}" for v in zip(*(r["gaps_us"] for r in rows), strict=True))
                lower = mean(r["lower_us"] for r in rows)
                model = mean(r["model_us"] for r in rows)
                lines.append(
                    f"- {a} 五处间隔 {edges}，零间隙下界 {lower:.3f}，1 µs 模型 {model:.3f}，"
                    f"L0 偏差 {mean(map(mean, samples[a])) / model - 1:+.2%}"
                )
        else:
            for a, rows in traces.items():
                gaps = [gap for row in rows for gap in row["gaps_us"]]
                lines.append(f"- {a} 投影间隔均值 / P50 / P95 {hwts.describe(gaps)}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "one", "collect", "report"):
        cmd = actions.add_parser(name)
        cmd.add_argument("root", type=Path)
        if name == "prepare":
            cmd.add_argument("base", type=Path)
        elif name == "one":
            cmd.add_argument("case", choices=CASES)
            cmd.add_argument("arm", choices="BFSIVR")
            cmd.add_argument("stage", choices=full.STAGES)
        else:
            cmd.add_argument("--device", type=int, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.base.resolve(strict=True))
    elif args.action == "one":
        one(root, args.case, args.arm, args.stage)
    else:
        collect(root, args.device, submit=args.action == "collect")


if __name__ == "__main__":
    main()
