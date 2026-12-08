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
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import hscb_limits as limits
from hscb_smoke import native_host_arch
from hscb_suite_report import stat_pair, write_report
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


def report_chain(root):
    output = root / "results" / limits.FULL_WAVE
    data = limits.analyze(output)
    l0_attempt = output / data["passes"]["l0"]
    l0_info = limits.read_json(l0_attempt / "feedback.json")
    l0 = data["L0_actual"]["host_timing_us"]
    l2 = data["L2_profiled"]["kernel_timing_us"]
    receipt = data["build"]["runtime_receipt"]
    lines = [
        "# A6 六段链重基验证",
        "",
        f"实测 checkout `{data['build']['checkout_revision']}`，PTO-ISA `{receipt['pto_isa_pin']}`，"
        f"设备 {data['board']['device']}。L0 CANN 全局日志等级为 "
        f"`{l0_info.get('log_environment', {}).get('ASCEND_GLOBAL_LOG_LEVEL', '未记录')}`。",
        "",
        "以下为正式轮均值 / P50，单位 µs。",
        "",
        "| 指标 | 时间 |",
        "| --- | ---: |",
    ]
    for name, value in (
        ("AICore L0", l0["aicore_us"]),
        ("Device L0", l0["device_us"]),
        ("L2 核窗口", l2["kernel_window"]),
        ("零间隙模型", l2["model_0us"]),
        ("固定 1 µs 交接模型", l2["model_1us"]),
        ("段内错峰", l2["within_stage_skew"]),
        ("五处段间空白之和", l2["sum_gaps"]),
    ):
        lines.append(f"| {name} | {stat_pair(value)} |")
    lines.extend(
        [
            "",
            "| 交接 | 前段末次业务返回到后段首核 | 前段最后 finish 到后段各成员的延迟 P50 |",
            "| --- | ---: | ---: |",
        ]
    )
    for edge, metrics in data["L2_profiled"]["handoff_timing_us"].items():
        lines.append(f"| {edge} | {stat_pair(metrics['gap_us'])} | {stat_pair(metrics['finish_to_start_p50_us'])} |")
    rows = data["L2_profiled"]["samples"]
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
    commands.add_parser("report-chain", help="summarize existing six-stage L0/L2 results").add_argument(
        "root", type=Path
    )
    args = parser.parse_args()
    try:
        if args.action == "report-chain":
            print(report_chain(args.root.resolve(strict=True)))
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
