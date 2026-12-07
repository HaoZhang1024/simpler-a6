#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Inspect saved A6 RunWall logs and isolate CANN logging on the frozen six-stage chain."""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import mean, median

import hscb_limits as limits
from field_hscb import CASES
from hscb_pair import wall_spans
from hscb_suite_report import save_json, write_report
from run_full_wave import DEVICE_WALL, HERE


def cpu_segments(device, trace, device_id):
    attrs = dict(item.split("=", 1) for item in device.attrs.split() if "=" in item)
    begin, end, hz, observed_device = (
        int(attrs[k]) for k in ("dev_start_cycle", "dev_end_cycle", "dev_cnt_hz", "dev_id")
    )
    if (
        not device.is_device
        or trace["metadata"].get("platform") != "a6"
        or not 0 < begin < end
        or hz <= 0
        or observed_device != device_id
        or hz != trace["metadata"]["clock_freq_hz"]
        or abs(device.dur - (end - begin) * 1e9 / hz) > 1
    ):
        raise ValueError("RunWall endpoints, duration, frequency or device disagree")
    lifecycle = trace["aicpu_lifecycle_records"]
    marks = []
    for name in ("ready_publish_start_cycles", "sinks_observed_cycles"):
        values = [row[name] for row in lifecycle if row.get(name, 0) > 0]
        if len(values) != 1:
            raise ValueError(f"Expected exactly one AICPU {name}, found {len(values)}")
        marks.append(values[0])
    ready, sinks = marks
    if not begin <= ready <= sinks <= end:
        raise ValueError("AICPU lifecycle markers fall outside the paired RunWall or are out of order")
    ticks = (ready - begin, sinks - ready, end - sinks)
    return {
        name: interval * 1e6 / hz
        for name, interval in zip(("before_start_us", "start_to_sinks_us", "after_sinks_us"), ticks)
    }


def samples(folder, info, level):
    case, device = info["build"]["case"], info["board"]["device"]
    warmup, rounds = info["warmup"], info["rounds"]
    limits._verify_numeric(folder, device, level, warmup, rounds, case)
    rank = folder / "rank0"
    rows = []
    for run, (inv, core, wall) in enumerate(wall_spans(rank, warmup, rounds), warmup):
        row = {
            "run": run,
            "inv": inv.inv,
            "device_us": wall.dur / 1000,
            "aicore_us": core.dur / 1000,
            "outside_us": (wall.dur - core.dur) / 1000,
            "phase_names": sorted(
                {
                    s.name.removeprefix(DEVICE_WALL + ".")
                    for s in inv.spans
                    if s.name.startswith(DEVICE_WALL + ".") and s.is_device
                }
            ),
        }
        if level == 2:
            try:
                trace = limits.read_json(limits._round_trace(rank, run))
                row.update(cpu_segments(wall, trace, device))
            except (KeyError, ValueError, OSError) as exc:
                row["segments_unavailable"] = str(exc)
        rows.append(row)
    return rows


def stats(rows, field):
    values = [row[field] for row in rows]
    return f"{mean(values):.3f} / {median(values):.3f}"


def visible_info(folder):
    """Count the specific per-entry AICPU INFO message, if CANN exported field logs."""
    count = files = 0
    for path in (folder / "rank0/ascend").rglob("*"):
        if not path.is_file() or path.suffix == ".gz" or ".log" not in path.name:
            continue
        files += 1
        with path.open("rb") as stream:
            count += sum(b"aicpu_execute: Starting AICPU kernel execution" in line for line in stream)
    return {"files": files, "entry_lines": count if files else None}


