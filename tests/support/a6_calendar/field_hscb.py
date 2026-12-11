#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Prepare the A6 suite off-card, or collect each case and pass in a separate allocation."""

import argparse
import collections
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import mean, median, quantiles

import hscb_limits as limits
from hscb_smoke import native_host_arch
from hscb_suite_report import save_json, stat_pair, write_report
from peer_ipc0 import fingerprint
from run_full_wave import HERE, REPO

CASES = (limits.FULL_WAVE, "mpmd_diamond", "swa", "c2a_full", "c1a_reindex", "c1a_reuse", "engram")


def prepare(root, host_arch, jobs, archive=None, models=None, *, six_stage_only=False):
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    if native_host_arch() != host_arch or not sys.platform.startswith("linux"):
        raise ValueError(f"Build and prepare on a Linux {host_arch} host")
    if jobs < 1:
        raise ValueError("--jobs must be positive")
    root.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    source = HERE / "source_python.py"
    subprocess.run([python, source, "--provision-pto"], check=True)
    if archive is None:
        archive = root / "a6-hscb.pyz"
        if not archive.exists():
            subprocess.run(
                [python, source, "--script", HERE / "make_hscb_smoke.py", "--", archive, "--host-arch", host_arch],
                check=True,
            )
    if models is None and not six_stage_only:
        models = root / "models"
        if not models.exists():
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                staged = Path(scratch) / "models"
                subprocess.run(
                    [
                        python,
                        HERE / "model_cases/prepare.py",
                        "all",
                        "--pto-isa",
                        REPO / "build/pto-isa",
                        "--output",
                        staged,
                        "--jobs",
                        str(jobs),
                    ],
                    check=True,
                )
                staged.rename(models)
    checkout = subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()
    archive_hash = fingerprint(archive)
    directory = root / "prepared"
    directory.mkdir(exist_ok=True)
    for case in (limits.FULL_WAVE,) if six_stage_only else CASES:
        target = directory / case
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=directory) as scratch:
                staged = Path(scratch) / "package"
                staged.mkdir()
                bundle = None if case == limits.FULL_WAVE else models / case / "bundle"
                record = limits.prepare(archive, staged, bundle)
                if record["case"]["case"] != case:
                    raise ValueError(f"Prepared bundle for {case} contains {record['case']['case']}")
                staged.rename(target)
        record = limits._read_prepared(target)
        verified_build(REPO, target, "hscb")
        if (record["case"]["case"], record["checkout_revision"], record["archive_sha256"]) != (
            case,
            checkout,
            archive_hash,
        ):
            raise ValueError(f"{target} belongs to a different case or build. Choose a new output root.")
        print(f"{case}: {record['case']['validation']['reference_count']} references, prepared", flush=True)


def collect(root, device, cases, passes=limits.PASSES):
    queue = shutil.which("task-submit")
    if queue:
        # Some deployed clients print valid help and exit 1.
        subprocess.run([queue, "--help"], check=False)
        subprocess.run([queue, "--skill"], check=True)
    elif os.environ.get("TASK_DEVICE") != str(device):
        raise ValueError(f"Select the existing single-card field allocation with TASK_DEVICE={device}")
    failed = []
    for case in cases:
        package = root / "prepared" / case
        build = limits._read_prepared(package)
        output = root / "results" / case
        if build["case"]["case"] != case:
            raise ValueError(f"{package} is for a different case")
        for name in passes:
            try:
                done = limits._completed_passes(output)
                for _, info in done.values():
                    if info["build"] != build or info["board"]["device"] != device:
                        raise ValueError("Saved passes refer to different inputs or device. Select a new output root.")
                if name == "ideal":
                    # Verify the formal timings, numerical results and actual HSCB waits before cold PGO.
                    limits.analyze(output)
                if name in done:
                    print(f"{case}/{name}: already completed", flush=True)
                    continue
                # The six-stage 011 cohort uses 1+10 at each level. The other six
                # cases use the historical seven-case formal counts for L0 and L2.
                warmup = 1 if case == limits.FULL_WAVE else 2
                rounds = 5 if name == "l2" and case != limits.FULL_WAVE else 10
                if name == "ideal":
                    warmup, rounds = 0, 2
                command = [
                    sys.executable,
                    str(HERE / "hscb_limits.py"),
                    "run",
                    str(package),
                    str(output),
                    "--pass",
                    name,
                    "--warmup",
                    str(warmup),
                    "--rounds",
                    str(rounds),
                ]
                if queue:
                    flags = []
                    for var in (
                        "ASCEND_HOME_PATH",
                        "ASCEND_OPP_PATH",
                        "LD_LIBRARY_PATH",
                        "PYTHONPATH",
                        "ASCEND_GLOBAL_LOG_LEVEL",
                        "ASCEND_MODULE_LOG_LEVEL",
                        "ASCEND_SLOG_PRINT_TO_STDOUT",
                    ):
                        if var in os.environ:
                            flags.extend(("--env", var))
                    command = [queue, "--device", str(device), *flags, "--run", shlex.join(command)]
                subprocess.run(command, check=True)
                if name not in limits._completed_passes(output):
                    raise ValueError("The run returned without a completed feedback.json")
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
                failed.append(f"{case}/{name}: {exc}")
                print(failed[-1], file=sys.stderr, flush=True)
                break
    return int(bool(failed))


