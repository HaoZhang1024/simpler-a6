# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare CntNotify, HSCB polling and strict HSCB WaitSpr on the same two A6 workloads."""

import argparse
import copy
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from statistics import mean

import device_wall
import exit_poll as poll
import field_hscb as field
import hscb_limits as limits
from compare_hscb_a0 import verify_a0_round
from hscb_smoke import verify_round
from hscb_suite_report import save_json, write_report
from peer_ipc0 import fingerprint, read_json
from run_full_wave import REPO, RUNTIME, _verify_counter_bind, build_calendar_runtime

CHAIN, DIAMOND, CASES = poll.CHAIN, poll.DIAMOND, poll.CASES
MODES = {"N": "cntnotify", "C": "hscb", "W": "hscb-waitspr"}
LOG_ENV = {"ASCEND_GLOBAL_LOG_LEVEL": "2", "ASCEND_MODULE_LOG_LEVEL": None, "ASCEND_SLOG_PRINT_TO_STDOUT": None}


def configure_logging():
    # The queue may launch this worker without the preparation shell's environment.
    for key, value in LOG_ENV.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def instructions(disassembly, arm):
    records = len(re.findall(r"\bST_HSCB\b", disassembly, re.I))
    waits = len(re.findall(r"\bWAIT_SPR\b", disassembly, re.I))
    if bool(records) != (arm != "N") or bool(waits) != (arm == "W"):
        raise ValueError(f"{arm}: unexpected ST_HSCB={records} WAIT_SPR={waits}")
    return waits


def artifact(package, arm):
    core = package / "lib" / poll.CORE
    compiler = shutil.which("bisheng")
    bundled = Path(compiler).with_name("llvm-objdump") if compiler else None
    tool = bundled if bundled and bundled.is_file() else shutil.which("llvm-objdump")
    if not tool:
        raise ValueError("Load the original CANN environment with llvm-objdump in PATH")
    count = instructions(subprocess.check_output([tool, "-d", core], text=True), arm)
    return {"arm": arm, "text": poll.text_digest(core), "waitspr_sites": count}


def build_arm(batch, arm, folder, bases, soft):
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    backend = MODES[arm]
    if arm != "C":
        runtime = build_calendar_runtime(backend)
        receipt = verified_build(REPO, runtime, backend)
        if receipt["pto_isa_pin"] != bases[CHAIN]["runtime_receipt"]["pto_isa_pin"]:
            raise ValueError("PTO-ISA differs from the saved application kernels")
        if arm == "W":
            # Keep C's active EXIT cadence on the startup and terminal control waits.
            override, header = poll.compile_core(folder / "work", "C", backend=backend)
            receipt["base_runtime_source_sha256"] = receipt.pop("runtime_source_sha256")
            receipt["override_sha256"] = {poll.HEADER.as_posix(): fingerprint(header)}
            receipt["runtime_sha256"][poll.CORE] = fingerprint(override)
    for case in CASES:
        package = folder / "packages" / case
        if arm == "C":
            data = copy.deepcopy(soft[case])
            shutil.copytree(batch / "exit-poll/arms/C" / case, package)
        else:
            data = copy.deepcopy(bases[case])
            shutil.copytree(batch / "prepared" / case, package)
            for name, digest in receipt["runtime_sha256"].items():
                source = override if arm == "W" and name == poll.CORE else runtime / "lib" / name
                shutil.copyfile(source, package / "lib" / name)
                data["files"]["lib/" + name] = digest
            data["base_archive_sha256"] = data.pop("archive_sha256")
            data["runtime_receipt"] = receipt
            save_json(package / "a6-runtime.json", receipt)
        data["comparison"] = artifact(package, arm)
        save_json(package / limits.PREPARED_MANIFEST, data)
        limits._read_prepared(package, backend=backend)


def verify(root):
    manifest = read_json(root / "matrix.json")
    arms = {}
    for arm, mode in MODES.items():
        arms[arm] = {}
        for case in CASES:
            package = root / "arms" / arm / case
            data = limits._read_prepared(package, backend=mode)
            if data != manifest[arm][case] or data["case"]["case"] != case or data["comparison"]["arm"] != arm:
                raise ValueError(f"Changed package for {arm}/{case}")
            arms[arm][case] = data
        for key in ("runtime_receipt", "comparison", "runner_sha256"):
            if arms[arm][CHAIN][key] != arms[arm][DIAMOND][key]:
                raise ValueError(f"Different {key} for {arm}")
    if arms["C"][CHAIN]["runtime_receipt"]["override_sha256"] != arms["W"][CHAIN]["runtime_receipt"]["override_sha256"]:
        raise ValueError("C and W use different control polling settings")
    if len({arms[a][CHAIN]["comparison"]["text"] for a in arms}) != len(MODES):
        raise ValueError("Device text is identical across arms")
    for case in CASES:
        base = arms["C"][case]
        for pair in arms.values():
            data = pair[case]
            if any(
                base[k] != data[k] for k in ("checkout_revision", "case", "callable_sha256", "runner_sha256", "bundle")
            ):
                raise ValueError("Different source packages")
            for key, value in base["files"].items():
                if not key.startswith("lib/") and data["files"].get(key) != value:
                    raise ValueError(f"Changed input: {key}")
    return arms


