# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare A6 MIX handoffs with identical lane order on the frozen Lowlat replay."""

import argparse
import copy
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import mean, median

import exit_poll as poll
import field_hscb as field
import hwts_evidence
import lowlat
import waitspr
from fixed_compare import host_stamp
from hscb_suite_report import save_json, write_report
from peer_ipc0 import fingerprint, read_json
from run_full_wave import REPO, build_calendar_runtime
from waitspr_audit import count_info

MODES = {"W": "hscb-mixed-waitspr", "L": "hscb-hwts-entry", "P": "hscb-hwts-pipe", "E": "hscb-hwts-early"}
COUNTERS = {"L": 6, "P": 7, "E": 8}
STEPS = {"trace": "WLPE", "forward": "WLPE", "reverse": "EPLW"}


def disassembly(package, arm, *, inspect_preload=False):
    compiler = shutil.which("bisheng")
    bundled = Path(compiler).with_name("llvm-objdump") if compiler else None
    tool = bundled if bundled and bundled.is_file() else shutil.which("llvm-objdump")
    if not tool:
        raise ValueError("Load CANN with llvm-objdump on PATH")
    core = package / "lib" / poll.CORE
    code = subprocess.check_output([tool, "-d", core], text=True)
    waits = waitspr.instructions(code, "W")
    check_instructions(code, arm)
    result = dict(text=poll.text_digest(core), waitspr_sites=waits)
    if inspect_preload:
        result["preload_sites"] = len(re.findall(r"\bPRELOAD\s+", code, re.IGNORECASE))
    return result


def check_instructions(code, arm):
    if arm == "W":
        return
    if arm == "L":
        expected = (
            "SET_INTRA_BLOCKI.MTE3 #6",
            "WAIT_INTRA_BLOCKI.S #6",
            "WAIT_FLAG_DEVI.S #8",
            "SET_INTRA_BLOCKI.S #7",
            "WAIT_INTRA_BLOCKI.S #7",
        )
    else:
        expected = (
            "SET_INTRA_BLOCKI.S #6",
            "WAIT_INTRA_BLOCKI.MTE1 #6",
            "SET_CROSS_CORE.MTE1",
            "WAIT_FLAG_DEVI.MTE1 #8",
            "SET_INTRA_BLOCKI.MTE1 #7",
            "SET_FLAGI.MTE1.S #0",
            "WAIT_FLAGI.MTE1.S #0",
            "WAIT_INTRA_BLOCKI.S #7",
        )
    normalized = " ".join(code.upper().split())
    for instr in expected:
        if not re.search(r"\b" + re.escape(instr) + r"\b", normalized):
            raise ValueError(f"{arm}: missing {instr}")
    if re.search(r"(?:SET|WAIT)_INTRA_BLOCKI\.\w+ #(?:22|23)\b", normalized):
        raise ValueError(f"{arm}: unexpected second Vector signal")


def frozen(base):
    src = base / "W/lowlat/prepared"
    matrix = read_json(base / "matrix.json")
    original = read_json(src / "build.json")
    if (
        original["revision"] != matrix["revision"]
        or original["runtime"] != matrix["arms"]["W"]["runtime"]
        or original["runtime"]["backend"] != MODES["W"]
        or original["runtime"]["pto_isa_pin"] != (REPO / "pto_isa.pin").read_text().strip()
        or fingerprint(src / "build.json") != matrix["arms"]["W"]["packages"]["lowlat"]
        or original["inputs"] != lowlat.files(lowlat.SOURCE)
        or original["files"] != lowlat.files(src)
    ):
        raise ValueError("Original Lowlat W package, runtime or schedule changed")
    return src, original


