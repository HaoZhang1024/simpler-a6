#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run or inspect one A6 SRAM calendar diamond and match V-to-C return hints in its raw L2."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def calendar_events(raw):
    if "calendar_task_events" in raw:
        return raw["calendar_task_events"]
    if raw.get("metadata", {}).get("runtime") in ("percounter", "percounter_hscb"):
        return raw.get("percounter_task_events", {})
    return {}


def inspect_trace(path, *, sources=(1, 2), target=3, diamond=True):
    raw = read_json(path)
    meta = raw.get("metadata", {})
    section = calendar_events(raw)
    rows = section.get("records", [])
    cores = meta.get("core_types", [])
    platform = meta.get("platform")
    report = {"file": path.name, "status": "trace_incomplete", "runtime": meta.get("runtime"), "platform": platform}
    if platform is not None and platform != "a6":
        return {**report, "status": "platform_mismatch"}
    if raw.get("chip_swimlane_level") != 2 or not isinstance(cores, list) or not rows or section.get("dropped") != 0:
        return report
    archived = meta.get("runtime") in ("percounter", "percounter_hscb") and "percounter_task_events" in raw
    model = meta.get("scheduler_model", "calendar" if archived else None)
    if model != "calendar" or section.get("unmatched_deferred_updates", 0) != 0:
        return report
    if any(not isinstance(r.get("run_epoch"), int) or not isinstance(r.get("cycles"), int)
           or not isinstance(r.get("worker_id"), int) or not 0 <= r["worker_id"] < len(cores) for r in rows):
        return report
    epochs = {r["run_epoch"] for r in rows}
    if len(epochs) != 1:
        return report
    branches = [r for r in rows if r.get("task_id") in sources and cores[r["worker_id"]] == "aiv"]
    join = [r for r in rows if r.get("task_id") == target and cores[r["worker_id"]] == "aic"]
    shape = {(r.get("task_id"), cores[r["worker_id"]]) for r in rows if r["kind"] == "kernel_end"}
    if diamond and shape != {(0, "aic"), (1, "aiv"), (2, "aiv"), (3, "aic")}:
        return report
    sends = [r for r in rows if r["kind"] == "peer_dmb_published"]
    received = [r for r in join if r["kind"] == "peer_dmb_mov_changed"]
    report.update(epoch=next(iter(epochs)), branch_events=dict(Counter(r["kind"] for r in branches)),
                  join_events=dict(Counter(r["kind"] for r in join)))
    matches = []
    for rx in received:
        token = rx.get("token")
        if not isinstance(token, int):
            continue
        # Begin is before the store; the sender's publication timestamp can follow the receiver's sample.
        writes = [r for r in sends if r.get("token") == token and r.get("target_worker") == rx["worker_id"]]
        if len(writes) != 1 or writes[0] not in branches:
            continue
        tx = writes[0]
        begin = [r for r in branches if r["kind"] == "peer_dmb_write_begin"
                 and (r["task_id"], r["worker_id"], r.get("target_worker"), r.get("token")) ==
                 (tx["task_id"], tx["worker_id"], rx["worker_id"], token)
                 and r["cycles"] <= min(rx["cycles"], tx["cycles"])]
        if len(begin) != 1:
            continue
        rechecks = [r.get("ready_inputs", r.get("count")) for r in join if r["kind"] == "peer_dmb_observed"
                    and r["worker_id"] == rx["worker_id"] and r.get("token") == token
                    and r["cycles"] >= rx["cycles"]]
        credits = [r["cycles"] for r in branches if r["kind"] == "completion_issue"
                   and r["worker_id"] == tx["worker_id"] and r["task_id"] == tx["task_id"]
                   and r.get("block_index") == tx.get("block_index") and r.get("contribution") == 1
                   and r["cycles"] <= begin[0]["cycles"]]
        matches.append({"from_task": tx["task_id"], "from_worker": tx["worker_id"], "to_task": target,
                        "to_worker": rx["worker_id"], "token": token, "write_begin": begin[0]["cycles"],
                        "issued": tx["cycles"], "observed_change": rx["cycles"], "ready_inputs": rechecks,
                        "completion_issue": credits})
    hints = any(r["kind"].startswith("peer_dmb_") for r in branches + join)
    ordered = sum(bool(m["completion_issue"]) and any(isinstance(n, int) and n > 0 for n in m["ready_inputs"])
                  for m in matches)
    report.update(status="matched_peer_change" if matches else ("unpaired_events" if hints else "no_peer_events"),
                  paired_count=len(matches), ordered_ready_pairs=ordered, samples=matches[:4])
    return report


def collect(folder):
    files = [folder] if folder.is_file() else sorted(folder.rglob("chip_swimlane_records*.json"))
    if not files:
        raise ValueError("No raw chip_swimlane_records*.json under the selected path")
    out = []
    for file in files:
        result = inspect_trace(file)
        result["file"] = file.name if folder.is_file() else str(file.relative_to(folder))
        out.append(result)
    return out


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def identify_board(identify):
    device = os.environ.get("TASK_DEVICE", "")
    if not device.isascii() or not device.isdecimal():
        raise ValueError("Run inside a single-device allocation with TASK_DEVICE")
    board = subprocess.run([identify.resolve(strict=True), device, "--identify"], capture_output=True,
                           text=True, timeout=30, check=False)
    if board.returncode:
        raise ValueError(f"A6 identification failed: {board.stderr.strip()}")
    identity = json.loads(board.stdout)
    if (identity.get("passed") is not True or identity.get("device") != int(device)
            or not identity["soc"].startswith("Ascend960")):
        raise ValueError("Expected the allocated Ascend960")
    return identity