def prepare(root, batch):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    bases = poll.originals(batch)
    soft = poll.check_arm(batch, bases, "C")
    if not (root / "matrix.json").exists():
        parent = root / "arms"
        parent.mkdir(parents=True, exist_ok=True)
        manifest = {}
        for arm, mode in MODES.items():
            dest = parent / arm
            if not dest.exists():
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    build_arm(batch, arm, Path(tmp), bases, soft)
                    (Path(tmp) / "packages").rename(dest)
            manifest[arm] = {}
            for case in CASES:
                package = dest / case
                data = limits._read_prepared(package, backend=mode)
                if data["comparison"] != artifact(package, arm):
                    raise ValueError(f"Image verification failed: {arm}/{case}")
                if arm == "C" and data["runtime_receipt"] != soft[case]["runtime_receipt"]:
                    raise ValueError("Use a fresh output directory for a different baseline")
                manifest[arm][case] = data
        save_json(root / "matrix.json", manifest)
    arms = verify(root)
    stamp = _runtime_source_stamp(REPO)
    for arm, pair in arms.items():
        if arm == "C":
            if any(arms["C"][case]["files"] != soft[case]["files"] for case in CASES):
                raise ValueError("Saved C differs from the selected baseline")
        else:
            receipt = pair[CHAIN]["runtime_receipt"]
            if receipt.get("base_runtime_source_sha256", receipt.get("runtime_source_sha256")) != stamp:
                raise ValueError(f"{arm}: stale runtime, select a new output directory")
        print(arm, pair[CHAIN]["comparison"], flush=True)
    print("READY: N / C / W, diamond and six-stage chain", flush=True)


def schedule():
    # Confirm both reference traces before the hardware-wait trial.
    for segment, order in (("trace", "NCW"), ("first", "NCW"), ("second", "WCN")):
        for case in CASES:
            for arm in order:
                yield case, arm, segment


def wait_evidence(raw, arm, case, ids=None):
    events = raw["calendar_task_events"]
    waits = [e for e in events["records"] if e["kind"] == "hscb_wait_satisfied"]
    groups = events.get("hscb_group_count", 0)
    if arm == "N":
        if groups or waits or events.get("hscb_terminal"):
            raise ValueError("Unexpected HSCB event in CntNotify trace")
        return 0
    actual = Counter((e["task_id"], e["group"], e["threshold"]) for e in waits)
    if case == CHAIN:
        expected = Counter(
            {(i, 0, t): n for i, (t, n) in enumerate(zip((54, 162, 216, 324, 326), (54, 54, 54, 1, 54)), 1)}
        )
        matches = groups == 1 and actual == expected
    else:
        shared = [(e["group"], e["threshold"]) for e in waits if e["task_id"] == ids[1]]
        matches = False
        if groups == 2 and len(shared) == 1 and shared[0] in ((0, 1), (1, 1)):
            fork = shared[0][0]
            expected = Counter([(ids[1], fork, 1), (ids[2], fork, 1), (ids[3], fork, 2), (ids[3], 1 - fork, 1)])
            matches = actual == expected
    if not matches:
        raise ValueError(f"Incomplete {case} HSCB coverage: {actual}")
    members = {(e["task_id"], e["worker_id"], e["block_index"]) for e in events["records"] if e["kind"] == "kernel_end"}
    seen = set()
    for e in waits:
        member = (e["task_id"], e["worker_id"], e["block_index"])
        key = (*member, e["group"], e["threshold"])
        if member not in members or key in seen:
            raise ValueError("Unmatched or duplicate HSCB member")
        seen.add(key)
    return len(waits)