def handoff_rows(trace, run):
    rows = []
    for event in trace["traceEvents"]:
        if event.get("cat") != "calendar_handoff":
            continue
        args = event["args"]
        duration = args["handoff_us"] if "from_task" in args else args["first_row_setup_us"]
        phases = args["phase_exclusive_us"]
        if not math.isclose(math.fsum(phases.values()), duration, abs_tol=0.001):
            raise ValueError(f"Run {run}, worker {args['worker_id']}: phase totals disagree with handoff duration")
        rows.append({**args, "run": run, "duration_us": duration})
    if not any("from_task" in row for row in rows):
        raise ValueError(f"Run {run}: swimlane has no same-worker handoffs")
    return rows


def handoff_table(rows):
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row.get("from_task"), row["to_task"]].append(row)
    yield "### 同核交接分项"
    yield ""
    yield "沿用主线 Scheduler View 的互斥归属，单位 µs。每个分项取组内均值。"
    yield ""
    yield "| 同一 worker | 样本 | 间隔均值 / P50 / P95 | 前驱收尾 | 后继准备 | 等输入 | 其他及未归属 |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"
    for (pred, succ), group in sorted(
        groups.items(), key=lambda item: (item[0][0] is not None, item[0][0] or 0, item[0][1])
    ):
        durations = [row["duration_us"] for row in group]
        p95 = quantiles(durations, n=20, method="inclusive")[18] if len(durations) > 1 else durations[0]
        phases = collections.Counter()
        for row in group:
            for name, value in row["phase_exclusive_us"].items():
                owner = name.split()[0]
                phases[owner if owner in ("Finish", "Prepare", "Wait") else "Other"] += value
        origin = "首行" if pred is None else f"t{pred}"
        yield (
            f"| {origin} → t{succ} | {len(group)} | {mean(durations):.3f} / {median(durations):.3f} / {p95:.3f} | "
            + " | ".join(f"{phases[name] / len(group):.3f}" for name in ("Finish", "Prepare", "Wait", "Other"))
            + " |"
        )
    yield ""
    sample = max((row for row in rows if "from_task" in row), key=lambda row: row["duration_us"])
    yield (
        f"最长实测交接来自第 {sample['run']} 轮 worker {sample['worker_id']} 的 "
        f"t{sample['from_task']}[{sample['from_block']}] → t{sample['to_task']}[{sample['to_block']}]，"
        f"共 {sample['duration_us']:.3f} µs。"
    )
    for phase, value in sample["phase_exclusive_us"].items():
        yield f"- {phase} 为 {value:.3f} µs"


def export_chain_handoffs(output, l2):
    rows = []
    hwts = collections.Counter()
    hscb_waits = 0
    samples = l2["samples"]
    center = l2["kernel_timing_us"]["kernel_window"]["median"]
    representative = min(samples, key=lambda row: abs(row["timing_us"]["kernel_window"] - center))
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        for sample in samples:
            run = sample["run"]
            trace = output / sample["trace"]
            converted = Path(scratch) / f"l2-run{run}.json"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "simpler_setup.tools.swimlane_converter",
                    str(trace),
                    "--deps-json",
                    str(trace.parent / "deps.json"),
                    "-o",
                    str(converted),
                ],
                cwd=REPO,
                check=True,
            )
            view = limits.read_json(converted)
            rows.extend(handoff_rows(view, run))
            hwts.update(
                event["name"].rsplit(" · ", 1)[-1]
                for event in view["traceEvents"]
                if event.get("cat") == "calendar_handoff_function"
            )
            hscb_waits += sum(
                event["kind"] == "hscb_wait_satisfied"
                for event in limits.read_json(trace)["calendar_task_events"]["records"]
            )
            if sample is representative:
                shutil.copyfile(converted, output / f"swimlane-L2-run{run}.json")
    save_json(output / "l2-handoffs.json", rows)
    return [
        *handoff_table(rows),
        "",
        "| L2 事件 | 正式轮合计 |",
        "| --- | ---: |",
        f"| HSCB 等待满足 | {hscb_waits} |",
        f"| HWTS 前驱完成等待 | {hwts['HWTS completion wait']} |",
        f"| HWTS 后继输入 barrier | {hwts['HWTS input barrier']} |",
        "",
        f"代表泳道为 `swimlane-L2-run{representative['run']}.json`。逐条记录在 `l2-handoffs.json`。",
    ]