def saved(root):
    lines = [
        "# A6 Device wall",
        "",
        "µs，正式轮均值 / P50。窗口外用时先逐轮相减。",
        "",
        "| 用例 | 正式 L0 轮数 | Device | AICore | 窗口外 | 已发出的 L0 子相位 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    details, notes = {}, []
    complete = True
    for case in CASES:
        item = {}
        details[case] = item
        try:
            done = limits._completed_passes(root / case)
            for name, level in limits.LEVELS.items():
                folder, info = done[name]
                if info["build"]["case"]["case"] != case:
                    raise ValueError("Case mismatch")
                item[name] = samples(folder, info, level)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            notes.append(f"{case}: {exc}")
            complete = False
        if "l0" in item:
            rows = item["l0"]
            names = sorted({n for row in rows for n in row["phase_names"]})
            lines.append(
                f"| {case} | {len(rows)} | {stats(rows, 'device_us')} | {stats(rows, 'aicore_us')} | "
                f"{stats(rows, 'outside_us')} | {', '.join(names) or '未记录'} |"
            )
        else:
            lines.append(f"| {case} | — | — | — | — | — |")
    lines.extend(
        [
            "",
            "L2 三段来自同一轮的 AICPU 计数器。中间段包含等业务核及观察终点。",
            "",
            "| 用例 | 有效/正式轮 | L2 Device | 起点→发布 START 前 | 发布 START 前→观察终点 | 观察终点→结束 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for case, item in details.items():
        rows = item.get("l2", [])
        valid = [r for r in rows if "after_sinks_us" in r]
        if len(valid) == len(rows) and rows:
            fields = ("device_us", "before_start_us", "start_to_sinks_us", "after_sinks_us")
            lines.append(f"| {case} | {len(rows)}/{len(rows)} | " + " | ".join(stats(rows, k) for k in fields) + " |")
        else:
            complete = False
            lines.append(f"| {case} | {len(valid)}/{len(rows)} | — | — | — | — |")
            notes.extend(
                f"{case}: {reason}"
                for reason in sorted({r["segments_unavailable"] for r in rows if "segments_unavailable" in r})
            )
    if notes:
        lines.extend(["", *[f"- {note}" for note in notes]])
    save_json(root / "device-wall.json", details)
    write_report(root / "device-wall.md", "\n".join(lines) + "\n")
    return complete


def compare_logs(batch, device):
    package = batch / "prepared" / limits.FULL_WAVE
    build = limits._read_prepared(package)
    if build["case"]["case"] != limits.FULL_WAVE:
        raise ValueError("Expected the frozen six-stage chain")
    original = limits._completed_passes(batch / "results" / limits.FULL_WAVE)
    reference = original["l2"][1]
    if reference["board"]["device"] != device or reference["build"] != build:
        raise ValueError("The original L2 capture and requested package/device differ")
    queue = shutil.which("task-submit")
    if queue:
        subprocess.run([queue, "--help"], check=False)
        subprocess.run([queue, "--skill"], check=True)
    elif os.environ.get("TASK_DEVICE") != str(device):
        raise ValueError(f"Select the single-card allocation TASK_DEVICE={device}")
    out = Path(tempfile.mkdtemp(prefix="device-wall-logs-", dir=batch))
    print(out, flush=True)
    blocks, cohort = [], [reference]
    for index, threshold in enumerate(("1", "2", "2", "1"), 1):
        dest = out / f"{index}-level-{threshold}"
        command = [
            sys.executable,
            str(HERE / "hscb_limits.py"),
            "run",
            str(package),
            str(dest),
            "--pass",
            "l0",
            "--warmup",
            "1",
            "--rounds",
            "5",
        ]
        env = {**os.environ, "ASCEND_GLOBAL_LOG_LEVEL": threshold}
        if queue:
            flags = []
            for key in (
                "ASCEND_GLOBAL_LOG_LEVEL",
                "ASCEND_MODULE_LOG_LEVEL",
                "ASCEND_SLOG_PRINT_TO_STDOUT",
                "ASCEND_HOME_PATH",
                "ASCEND_OPP_PATH",
                "LD_LIBRARY_PATH",
                "PYTHONPATH",
            ):
                if key in env:
                    flags.extend(("--env", key))
            command = [queue, "--device", str(device), *flags, "--run", shlex.join(command)]
        subprocess.run(command, env=env, check=True)
        folder, info = limits._completed_passes(dest)["l0"]
        log_env = info["log_environment"]
        if (
            info["board"]["device"] != device
            or info["build"] != build
            or log_env["ASCEND_GLOBAL_LOG_LEVEL"] != threshold
        ):
            raise ValueError("Recorded device, package or CANN logging setting differs from the requested arm")
        controls = {k: v for k, v in log_env.items() if k != "ASCEND_GLOBAL_LOG_LEVEL"}
        if blocks and blocks[0]["controls"] != controls:
            raise ValueError("The module override or stdout setting changed between arms")
        cohort.append(info)
        limits._check_cohort(cohort)
        blocks.append(
            {
                "arm": threshold,
                "controls": controls,
                "feedback": folder.parent.relative_to(out).as_posix(),
                "samples": samples(folder, info, 0),
                "device_log": visible_info(folder),
            }
        )
    by_level = {k: [row for block in blocks if block["arm"] == k for row in block["samples"]] for k in ("1", "2")}
    lines = [
        "# A6 六段链 CANN 日志对照",
        "",
        "同一份 INFO runner、同一卡、同一 callable。各臂 10 正式轮。",
        "",
        "| CANN 等级 | AICore µs 均值 / P50 | Device µs 均值 / P50 | 窗口外 µs 均值 / P50 |",
        "| --- | ---: | ---: | ---: |",
    ]
    metrics = ("aicore_us", "device_us", "outside_us")
    for key, label in (("1", "INFO"), ("2", "WARNING")):
        lines.append(f"| {label} | " + " | ".join(stats(by_level[key], m) for m in metrics) + " |")
    delta = [mean(r[m] for r in by_level["2"]) - mean(r[m] for r in by_level["1"]) for m in metrics]
    lines.append("| WARNING − INFO（均值） | " + " | ".join(f"{v:+.3f}" for v in delta) + " |")
    lines.extend(
        [
            "",
            f"模块日志覆盖与 stdout 设置：{blocks[0]['controls']}。",
            "四批窗口外均值（INFO / WARNING / WARNING / INFO，µs）："
            + " / ".join(f"{mean(r['outside_us'] for r in b['samples']):.3f}" for b in blocks),
            "每批进程归档中的 AICPU 入口 INFO 行数（含预热，缺少日志以 — 标记）："
            + " / ".join(str(b["device_log"]["entry_lines"]) if b["device_log"]["files"] else "—" for b in blocks),
        ]
    )
    save_json(
        out / "device-wall-ab.json",
        {
            "callable": build["callable_sha256"],
            "board": cohort[0]["board"],
            "runner": build["runner_sha256"],
            "blocks": blocks,
        },
    )
    write_report(out / "device-wall-ab.md", "\n".join(lines) + "\n")
    print(out / "device-wall-ab.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("saved").add_argument("results", type=Path)
    ab = sub.add_parser("compare-logs")
    ab.add_argument("batch", type=Path)
    ab.add_argument("--device", type=int, required=True)
    args = parser.parse_args()
    if args.action == "saved":
        path = args.results.resolve(strict=True)
        complete = saved(path)
        print(path / "device-wall.md")
        return int(not complete)
    if args.device < 0:
        parser.error("--device must be nonnegative")
    compare_logs(args.batch.resolve(strict=True), args.device)
    return 0


if __name__ == "__main__":
    sys.exit(main())