def trace_details(folder, path, case, arm):
    raw = read_json(path)
    meta = raw["metadata"]
    if (
        raw["chip_swimlane_level"] != 2
        or meta["platform"] != "a6"
        or meta["scheduler_model"] != "calendar"
        or meta["runtime"] != RUNTIME
        or Counter(meta["core_types"]) != {"aic": 54, "aiv": 54}
        or not any(r.get("sinks_observed_cycles", 0) for r in raw["aicpu_lifecycle_records"])
    ):
        raise ValueError("Missing A6 calendar or sink observation")
    ids = None
    if case["case"] == CHAIN:
        if arm == "N":
            verify_a0_round(path)
        else:
            verify_round(path)
    else:
        limits._validate_model_members(path, raw, case)
        ids = limits.read_replay_task_map(path, case["source"])
        if arm != "N":
            limits.analyze_model_trace(path, case)
    count = wait_evidence(raw, arm, case["case"], ids)
    workers = raw["aicore_tasks"]
    cycles = max(r[4] for r in workers) - min(r[3] for r in workers)
    hz = limits._clock(raw)
    sample = dict(
        trace=str(path.relative_to(folder)),
        kernel_window_cycles=cycles,
        clock_freq_hz=hz,
        timing_us={"kernel_window": cycles * 1e6 / hz},
    )
    details = poll.l2_details(folder, sample, case)
    placement = sorted((w, t, b, n) for w, t, _, _, _, _, b, n in workers)
    details.update(wait_count=count, placement=hashlib.sha256(repr(placement).encode()).hexdigest())
    return details


def check_bind(native, case, arm):
    lines = [
        line for p in (native / "rank0/host").glob("host.*.log") for line in p.read_text(errors="replace").splitlines()
    ]
    if arm == "N":
        _verify_counter_bind(lines, "cntnotify")
        return
    groups = 1 if case == CHAIN else 2
    pattern = (
        r"A6 WaitSpr: groups=(\d+) slots=(\d+) task_gm=0 task_cntnotify=0"
        if arm == "W"
        else r"A6 calendar: HSCB groups=(\d+) GM watermark/fallback slots=(\d+)"
    )
    matches = re.findall(pattern, "\n".join(lines))
    if set(matches) != {(str(groups), str(groups))}:
        raise ValueError(f"Missing complete {arm} binding in {native}")


def measurements(folder, done, case, arm, segment):
    native, info = done
    level, warmup, rounds = poll.PASSES[segment]
    check_bind(native, case, arm)
    if level == "l0":
        return limits._level_samples(native, folder, level, info)["samples"]
    cpu = device_wall.samples(native, info, 2)
    values = []
    for row in cpu:
        path = limits._round_trace(native / "rank0", row["run"])
        values.append({**row, **trace_details(folder, path, info["build"]["case"], arm)})
    if len(values) != rounds or any(r["hz"] != info["clock_freq_hz"] for r in values):
        raise ValueError("Inconsistent L2 samples")
    return values


def collect(root, device):
    matrix = verify(root)
    queue = field.select_queue(device)
    cohort = {}
    for i, (case, arm, segment) in enumerate(schedule(), 1):
        build = matrix[arm][case]
        folder = root / "runs" / case / arm / segment
        print(f"[{i}/18] {case} {arm} {segment}", flush=True)
        done = poll.saved(folder, segment, build, device, cohort)
        if not done:
            command = [sys.executable, str(Path(__file__).resolve()), "one", str(root), arm, case, segment]
            field.submit(queue, device, command)
            done = poll.saved(folder, segment, build, device, cohort)
        if not done:
            raise ValueError(f"Missing completed attempt in {folder}")
        if cohort["log_environment"] != LOG_ENV:
            raise ValueError(
                f"{folder}: expected ASCEND_GLOBAL_LOG_LEVEL=2 with no module or stdout override. "
                "Use report for saved results or prepare a separate directory for new runs."
            )
        measurements(folder, done, case, arm, segment)