def report_chain(root, *, handoffs=False):
    output = root / "results" / limits.FULL_WAVE
    data = limits.analyze(output, require_l0=False)
    l2_attempt = output / data["passes"]["l2"]
    l2_info = limits.read_json(l2_attempt / "feedback.json")
    l0 = data.get("L0_actual", {}).get("host_timing_us", {})
    l2 = data["L2_profiled"]["kernel_timing_us"]
    receipt = data["build"]["runtime_receipt"]
    lines = [
        "# A6 六段链重基验证",
        "",
        f"实测 checkout `{data['build']['checkout_revision']}`，PTO-ISA `{receipt['pto_isa_pin']}`，"
        f"设备 {data['board']['device']}。L2 CANN 全局日志等级为 "
        f"`{l2_info.get('log_environment', {}).get('ASCEND_GLOBAL_LOG_LEVEL', '未记录')}`。",
        "",
        "以下为正式轮均值 / P50，单位 µs。",
        "",
        "| 指标 | 时间 |",
        "| --- | ---: |",
    ]
    for name, value in (
        ("AICore L0", l0.get("aicore_us")),
        ("Device L0", l0.get("device_us")),
        ("L2 核窗口", l2["kernel_window"]),
        ("零间隙模型", l2["model_0us"]),
        ("固定 1 µs 交接模型", l2["model_1us"]),
        ("段内错峰", l2["within_stage_skew"]),
        ("五处段间空白之和", l2["sum_gaps"]),
    ):
        if value is not None:
            lines.append(f"| {name} | {stat_pair(value)} |")
    lines.extend(
        [
            "",
            "| 交接 | 前段末次业务返回到后段首核 | 前段最后 finish 到后段首核 | 后段成员延迟 P50 | 后段成员延迟 P95 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for edge, metrics in data["L2_profiled"]["handoff_timing_us"].items():
        keys = ("gap_us", "finish_to_start_first_us", "finish_to_start_p50_us", "finish_to_start_p95_us")
        lines.append(f"| {edge} | " + " | ".join(stat_pair(metrics[key]) for key in keys) + " |")
    rows = data["L2_profiled"]["samples"]
    clock = data["L2_profiled"]["clock_freq_hz"]
    lines.extend(
        [
            "",
            "| 阶段 | 执行成员 | 最慢成员 | 阶段跨度 | 段内错峰 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for index, first in enumerate(rows[0]["stages"]):
        keys = ("max_member_duration_cycles", "stage_span_cycles", "within_stage_skew_cycles")
        values = [stat_pair(limits._stats(row["stages"][index][key] * 1e6 / clock for row in rows)) for key in keys]
        lines.append(f"| t{index} | {first['members']} | " + " | ".join(values) + " |")
    shapes = {row["proof"]["layout"] for row in rows}
    lines.extend(
        [
            "",
            f"HSCB 五个阈值、终点 434/434 与正常返回均已通过 {len(rows)} 轮 L2 检查。",
            f"本批记录到 {len(shapes)} 种实际落核形状。逐轮数据和原始日志保留在同目录。",
        ],
    )
    result = output / "rebase-summary.md"
    write_report(result, "\n".join(lines) + "\n")
    if handoffs:
        lines.extend(["", *export_chain_handoffs(output, data["L2_profiled"])])
        write_report(result, "\n".join(lines) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("root", type=Path)
    prep.add_argument("--host-arch", choices=("x86_64", "aarch64"), default="x86_64")
    prep.add_argument("--jobs", type=int, default=3)
    prep.add_argument("--archive", type=Path, help="reuse a package built with this checkout and toolchain")
    prep.add_argument("--models", type=Path, help="reuse the output of the same checkout's model_cases/prepare.py all")
    prep.add_argument("--six-stage-only", action="store_true", help="prepare only full_wave_mix_chain")
    run = commands.add_parser("collect")
    run.add_argument("root", type=Path)
    run.add_argument("--device", type=int, required=True)
    run.add_argument("--case", action="append", choices=CASES, help="repeat for a subset; defaults to all seven")
    run.add_argument(
        "--pass",
        action="append",
        choices=limits.PASSES,
        dest="passes",
        help="repeat for a subset; defaults to L0, L2 and cold Host replay",
    )
    report = commands.add_parser("report-chain", help="summarize existing six-stage L2 and any L0 results")
    report.add_argument("root", type=Path)
    report.add_argument("--handoffs", action="store_true", help="export and summarize mainline Scheduler View data")
    args = parser.parse_args()
    try:
        if args.action == "report-chain":
            print(report_chain(args.root.resolve(strict=True), handoffs=args.handoffs))
            return 0
        if args.action == "prepare":
            from source_python import select_checkout  # noqa: PLC0415

            select_checkout()
            prepare(
                args.root.resolve(),
                args.host_arch,
                args.jobs,
                args.archive.resolve(strict=True) if args.archive else None,
                args.models.resolve(strict=True) if args.models else None,
                six_stage_only=args.six_stage_only,
            )
            return 0
        if args.device < 0:
            parser.error("--device must be nonnegative")
        passes = tuple(name for name in limits.PASSES if args.passes is None or name in args.passes)
        return collect(args.root.resolve(strict=True), args.device, tuple(dict.fromkeys(args.case or CASES)), passes)
    except (OSError, ValueError, KeyError, ImportError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