def _runtime_directory(libs, runtime):
    # The field build can put a host_build_graph image in host_build_graph-hscb.
    # Accept that exact directory as well as the original onboard library root.
    return libs if (libs / "libhost_runtime.so").is_file() else libs / runtime


def image_hashes(runner, bundle, libs, runtime):
    names = ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o")
    directory = _runtime_directory(libs, runtime)
    images = [runner, bundle / "callable.bin", *(directory / n for n in names),
              directory.parent.parent / "dispatcher/libsimpler_aicpu_dispatcher.so"]
    return {f.name: fingerprint(f) for f in images}


@contextmanager
def _runner_libraries(libs, runtime, output):
    directory = _runtime_directory(libs, runtime)
    if directory.name == runtime:
        yield directory.parent
        return
    # The existing native runner looks up <onboard>/<runtime> and <onboard>/../dispatcher.
    # Give it those names for this invocation, leaving the field installation in place.
    with tempfile.TemporaryDirectory(prefix="runner-libs-", dir=output) as tmp:
        base = Path(tmp)
        onboard = base / "onboard"
        onboard.mkdir()
        (onboard / runtime).symlink_to(directory.resolve(strict=True), target_is_directory=True)
        (base / "dispatcher").symlink_to((directory.parent.parent / "dispatcher").resolve(strict=True),
                                        target_is_directory=True)
        yield onboard


def run_native(runner, bundle, libs, runtime, device, folder, *, level, warmup, rounds):
    rank = folder / "rank0"
    logs = rank / "ascend"
    logs.mkdir(parents=True)
    env = {**os.environ, "ASCEND_PROCESS_LOG_PATH": str(logs), "SIMPLER_DEVICE_STRACE_ENABLE": "1",
           "DSV41_RECORD_PATH": str(rank / "submissions.bin"), "DSV41_ORIGINAL_ORCH": str(bundle / "orchestration.so")}
    with _runner_libraries(libs, runtime, folder) as root, (folder / "console.log").open("w", encoding="utf-8") as log:
        command = [runner, bundle, root, str(device), "0", folder / "rootinfo", rank, str(level), str(warmup),
                   str(rounds), f"--runtime={runtime}"]
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
    verdict = read_json(rank / "result.json")
    console = (folder / "console.log").read_text(errors="replace").splitlines()
    expected = [f"run={i} scheduler_mode=5 profiling={level} warmup={int(i < warmup)}"
                for i in range(warmup + rounds)]
    if (verdict.get("passed") is not True or verdict.get("numerical_validation") is not True
            or verdict.get("device") != int(device) or verdict.get("runtime") != runtime
            or [line.strip() for line in console if line.strip().startswith("run=")] != expected):
        raise ValueError("Missing passing numerical check or calendar mode 5")
    return verdict


def run(args, feedback):
    board = identify_board(args.identify)
    feedback["board"] = board
    bundle = args.bundle.resolve(strict=True)
    case = read_json(bundle / "case.json")
    if "diamond" not in str(case.get("case", "")).lower() or case.get("device_count", 1) != 1:
        raise ValueError("Select the original single-device diamond bundle")
    if (bundle / "snapshot.txt").read_text().strip() != "analytical" or not (bundle / "reference").is_dir():
        raise ValueError("Expected an analytical snapshot and its reference outputs")
    libs = args.libraries.resolve(strict=True)
    runner = args.runner.resolve(strict=True)
    feedback.update(case=case["case"], variant=case.get("variant"), runtime=args.runtime,
                    images=image_hashes(runner, bundle, libs, args.runtime))
    folder = args.output.resolve()
    feedback["runner_result"] = run_native(runner, bundle, libs, args.runtime, board["device"], folder,
                                           level=2, warmup=0, rounds=1)
    return collect(folder / "rank0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    old = sub.add_parser("inspect", help="read a single archived diamond L2 run or trace")
    old.add_argument("capture", type=Path)
    live = sub.add_parser("run", help="one L2 run with the field-built SRAM runtime and the original bundle")
    for name in ("identify", "runner", "bundle", "libraries"):
        live.add_argument("--" + name, required=True, type=Path)
    live.add_argument("--runtime", choices=("percounter", "host_build_graph"), required=True)
    for entry in (old, live):
        entry.add_argument("--output", required=True, type=Path, help="new directory for feedback.json")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    feedback = {"action": args.action}
    try:
        feedback["traces"] = run(args, feedback) if args.action == "run" else collect(args.capture)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        feedback["error"] = str(exc)
    payload = json.dumps(feedback, indent=2, ensure_ascii=False)
    (args.output / "feedback.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return int("error" in feedback)


if __name__ == "__main__":
    sys.exit(main())