def describe(case, runs):
    places = {r["placement"] for arm in runs.values() for r in arm["trace"]}
    routes = {r["layout"] for a in ("C", "W") for r in runs[a]["trace"]}
    matched = len(places) == len(routes) == 1
    note = "落核一致，C/W 等待目标一致" if matched else "落核或等待目标变化，分开看各组数据"
    vs = {k: poll.summarize(v, case) for k, v in runs.items()}
    lines = [
        "",
        f"## {case} · {note}",
        "",
        "| 组 | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for a, m in vs.items():
        lines.append(
            f"| {a} | {m['first']:.3f} / {m['second']:.3f} | {m['core']:.3f} / {m['p50']:.3f} | "
            f"{m['device']:.3f} / {m['device_p50']:.3f} | {m['outside']:.3f} |"
        )
    if matched:
        lines += ["", "| 均值之差 | AICore L0 | 相对变化 | Device L0 | 窗口外 |", "| --- | ---: | ---: | ---: | ---: |"]
        for a, b in (("W", "N"), ("W", "C"), ("C", "N")):
            x, y = vs[a], vs[b]
            lines.append(
                f"| {a}−{b} | {x['core'] - y['core']:+.3f} | {100 * (x['core'] / y['core'] - 1):+.2f}% | "
                f"{x['device'] - y['device']:+.3f} | {x['outside'] - y['outside']:+.3f} |"
            )
    names = "t0→t1 / t1→t2 / t2→t3 / t3→t4 / t4→t5" if case == CHAIN else "t0→分支 / 分支→t3"
    lines += [
        "",
        f"| 组 | L2 核窗口 | 段内错峰 | 间隔合计 | {names} | 等待满足事件/轮 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for a, m in vs.items():
        traces = runs[a]["trace"]
        gaps = " / ".join(f"{mean(e['gap'] for e in group):.3f}" for group in zip(*(r["gaps"] for r in traces)))
        lines.append(
            f"| {a} | {m['window']:.3f} | {m['skew']:.3f} | {m['gaps']:.3f} | {gaps} | {traces[0]['wait_count']} |"
        )
    stage = "t3" if case == CHAIN else "两路 Vector"
    lines += [
        "",
        f"| 组 | 第二处等待前 / 等待 / 就绪后 / 未归属 | {stage} 首末启动差 | 菱形确认及收尾 | 终点到结束 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for a, m in vs.items():
        traces = runs[a]["trace"]
        tails = [t["after_sinks_us"] for t in traces if "after_sinks_us" in t]
        tail = f"{mean(tails):.3f} ({len(tails)})" if tails else "—"
        pairs = [t["join"]["parts"] for t in traces if t["join"]]
        parts = " / ".join(f"{mean(p):.3f}" for p in zip(*pairs))
        detail = f"{parts} ({len(pairs)})" if pairs else "—"
        lines.append(
            f"| {a} | {m['before']:.3f} / {m['wait']:.3f} / {m['after']:.3f} / {m['unknown']:.3f} | "
            f"{m['spread']:.3f} | {detail} | {tail} |"
        )
    return lines


def report(root, device):
    arms = verify(root)
    cohort = {}
    runs = {case: {arm: {} for arm in MODES} for case in CASES}
    for case, arm, segment in schedule():
        folder = root / "runs" / case / arm / segment
        done = poll.saved(folder, segment, arms[arm][case], device, cohort)
        if not done:
            raise ValueError(f"Missing successful receipt in {folder}")
        runs[case][arm][segment] = measurements(folder, done, case, arm, segment)
    clocks = {r["hz"] for case in runs.values() for arm in case.values() for r in arm["trace"]}
    if len(clocks) != 1:
        raise ValueError("L2 clock mismatch")
    base = arms["C"][CHAIN]["checkout_revision"]
    build = arms["W"][CHAIN]["runtime_receipt"]["revision"]
    lines = [
        f"# A6 WaitSpr · {cohort['board']['soc']} · device {device} · 构建 {build[:10]} · 用例 {base[:10]}",
        "",
        "N 为 CntNotify，C 为 HSCB 软件确认，W 为 HSCB 硬件等待。单位 µs，L0 每组 20 轮，L2 每组 5 轮。",
        "采集时的 CANN 日志设置 " + "，".join(f"{k}={cohort['log_environment'].get(k) or '未设'}" for k in LOG_ENV),
        "指令区 " + "、".join(f"{arm} {pair[CHAIN]['comparison']['text'][:10]}" for arm, pair in arms.items()),
    ]
    for case in CASES:
        lines.extend(describe(case, runs[case]))
    text = "\n".join(lines) + "\n"
    save_json(root / "details.json", {"runs": runs, "cohort": cohort})
    write_report(root / "feedback.md", text)
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "collect", "report", "one"):
        cmd = commands.add_parser(action)
        cmd.add_argument("root", type=Path)
        if action == "prepare":
            cmd.add_argument("baseline", type=Path)
        elif action == "one":
            cmd.add_argument("arm", choices=MODES)
            cmd.add_argument("case", choices=CASES)
            cmd.add_argument("segment", choices=poll.PASSES)
        else:
            cmd.add_argument("--device", required=True, type=int)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.baseline.resolve(strict=True))
    elif args.action == "one":
        configure_logging()
        level, warmup, rounds = poll.PASSES[args.segment]
        limits.run_pass(
            root / "arms" / args.arm / args.case,
            root / "runs" / args.case / args.arm / args.segment,
            level,
            warmup,
            rounds,
            backend=MODES[args.arm],
        )
    elif args.action == "collect":
        collect(root, args.device)
    else:
        report(root, args.device)


if __name__ == "__main__":
    main()
