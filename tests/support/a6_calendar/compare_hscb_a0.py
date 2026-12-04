#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare A6 CntNotify (A0) with HSCB using one verified six-stage package."""

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

from hscb_pair import l0_samples
from hscb_smoke import (
    HOST_RUNTIME,
    device_lock,
    failure_log_lines,
    native_host_arch,
    unpack,
    verify_bundle,
    verify_host_elf,
    verify_round,
)
from peer_ipc0 import fingerprint, identify_board, read_json, run_native
from run_full_wave import EXECUTIONS, REPO, RUNTIME, STAGES, _verify_counter_bind, measure_swimlane

AICORE_OBJECT = "a6/onboard/host_build_graph/aicore_kernel.o"
L0_ORDER = ("A0", "B", "B", "A0")
MEMBERS = [blocks * len(roles) for blocks, roles in STAGES]


def select_a0(explicit, *, verified_build, build_a0):
    build = REPO / "build"
    if build.resolve() != build:
        raise ValueError("A0 requires a build directory in this checkout")

    def check(root, *, local=True):
        if local and (root.resolve() != root or not root.is_relative_to(build)):
            raise ValueError(f"A0 must come from this checkout's build directory: {root}")
        receipt = verified_build(REPO, root, "cntnotify")
        verify_host_elf(root / HOST_RUNTIME, native_host_arch())
        return root, receipt

    if explicit is not None:
        return check(explicit.resolve(strict=True), local=False)

    cache = build / "a6-a0-compare"
    if cache.resolve() != cache:
        raise ValueError(f"A0 comparison build root is not local: {cache}")
    for candidate in (build, *sorted(cache.glob("cntnotify-*"))):
        try:
            return check(candidate)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    cache.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="cntnotify-", dir=cache))
    print(f"Building A0 only in {root}", flush=True)
    build_a0(root)
    return check(root)


def _build_a0(root):
    from simpler_setup.a6_calendar_manifest import record_build  # noqa: PLC0415
    from simpler_setup.runtime_builder import RuntimeBuilder  # noqa: PLC0415

    builder = RuntimeBuilder("a6")
    builder._LIB_DIR = root / "lib"
    builder._CACHE_DIR = root / "cache"
    binaries = builder.get_binaries(RUNTIME, build=True, profiling_config={"SIMPLER_DFX": "1"})
    record_build(REPO, root, "cntnotify", binaries, builder._CACHE_DIR)


def prepare(archive, a0_root, package, a0):
    from source_python import select_checkout  # noqa: PLC0415

    receipt_b = unpack(archive, package)
    verify_bundle(package)

    select_checkout()
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    # Use the same source-stamp, PTO pin and four-image validator for both arms.
    (package / "a6-runtime.json").write_text(json.dumps(receipt_b), encoding="utf-8")
    verified_build(REPO, package, "hscb")
    root, receipt_a0 = select_a0(a0_root, verified_build=verified_build, build_a0=_build_a0)
    if receipt_a0["runtime_sha256"][AICORE_OBJECT] == receipt_b["runtime_sha256"][AICORE_OBJECT]:
        raise ValueError("A0 and B have the same AICore object")
    for name in receipt_a0["runtime_sha256"]:
        stage = a0 / "lib" / name
        stage.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "lib" / name, stage)
    (a0 / "a6-runtime.json").write_text(json.dumps(receipt_a0), encoding="utf-8")
    verified_build(REPO, a0, "cntnotify")
    return {
        "archive_sha256": fingerprint(archive),
        "native_runner_sha256": fingerprint(package / "bin/native-runner"),
        "callable_sha256": fingerprint(package / "bundle/callable.bin"),
        "host_arch": native_host_arch(),
        "a0_build_root": str(root.relative_to(REPO) if root.is_relative_to(REPO) else root),
        "A0": receipt_a0,
        "B": receipt_b,
    }


def _verify_a0_logs(rank):
    paths = sorted((rank / "host").glob("host.*.log"))
    lines = [line for path in paths for line in path.read_text(errors="replace").splitlines()]
    return _verify_counter_bind(lines, "cntnotify")


def verify_a0_round(path):
    span = measure_swimlane(path, require_completion_events=False)
    raw = read_json(path)
    events = raw["calendar_task_events"]
    rows = events["records"]
    epoch = raw["aicore_tasks"][0][6]
    ends = Counter(row["task_id"] for row in rows if row["kind"] == "kernel_end")
    if (
        raw["metadata"].get("platform") != "a6"
        or events["dropped"] != 0
        or events.get("unmatched_deferred_updates") != 0
        or any(row["run_epoch"] != epoch for row in rows)
        or ends != dict(enumerate(MEMBERS))
        or span["executions"] != EXECUTIONS
    ):
        raise ValueError(f"Incomplete A0 L2 trace: {path}")
    peer = [row["kind"] for row in rows if row["kind"].startswith(("peer_dmb_", "hscb_"))]
    if peer or events.get("hscb_group_count") or events.get("hscb_terminal"):
        raise ValueError(f"A0 trace shows a peer or HSCB route: {sorted(set(peer))}")
    return {
        "epoch": epoch,
        "members": MEMBERS,
        "gaps_us": span["handoff_us"],
        "layout": span["placement_sha256"],
        "peer_events": 0,
    }


