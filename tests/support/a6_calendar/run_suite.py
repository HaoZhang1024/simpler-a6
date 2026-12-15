# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run the standard A6 calendars and single-card Lowlat with one runtime build."""

import argparse
import subprocess
import sys
from pathlib import Path

import field_hscb as field
import hscb_limits as limits
import hscb_suite_report as reports
import lowlat
from peer_ipc0 import fingerprint, read_json
from run_full_wave import HERE

ERRORS = (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError)


def prepare(root, jobs):
    field.prepare(root, field.native_host_arch(), jobs)
    lowlat.prepare(root / "lowlat", root / "prepared" / limits.FULL_WAVE)
    verify_build(root)
    print("Ready: 7 standard cases + Lowlat, shared A6 runtime and native runner", flush=True)


def verify_build(root):
    target = root / "lowlat/prepared"
    low = lowlat.verify(target)
    for case in field.CASES:
        record = limits._read_prepared(root / "prepared" / case)
        if (
            record["case"]["case"] != case
            or record["checkout_revision"] != low["revision"]
            or record["runner_sha256"] != low["files"][lowlat.NATIVE_RUNNER]
            or record["runtime_receipt"] != low["runtime"]
        ):
            raise ValueError(f"{case}: mixed revisions, runtime or native runner")
    return low["revision"], fingerprint(target / "build.json")


def check_pass(folder, name, revision, package, device):
    info = read_json(folder / "feedback.json")
    if (
        not info["passed"]
        or info["action"] != name
        or info["pgo"]
        or info["rounds"] != lowlat.PASSES[name][1]
        or info["warmup"] != lowlat.WARMUP[name]
        or len(info["checks"]) != info["rounds"]
        or info["revision"] != revision
        or info["package"] != package
        or info["board"]["device"] != device
    ):
        raise ValueError(f"Check {folder}/feedback.json before continuing")


def collect_lowlat(root, device, revision, package):
    queue = field.select_queue(device)
    for name in lowlat.PASSES:
        folder = root / name
        if folder.exists():
            receipt = folder / "feedback.json"
            if receipt.exists() and read_json(receipt).get("passed"):
                check_pass(folder, name, revision, package, device)
                print(f"Lowlat/{name}: already completed", flush=True)
                continue
            if not receipt.exists():
                raise ValueError(f"Check for an active job or interrupted run in {folder}")
            index = 1
            while (root / f"{name}-failed-{index}").exists():
                index += 1
            folder.rename(root / f"{name}-failed-{index}")
        field.submit(queue, device, [sys.executable, str(HERE / "lowlat.py"), name, str(root)])
        check_pass(folder, name, revision, package, device)


def collect(root, device):
    revision, package = verify_build(root)
    # A failed launch may leave the selected device unavailable for subsequent jobs.
    if field.collect(root, device, field.CASES):
        return 1
    try:
        collect_lowlat(root / "lowlat", device, revision, package)
    except ERRORS as exc:
        print(f"Lowlat: {exc}", file=sys.stderr)
        return 1
    return 0


def report(root, seconds):
    revision, package = verify_build(root)
    results = root / "results"
    results.mkdir(exist_ok=True)
    boards = set()
    for case in field.CASES:
        expected = limits._read_prepared(root / "prepared" / case)
        for _, info in limits._completed_passes(results / case).values():
            if info["build"] != expected:
                raise ValueError(f"{case}: results refer to another prepared package")
            boards.add((info["board"]["soc"], info["board"]["device"]))
    if len(boards) > 1:
        raise ValueError("Different devices in standard cases")
    suite = reports.report(results, seconds)
    lines = [
        f"本轮实测 `{revision}`",
        "",
        reports.calendar_table(suite["cases"]).strip(),
        "",
        "| 用例 | Device L0 µs | L2 首核至末核 µs | HSCB 组数 | L0 / L2 正式轮 | 状态 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]

    def mean(stat):
        return f"{stat['mean']:.3f}" if stat else "—"

    detail = "待补充"
    for row in suite["cases"]:
        counts = row.get("sample_counts", {})
        groups = row.get("hscb", {}).get("group_counts", [])
        lines.append(
            f"| {row['case']} | {mean(row.get('l0_us', {}).get('device_us'))} | "
            f"{mean(row.get('l2_kernel_window_us'))} | {', '.join(map(str, groups)) or '—'} | "
            f"{counts.get('l0', 0)} / {counts.get('l2', 0)} | {row['status']} |"
        )
        if "011" in row:
            gaps = row["011"]["handoffs_us"]
            detail = "、".join(f"{edge} {data['gap_us']['mean']:.3f}" for edge, data in gaps.items())
    lines.extend(["", f"六段链各处平均间隔（µs） {detail}", "", "## Lowlat 单卡占时回放", ""])
    ok = suite["status"] == "complete"
    folder = root / "lowlat"
    try:
        if not (folder / "normal/feedback.json").exists():
            raise ValueError("尚未收到正常执行结果")
        board = read_json(folder / "normal/feedback.json")["board"]
        if boards and (board["soc"], board["device"]) not in boards:
            raise ValueError("Different device for Lowlat")
        for name in lowlat.PASSES:
            check_pass(folder / name, name, revision, package, board["device"])
        lines.append(lowlat.summary(folder))
    except ERRORS as exc:
        ok = False
        lines.append(f"Lowlat 待补充。{reports.display_error(exc, root)}")
    text = "\n".join(lines) + "\n"
    reports.write_report(root / "feedback.md", text)
    print(text)
    return int(not ok)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "collect", "report"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--solver-seconds", type=float, default=20.0)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.jobs)
        return 0
    if args.action == "collect":
        return collect(root, args.device)
    return report(root, args.solver_seconds)


if __name__ == "__main__":
    sys.exit(main())
