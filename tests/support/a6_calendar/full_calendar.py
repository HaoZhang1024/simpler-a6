# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Measure the whole A6 calendar with and without HWTS on identical replay inputs."""

import argparse
import copy
import os
import platform
import re
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean, median

import field_hscb as field
import fixed_compare
import full_hwts_evidence
import grid_bounds
import hscb_limits as limits
import hwts_compare as hwts
import lowlat
import mixed_suite as mixed
import waitspr
from hscb_suite_report import save_json, write_report
from peer_ipc0 import read_json
from waitspr_audit import count_info

MODES = {"W": "hscb-mixed-waitspr", "D": "hscb-direct", "F": "hscb-direct-hwts"}
CHAIN, LOW = limits.FULL_WAVE, mixed.LOW
CASES = {CHAIN: "DF", LOW: "WDF"}
STAGES = ("trace", "forward", "reverse")
BINDING = re.compile(
    r"A6 direct calendar: mode=(\d+) barriers=(\d+) groups=(\d+) slots=(\d+) "
    r"cube=(\d+) vector=(\d+) mix=(\d+) bridges=(\d+)"
)


def package(root, arm, case):
    return mixed.package(root / arm, case)


def make_arm(base, stage, arm, low, chain):
    previous = package(base, "W", LOW)
    target = mixed.package(stage, LOW)
    if arm == "W":
        shutil.copytree(previous, target)
        save_json(target / "build.json", dict(low, revision=lowlat.revision(), frozen_revision=low["revision"]))
        return
    work = stage.parent
    built = hwts.prepare_runtime(previous, low, work, MODES[arm])
    target.parent.mkdir(parents=True)
    built.rename(target)
    receipt = read_json(target / "build.json")["runtime"]
    case = mixed.package(stage, CHAIN)
    shutil.copytree(package(base, "W", CHAIN), case)
    data = copy.deepcopy(chain)
    for name, digest in receipt["runtime_sha256"].items():
        key = "lib/" + name
        shutil.copyfile(target / key, case / key)
        data["files"][key] = digest
    data["runtime_receipt"] = receipt
    save_json(case / "a6-runtime.json", receipt)
    save_json(case / limits.PREPARED_MANIFEST, data)


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    if root.is_relative_to(base):
        raise ValueError("Use a separate output directory for the whole-graph comparison")
    _, low = hwts.frozen(base)
    source = read_json(base / "matrix.json")
    chain = limits._read_prepared(package(base, "W", CHAIN), backend=MODES["W"])
    if (
        mixed.manifest_hash(base / "W", CHAIN) != source["arms"]["W"]["packages"][CHAIN]
        or chain["case"]["case"] != CHAIN
        or chain["runtime_receipt"] != low["runtime"]
        or chain["runner_sha256"] != low["files"][lowlat.NATIVE_RUNNER]
    ):
        raise ValueError("Use the matching Lowlat and six-stage W packages")
    stamp = _runtime_source_stamp(hwts.REPO)
    if not stamp:
        raise ValueError("Missing runtime source stamp")
    root.mkdir(parents=True, exist_ok=True)
    arms = {}
    for arm, backend in MODES.items():
        target = root / arm
        if not target.exists():
            print(f"Preparing {arm} {backend}", flush=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                stage = Path(tmp) / "packages"
                make_arm(base, stage, arm, low, chain)
                stage.rename(target)
        data = lowlat.verify(package(root, arm, LOW), backend)
        receipt = data["runtime"]
        if (
            mixed.inputs(data["files"]) != mixed.inputs(low["files"])
            or receipt["override_sha256"] != low["runtime"]["override_sha256"]
            or receipt["pto_isa_pin"] != low["runtime"]["pto_isa_pin"]
        ):
            raise ValueError(f"{arm}: changed application, PTO-ISA or EXIT interval")
        if arm == "W":
            if data["files"] != low["files"] or receipt != low["runtime"]:
                raise ValueError("Changed W baseline")
        else:
            record = limits._read_prepared(package(root, arm, CHAIN), backend=backend)
            if (
                mixed.inputs(record["files"]) != mixed.inputs(chain["files"])
                or record["case"] != chain["case"]
                or record["runtime_receipt"] != receipt
                or receipt["base_runtime_source_sha256"] != stamp
            ):
                raise ValueError(f"{arm}: wrong six-stage package or stale runtime")
        image = hwts.disassembly(package(root, arm, LOW), "P" if arm == "F" else "W")
        arms[arm] = dict(
            packages={c: mixed.manifest_hash(target, c) for c, order in CASES.items() if arm in order}, **image
        )
        print(arm, image["text"][:12], flush=True)
    if len({record["text"] for record in arms.values()}) != len(arms):
        raise ValueError("Expected distinct device images")
    manifest = dict(revision=lowlat.revision(), baseline=source["revision"], arms=arms)
    path = root / "full.json"
    if path.exists() and read_json(path) != manifest:
        raise ValueError("Different comparison already present, choose a new output")
    save_json(path, manifest)
    print("READY: six-stage D/F, Lowlat W/D/F", flush=True)


def verify(root):
    matrix = read_json(root / "full.json")
    if matrix["revision"] != lowlat.revision():
        raise ValueError("Use the original whole-calendar checkout")
    for case, order in CASES.items():
        for arm in order:
            if mixed.manifest_hash(root / arm, case) != matrix["arms"][arm]["packages"][case]:
                raise ValueError(f"{arm}/{case}: manifest changed")
            check = lowlat.verify if case == LOW else limits._read_prepared
            check(package(root, arm, case), backend=MODES[arm])
    return matrix


def step_dir(root, case, arm, stage):
    return root / arm / "results" / case / stage


def counts(case, stage):
    if case == LOW:
        action = "l2" if stage == "trace" else "normal"
        return action, lowlat.WARMUP[action], lowlat.PASSES[action][1]
    return ("l2", 2, 10) if stage == "trace" else ("l0", 3, 10)


def one(root, case, arm, stage, *, matrix=None, control=None):
    waitspr.configure_logging()
    if matrix is None:
        if arm not in CASES[case]:
            raise ValueError("Unsupported full-calendar arm")
        matrix = read_json(root / "full.json")
    backend = MODES[control or arm]
    if mixed.manifest_hash(root / arm, case) != matrix["arms"][arm]["packages"][case]:
        raise ValueError("Wrong package or unsupported arm")
    out = step_dir(root, case, arm, stage)
    action, warmup, rounds = counts(case, stage)
    if case == CHAIN:
        limits.run_pass(package(root, arm, case), out, action, warmup, rounds, backend=backend, pgo_enabled=False)
        return
    out.mkdir(parents=True)
    info = dict(passed=False, host=platform.node(), log_environment={k: os.environ.get(k) for k in waitspr.LOG_ENV})
    try:
        lowlat.run(root / arm / LOW, action, info, backend=backend, output=out)
        info["passed"] = True
    finally:
        save_json(out / "feedback.json", info)


def binding(native, arm, count):
    if arm == "W":
        groups = mixed.bindings(native, "W")
        if len(groups) != 1:
            raise ValueError("Mixed W group counts")
        return dict(groups=next(iter(groups)), barriers=0, stamp=None, kinds=None)
    text = "\n".join(p.read_text(errors="replace") for p in (native / "rank0/host").glob("host.*.log"))
    rows = BINDING.findall(text)
    stamps = fixed_compare.STAMP.findall(text)
    if len(rows) != count or len(set(rows)) != 1 or len(stamps) != count or len(set(stamps)) != 1:
        raise ValueError(f"{arm}: incomplete or changing static calendar in {native}")
    mode, barriers, groups, slots, *kinds = map(int, rows[0])
    if (
        mode != {"D": 9, "F": 10}[arm]
        or not 0 < groups == slots <= 32
        or barriers != sum(kinds)
        or (barriers > 0) != (arm == "F")
    ):
        raise ValueError(f"{arm}: unexpected HWTS or HSCB binding {rows[0]}")
    return dict(groups=groups, barriers=barriers, stamp=stamps[0], kinds=kinds)


def read_step(root, case, arm, stage, matrix, device, cohort, *, control=None):
    mode = control or arm
    folder = step_dir(root, case, arm, stage)
    name, warmup, rounds = counts(case, stage)
    if case == CHAIN:
        done = limits._completed_passes(folder).get(name)
        if not done:
            return None
        native, info = done
        if info.get("pgo_enabled") is not False or info["build"] != read_json(
            package(root, arm, case) / limits.PREPARED_MANIFEST
        ):
            raise ValueError("Unexpected six-stage package or PGO setting")
    else:
        if not folder.exists():
            return None
        native = folder
        info = read_json(native / "feedback.json")
        if (
            not info["passed"]
            or info["action"] != name
            or info["pgo"] is not False
            or len(info["checks"]) != rounds
            or info["package"] != matrix["arms"][arm]["packages"][case]
            or info["backend"] != MODES[mode]
            or info["revision"] != matrix["revision"]
        ):
            raise ValueError(f"{arm}/{stage}: invalid Lowlat checks or changed inputs")
    identity = {k: info[k] for k in ("host", "board", "log_environment")}
    if (
        info["board"]["device"] != device
        or info["log_environment"] != waitspr.LOG_ENV
        or (info["warmup"], info["rounds"]) != (warmup, rounds)
        or (cohort and identity != cohort)
    ):
        raise ValueError(f"{case}/{arm}/{stage}: changed environment, device or sample count")
    if case == CHAIN:
        limits._verify_numeric(
            native, device, limits.LEVELS[name], warmup, rounds, info["build"]["case"], pgo_enabled=False
        )
    cohort.update(identity)
    bind = binding(native, mode, warmup + rounds)
    if stage != "trace":
        return dict(bind=bind, samples=limits.l0_samples(native / "rank0", warmup, rounds), info=count_info(native))
    return read_trace(native, case, mode, bind, warmup, rounds)


def read_trace(native, case, arm, bind, warmup, rounds):
    trace = full_hwts_evidence.analyze(native, case, warmup, rounds)
    if trace["groups"] != bind["groups"]:
        raise ValueError(f"{arm}: group count mismatch")
    for i, row in enumerate(trace["rounds"], warmup):
        if (row["hwts_waits"] > 0) != (arm == "F"):
            raise ValueError(f"{arm}: unexpected L2 barrier evidence")
        if case == CHAIN:
            target = 434 if arm == "D" else 108
            if trace["groups"] != 1 or row["terminal"][0]["target"] != target:
                raise ValueError(f"{arm}: expected one terminal group with target {target}")
            if arm == "D" and row["hscb_waits"] != 217:
                raise ValueError("Missing direct six-stage waits")
            if arm == "F" and (bind["barriers"] != 5 or row["hscb_waits"] != 0):
                raise ValueError("Expected all five transitions on HWTS")
            plan = grid_bounds.analyze_round(limits._round_trace(native / "rank0", i), limits.FULL_WAVE_CASE, 1)
            if "lower_ticks" not in plan["zero_gap"] or "ticks" not in plan["fixed_worker_1us"]:
                raise ValueError(
                    f"{arm}: unavailable chain model: {plan['zero_gap'].get('reason', '')} "
                    f"{plan['fixed_worker_1us'].get('reason', '')}"
                )
            row["lower_us"] = plan["zero_gap"]["lower_ticks"] * grid_bounds.QUANTUM_NS / 1000
            row["model_us"] = plan["fixed_worker_1us"]["ticks"] * grid_bounds.QUANTUM_NS / 1000
    if arm == "W":
        for row in trace["rounds"]:
            row.update(prebound=None, proj_prebound=None)
    return dict(bind=bind, **trace)


def collect(root, device, *, submit):
    matrix = verify(root)
    queue = field.select_queue(device) if submit else None
    results = {}
    cohort = {}
    for case, arms in CASES.items():
        results[case] = {a: {} for a in arms}
        for stage in STAGES:
            for arm in arms[::-1] if stage == "reverse" else arms:
                print(case, stage, arm, flush=True)
                result = read_step(root, case, arm, stage, matrix, device, cohort)
                if result is None and submit:
                    field.submit(
                        queue,
                        device,
                        [sys.executable, str(Path(__file__).resolve()), "one", str(root), case, arm, stage],
                    )
                    result = read_step(root, case, arm, stage, matrix, device, cohort)
                if result is None:
                    raise ValueError(f"Missing {case}/{arm}/{stage}")
                arm_data = results[case][arm]
                if stage != "trace" and result["bind"] != arm_data["trace"]["bind"]:
                    raise ValueError(f"{case}/{arm}: L0 and L2 binding mismatch")
                arm_data[stage] = result
            if stage == "trace":
                verify_plans(results[case])
        save_json(root / "details.json", dict(cohort=cohort, manifest=matrix, cases=results))
        write_report(root / "feedback.md", summary(matrix, cohort["board"], results))
    print((root / "feedback.md").read_text(encoding="utf-8"))


def verify_plans(arms):
    if len({r["trace"]["order"] for r in arms.values()}) != 1:
        raise ValueError("Different per-worker execution sequences")
    if arms["D"]["trace"]["bind"]["stamp"][0] != arms["F"]["trace"]["bind"]["stamp"][0]:
        raise ValueError("Different static placements before barrier planning")


def summary(matrix, board, results):
    lines = [
        f"# A6 全图 HWTS · {matrix['revision'][:10]} · {board['soc']} · 设备 {board['device']}",
        "",
        "时间单位 µs，关闭 PGO，WARNING。W 为原混合计数，D 为直接 HSCB，F 为直接 HSCB + 全图 HWTS。",
    ]
    for case, arms in results.items():
        lines += [
            "",
            f"## {case}",
            "",
            "逐核任务顺序一致。D/F 使用同一初始排表，L0 各批与 L2 的绑定核对通过。",
            "",
            "| 组 | HWTS 总数（C / V / MIX / 跨类型） | HSCB 组 | 屏障等待事件/轮 | HSCB 等待事件/轮 | 预绑定行/轮 |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
        rows = {arm: record["trace"]["rounds"] for arm, record in arms.items()}

        def avg(a, key):
            return mean(r[key] for r in rows[a])

        for arm, data in arms.items():
            bind = data["trace"]["bind"]
            kinds = " / ".join(map(str, bind["kinds"])) if bind["kinds"] else "—"
            bound = "—" if arm == "W" else f"{avg(arm, 'prebound'):.1f}"
            lines.append(
                f"| {arm} | {bind['barriers']}（{kinds}） | {bind['groups']} | {avg(arm, 'hwts_waits'):.1f} | "
                f"{avg(arm, 'hscb_waits'):.1f} | {bound} |"
            )
        if "W" in arms:
            lines += ["", "W 沿用原二进制，缺少预绑定打点，表中用 — 表示。"]
        lines += [
            "",
            "| 组 | 正序 / 逆序 | AICore L0 均值 / P50 / P95 | Device L0 | INFO 行 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        core = {}
        for arm, data in arms.items():
            runs = [data["forward"], data["reverse"]]
            core[arm] = [mean(r["aicore_us"] for r in run["samples"]) for run in runs]
            samples = [s for run in runs for s in run["samples"]]
            stats = hwts.describe([r["aicore_us"] for r in samples])
            wall = mean(r["device_us"] for r in samples)
            info = [run["info"] for run in runs]
            lines.append(
                f"| {arm} | {core[arm][0]:.3f} / {core[arm][1]:.3f} | {stats} | {wall:.3f} | "
                f"{sum(info) if None not in info else '—'} |"
            )
        lines += ["", "负差表示前一组更快。"]
        for target, ref in (("F", "D"), ("D", "W"), ("F", "W")):
            if ref not in core:
                continue
            diffs = [x - y for x, y in zip(core[target], core[ref], strict=True)]
            note = "，两批方向不一致或持平" if diffs[0] * diffs[1] <= 0 else ""
            lines.append(
                f"- {target}−{ref} 正序 / 逆序 {diffs[0]:+.3f} / {diffs[1]:+.3f}，"
                f"合计 {mean(diffs):+.3f}（{mean(diffs) / mean(core[ref]):+.2%}）{note}"
            )
        lines += [
            "",
            "| 组 | L2 核窗口均值 / P50 | 全卡空白均值 | 依赖关键路径下界均值 |",
            "| --- | ---: | ---: | ---: |",
        ]
        for arm in arms:
            med = median(r["window_us"] for r in rows[arm])
            lines.append(
                f"| {arm} | {avg(arm, 'window_us'):.3f} / {med:.3f} | {avg(arm, 'blank_us'):.3f} | "
                f"{avg(arm, 'critical_us'):.3f} |"
            )
        lines.append("")
        if case == CHAIN:
            for arm in arms:
                edges = " / ".join(f"{mean(g):.3f}" for g in zip(*(r["gaps_us"] for r in rows[arm]), strict=True))
                model = avg(arm, "model_us")
                target = rows[arm][0]["terminal"][0]["target"]
                observed = min(row["terminal"][0]["observed"] for row in rows[arm])
                lines.append(
                    f"- {arm} 五处交接 {edges}。终点目标 / 最小观测 {target} / {observed}。"
                    f"零间隙下界 {avg(arm, 'lower_us'):.3f}，1 µs 模型 {model:.3f}，"
                    f"L0 偏差 {mean(core[arm]) / model - 1:+.2%}"
                )
        else:
            for arm in arms:
                gaps = [value for r in rows[arm] for value in r["gaps_us"]]
                bound = "—" if arm == "W" else f"{avg(arm, 'proj_prebound'):.1f}/860 行"
                lines.append(
                    f"- {arm} 43 对投影均值 / P50 / P95 {hwts.describe(gaps)}，"
                    f"每轮 O-B 预绑定 {bound}，"
                    f"含计数等待的投影 {avg(arm, 'projection_counter_pairs'):.1f}/43 对。"
                )
            for ref in ("D", "W"):
                diff = [
                    mean(x["gaps_us"][i] for x in rows["F"]) - mean(x["gaps_us"][i] for x in rows[ref])
                    for i in range(43)
                ]
                lines.append(f"- F−{ref} 投影均值 {mean(diff):+.3f}，更短 {sum(d < 0 for d in diff)}/43 对。")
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
            cmd.add_argument("arm", choices=MODES)
            cmd.add_argument("stage", choices=STAGES)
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