def one_job(package, libs, device, output, report, save, arm, level):
    rounds = 1 if level == 2 else 5
    folder = output / f"{len(report['runs']) + 1}-{arm}-L{level}"
    run = {"arm": arm, "level": level, "warmup": 1, "rounds": rounds, "directory": folder.name}
    report["runs"].append(run)
    save()
    run["result"] = run_native(
        package / "bin/native-runner",
        package / "bundle",
        libs[arm],
        RUNTIME,
        device,
        folder,
        level=level,
        warmup=1,
        rounds=rounds,
    )
    rank = folder / "rank0"
    if arm == "A0":
        run["cntnotify_bind_slots"] = _verify_a0_logs(rank)
    if level == 2:
        formal = sorted((rank / "run1").glob("chip_swimlane_records*.json"))
        if len(formal) != 1:
            raise ValueError(f"Expected one formal L2 capture under {rank / 'run1'}, got {len(formal)}")
        run["formal_trace"] = str(formal[0].relative_to(output))
        run["capture"] = (verify_a0_round if arm == "A0" else verify_round)(formal[0])
    else:
        run["samples"] = l0_samples(rank, warmup=1, rounds=rounds)
    save()
    return run


def compare(package, a0, output, report, save):
    libs = {"A0": a0 / "lib/a6/onboard", "B": package / "lib/a6/onboard"}
    with device_lock():
        board = identify_board(package / "bin/cntnotify_probe")
        report["board"] = board
        save()
        if (board.get("aic"), board.get("aiv")) != (54, 54):
            raise ValueError("The six-stage comparison needs one 54C+54V A6")
        device = board["device"]
        a0_l2 = one_job(package, libs, device, output, report, save, "A0", 2)
        b_l2 = one_job(package, libs, device, output, report, save, "B", 2)
        report["same_observed_l2_layout"] = a0_l2["capture"]["layout"] == b_l2["capture"]["layout"]
        if not report["same_observed_l2_layout"]:
            raise ValueError("The two formal L2 captures have different worker/block placement. L0 was skipped")
        a0_gaps = a0_l2["capture"]["gaps_us"]
        b_gaps = b_l2["capture"]["gaps_us"]
        report["L2_B_minus_A0_gaps_us"] = {name: b_gaps[name] - gap for name, gap in a0_gaps.items()}
        save()
        for arm in L0_ORDER:
            one_job(package, libs, device, output, report, save, arm, 0)

    summary = {}
    for arm in libs:
        samples = [sample for run in report["runs"] if run["arm"] == arm for sample in run.get("samples", [])]
        summary[arm] = {
            name: {
                "mean": statistics.mean(row[name] for row in samples),
                "median": statistics.median(row[name] for row in samples),
            }
            for name in ("aicore_us", "device_us")
        }
    report["L0"] = summary
    report["B_minus_A0_us"] = {
        name: {metric: summary["B"][name][metric] - summary["A0"][name][metric] for metric in ("mean", "median")}
        for name in ("aicore_us", "device_us")
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pyz",
        type=Path,
        nargs="?",
        default=REPO / "build/a6-hscb-smoke.pyz",
        help="The verified package for this Linux host (default: build/a6-hscb-smoke.pyz in this checkout)",
    )
    parser.add_argument("--output", required=True, type=Path, help="New directory for feedback.json and raw captures")
    parser.add_argument("--a0-root", type=Path, help="A0 build root with a verified receipt for the current sources")
    parser.add_argument(
        "--prepare-only", action="store_true", help="Verify the package and prepare A0 without a device"
    )
    args = parser.parse_args(argv)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    path = output / "feedback.json"
    report = {"status": "preparing", "runs": []}

    def save():
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    save()
    try:
        with tempfile.TemporaryDirectory(dir=output) as temp:
            package, a0 = Path(temp) / "B", Path(temp) / "A0"
            report["build"] = prepare(args.pyz.resolve(strict=True), args.a0_root, package, a0)
            if args.prepare_only:
                report["status"] = "prepared"
            else:
                report["status"] = "running"
                save()
                compare(package, a0, output, report, save)
                report["status"] = "completed"
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        ImportError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
    ) as exc:
        report.update(status="failed", error=str(exc), log_lines=failure_log_lines(output))
        print(f"Failed: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        report["status"] = "interrupted"
        return 130
    finally:
        save()
    print(f"{report['status']}: {path}", flush=True)
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