def prepare_runtime(src, original, folder, mode):
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    runtime = build_calendar_runtime(mode)
    receipt = verified_build(REPO, runtime, mode)
    core, header = poll.compile_core(folder / "work", "C", backend=mode)
    receipt["base_runtime_source_sha256"] = receipt.pop("runtime_source_sha256")
    receipt["override_sha256"] = {poll.HEADER.as_posix(): fingerprint(header)}
    receipt["runtime_sha256"][poll.CORE] = fingerprint(core)
    data = copy.deepcopy(original)
    dest = folder / "prepared"
    shutil.copytree(src, dest)
    for name, digest in receipt["runtime_sha256"].items():
        lib = core if name == poll.CORE else runtime / "lib" / name
        shutil.copyfile(lib, dest / "lib" / name)
        data["files"]["lib/" + name] = digest
    data.update(revision=lowlat.revision(), runtime=receipt, base_package=fingerprint(src / "build.json"))
    save_json(dest / "build.json", data)
    lowlat.verify(dest, mode)
    return dest


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    src, original = frozen(base)
    stamp = _runtime_source_stamp(REPO)
    if not stamp or root.is_relative_to(base):
        raise ValueError("Use a separate HWTS output directory in the new checkout")
    root.mkdir(parents=True, exist_ok=True)
    arms = {}
    for arm, mode in MODES.items():
        target = root / arm / "prepared"
        if not target.exists():
            print(f"Building {arm} {mode}", flush=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                dest = prepare_runtime(src, original, Path(tmp), mode)
                target.parent.mkdir(exist_ok=True)
                dest.rename(target)
        data = lowlat.verify(target, mode)
        if (
            data["base_package"] != fingerprint(src / "build.json")
            or data["runtime"]["base_runtime_source_sha256"] != stamp
            or data["runtime"]["override_sha256"] != original["runtime"]["override_sha256"]
            or data["runtime"]["pto_isa_pin"] != original["runtime"]["pto_isa_pin"]
            or any(data["files"].get(k) != v for k, v in original["files"].items() if not k.startswith("lib/"))
        ):
            raise ValueError(f"{arm}: changed Lowlat inputs, runtime sources or EXIT cadence")
        arms[arm] = dict(package=fingerprint(target / "build.json"), **disassembly(target, arm))
        print(arm, arms[arm], flush=True)
    if len({v["text"] for v in arms.values()}) != 4:
        raise ValueError("Expected four distinct AICore images")
    save_json(root / "hwts.json", dict(revision=lowlat.revision(), base=original["revision"], arms=arms))
    print("READY: W / L / P / E, Lowlat", flush=True)


def verify(root):
    matrix = read_json(root / "hwts.json")
    if matrix["revision"] != lowlat.revision():
        raise ValueError("Use the checkout that prepared the HWTS packages")
    for arm, mode in MODES.items():
        package = root / arm / "prepared"
        if matrix["arms"][arm]["package"] != fingerprint(package / "build.json"):
            raise ValueError(f"Changed {arm} package")
        lowlat.verify(package, mode)
    return matrix


def run_one(root, arm, stage, *, label=None):
    label = label or arm
    target = root / label
    if fingerprint(target / "prepared/build.json") != read_json(root / "hwts.json")["arms"][label]["package"]:
        raise ValueError("Changed package before device run")
    waitspr.configure_logging()
    folder = target / stage
    folder.mkdir()
    info = {
        "host": platform.node(),
        "log_environment": {k: os.environ.get(k) for k in waitspr.LOG_ENV},
        "passed": False,
    }
    try:
        action = "l2" if stage == "trace" else "normal"
        lowlat.run(target, action, info, backend=MODES[arm], output=folder)
        info["passed"] = True
    finally:
        save_json(folder / "feedback.json", info)


def read_step(root, arm, stage, matrix, device, cohort, *, label=None):
    label = label or arm
    folder = root / label / stage
    if not folder.exists():
        return None
    info = read_json(folder / "feedback.json")
    action = "l2" if stage == "trace" else "normal"
    rounds = lowlat.PASSES[action][1]
    identity = {key: info.get(key) for key in ("host", "board", "log_environment")}
    if (
        not info["passed"]
        or info["action"] != action
        or info["rounds"] != rounds
        or len(info["checks"]) != rounds
        or info["warmup"] != lowlat.WARMUP[action]
        or info["package"] != matrix["arms"][label]["package"]
        or info["backend"] != MODES[arm]
        or info["board"]["device"] != device
        or info["pgo"] is not False
        or info["revision"] != matrix["revision"]
        or info["log_environment"] != waitspr.LOG_ENV
        or (cohort and identity != cohort)
    ):
        raise ValueError(f"{arm}/{stage}: failed job, changed package, PGO, logging or device")
    cohort.update(identity)
    n = rounds + info["warmup"]
    stamp = host_stamp(folder, "W", n)
    if arm == "W":
        barriers = 0
    else:
        text = "\n".join(p.read_text(errors="replace") for p in (folder / "rank0/host").glob("host.*.log"))
        markers = re.findall(r"A6 HWTS: mode=(\d+) barriers=(\d+) groups=(\d+)", text)
        if len(markers) != n or len(set(markers)) != 1:
            raise ValueError(f"{arm}: missing or inconsistent HWTS bindings")
        mode, barriers, groups = map(int, markers[0])
        if mode != COUNTERS[arm] or barriers <= 0 or groups != stamp[-1]:
            raise ValueError(f"{arm}: unexpected mode or hardware barrier allocation")
    report = dict(stamp=stamp, barriers=barriers)
    if stage == "trace":
        evidence = hwts_evidence.analyze(folder, arm)
        if evidence["barriers"] != barriers or set(info["hscb_groups"]) != {stamp[-1]}:
            raise ValueError(f"{arm}: L2 route and Host binding differ")
        report.update(evidence, window=info["kernel_window_us"], targets=info["targets"])
    else:
        if len(info["samples"]) != rounds:
            raise ValueError("Missing L0 samples")
        report.update(samples=info["samples"], info_lines=count_info(folder))
    return report


def verify_traces(traces):
    if len({r["order"] for r in traces.values()}) != 1 or len({r["stamp"][0] for r in traces.values()}) != 1:
        raise ValueError("Different lane order or static plan across W/L/P/E")
    hwts = [traces[a] for a in "LPE"]
    if len({r["stamp"] for r in hwts}) != 1 or len({tuple(r["routes"]) for r in hwts}) != 1:
        raise ValueError("L/P/E used different bindings or HWTS edges")
    if len({t for r in hwts for t in r["targets"]}) != 1 or len(set(traces["W"]["targets"])) != 1:
        raise ValueError("HSCB projection targets changed")


def analyze(root, device, *, collect=False):
    matrix = verify(root)
    queue = field.select_queue(device) if collect else None
    cohort = {}
    data = {}
    for stage, order in STEPS.items():
        data[stage] = {}
        for arm in order:
            print(stage, arm, flush=True)
            result = read_step(root, arm, stage, matrix, device, cohort)
            if result is None and collect:
                field.submit(
                    queue, device, [sys.executable, str(Path(__file__).resolve()), "one", str(root), arm, stage]
                )
                result = read_step(root, arm, stage, matrix, device, cohort)
            if result is None:
                raise ValueError(f"Missing {stage}/{arm}")
            if stage != "trace" and result["stamp"] != data["trace"][arm]["stamp"]:
                raise ValueError(f"{stage}/{arm}: L0 and L2 plans or bindings differ")
            data[stage][arm] = result
        if stage == "trace":
            verify_traces(data["trace"])
            print("Matched Lowlat lane order, HWTS routes and signal counts", flush=True)
    text = summary(matrix, cohort["board"], data)
    save_json(root / "details.json", dict(matrix=matrix, cohort=cohort, runs=data))
    write_report(root / "feedback.md", text)
    print(text)


def describe(values):
    if not values:
        return "—"
    return f"{mean(values):.3f} / {median(values):.3f} / {sorted(values)[(95 * len(values) - 1) // 100]:.3f}"


def summary(matrix, board, data):
    traces = data["trace"]
    selected = [i for i, route in enumerate(traces["E"]["routes"]) if route == "HWTS"]
    others = [i for i in range(43) if i not in selected]
    lines = [
        f"# A6 Lowlat · {matrix['revision'][:10]} · {board['soc']} · 设备 {board['device']}",
        "",
        "PGO 关闭，WARNING，时间单位 µs。L2 逐核顺序一致，L/P/E 屏障位置和剩余 HSCB 等待目标一致。",
        f"三组共同命中 {len(selected)}/43 对屏障。其余交接编号（从 1 开始） {[i + 1 for i in others]}。",
        "",
        "| 组 | 每核屏障 / 提前发送 | 全部均值 / P50 / P95 | 共同屏障位置均值 / P50 / P95 | 其余均值 | 整图 L2 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    by_pair = {}
    for arm, r in traces.items():
        gaps = r["gaps"]
        subset = [row[i] for row in gaps for i in selected]
        by_pair[arm] = [mean(row[i] for row in gaps) for i in selected]
        other = f"{mean(row[i] for row in gaps for i in others):.3f}" if others else "—"
        lines.append(
            f"| {arm} | {r['barriers']} / {r['early']} | {describe([v for row in gaps for v in row])} | "
            f"{describe(subset)} | {other} | {r['window']:.3f} |"
        )
    lines += ["", "按共同位置的每对三轮均值比较。负差表示前一组更快。"]
    for arm, base in (("P", "L"), ("E", "P"), ("E", "L"), ("E", "W")):
        diff = [x - y for x, y in zip(by_pair[arm], by_pair[base], strict=True)]
        lines.append(f"- {arm}−{base} 均值 {mean(diff):+.3f}，更短 {sum(d < 0 for d in diff)}/{len(diff)} 对。")
    lines += [
        "",
        "| 组 | O-A 末核返回至最后一核进入同步 | 最后一核进入至 O-B 首核启动 | 返回时已进入的核数 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for arm in "LPE":
        groups = [g for r in traces[arm]["timing"] for g in r["generations"]]
        lines.append(
            f"| {arm} | {mean(g['last_entry_after_return_us'] for g in groups):.3f} | "
            f"{mean(g['last_entry_to_first_kernel_us'] for g in groups):.3f} | "
            f"{mean(g['entered_by_return'] for g in groups):.1f} / 108 |"
        )
    lines += [
        "",
        "进入同步取 L/P 的屏障入口或 E 的提前发信号入口。第二段包含放行与后继准备。",
        "",
        "| 组 | AICore 正序 / 逆序 | AICore 均值 / P50 / P95 | Device 均值 | INFO 行数 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for arm in MODES:
        batches = [data[k][arm] for k in ("forward", "reverse")]
        counts = [b["info_lines"] for b in batches]
        samples = [s for b in batches for s in b["samples"]]
        times = " / ".join(f"{mean(s['aicore_us'] for s in b['samples']):.3f}" for b in batches)
        lines.append(
            f"| {arm} | {times} | {describe([s['aicore_us'] for s in samples])} | "
            f"{mean(s['device_us'] for s in samples):.3f} | {sum(counts) if None not in counts else '—'} |"
        )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "collect", "report", "one"):
        cmd = actions.add_parser(name)
        cmd.add_argument("root", type=Path)
        if name == "prepare":
            cmd.add_argument("base", type=Path)
        elif name == "one":
            cmd.add_argument("arm", choices=MODES)
            cmd.add_argument("stage", choices=STEPS)
        else:
            cmd.add_argument("--device", type=int, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.base.resolve(strict=True))
    elif args.action == "one":
        run_one(root, args.arm, args.stage)
    else:
        analyze(root, args.device, collect=args.action == "collect")


if __name__ == "__main__":
    main()
