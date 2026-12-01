#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the frozen SWA outputs and collect A6 HBG calendar timings."""

import argparse
import os
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from prepare import (
    EXPECTED_EXECUTIONS,
    EXPECTED_REFERENCES,
    REPO,
    git_head,
    read_json,
    save_json,
    sha256,
)

RUNTIME = "host_build_graph"
AICORE_WALL = "chip.run.runner_run.aicore_wall"
DEVICE_WALL = "chip.run.runner_run.device_wall"


def read_log(directory):
    logs = sorted((directory / "host").glob("host.*.log"))
    if not logs:
        raise ValueError(f"Missing Host logs in {directory}")
    return "\n".join(log.read_text(errors="replace") for log in logs)


def summarize_l0(log, warmup, rounds):
    sys.path[:0] = [str(REPO), str(REPO / "python")]
    from simpler_setup.tools.strace_timing import group_invocations, parse_spans  # noqa: PLC0415

    samples = []
    for invocation in group_invocations(parse_spans(log.splitlines())):
        spans = invocation.by_name()
        if AICORE_WALL in spans or DEVICE_WALL in spans:
            core, device = spans[AICORE_WALL].dur / 1_000, spans[DEVICE_WALL].dur / 1_000
            if core <= 0 or device < core:
                raise ValueError("Invalid SWA AICore or Device timing")
            samples.append({"epoch": invocation.inv, "aicore_us": core, "device_us": device})
    if len(samples) != warmup + rounds:
        raise ValueError(f"Expected {warmup + rounds} SWA timing pairs, got {len(samples)}")
    samples = samples[warmup:]
    return {
        "samples": samples,
        "aicore_mean_us": statistics.mean(row["aicore_us"] for row in samples),
        "device_mean_us": statistics.mean(row["device_us"] for row in samples),
    }


def summarize_l2(run, tasks):
    captures = sorted(run.glob("chip_swimlane_records*.json"))
    if len(captures) != 1:
        raise ValueError(f"Expected exactly one raw SWA swimlane in {run}, got {captures}")
    capture = captures[0]
    raw = read_json(capture)
    meta = raw["metadata"]
    if (
        raw.get("chip_swimlane_level") != 2
        or meta.get("runtime") != RUNTIME
        or meta.get("scheduler_model") != "calendar"
        or meta.get("platform") != "a6"
    ):
        raise ValueError(f"{run} does not contain an A6 HBG calendar L2 capture")
    cores = meta["core_types"]
    frequency = int(meta["clock_freq_hz"])
    if frequency <= 0 or Counter(cores) != Counter({"aic": 54, "aiv": 54}):
        raise ValueError("Expected 54 cube and 54 vector workers with a valid device clock")
    mapping = {}
    with (run / "source-task-map.txt").open(encoding="utf-8") as rows:
        for line in rows:
            source, target = line.split()
            if source in tasks:
                if int(target) in mapping:
                    raise ValueError("Multiple SWA source tasks map to the same runtime task")
                mapping[int(target)] = source
    if set(mapping.values()) != set(tasks):
        raise ValueError("SWA source-task map differs from the replay plan")
    seen = defaultdict(Counter)
    starts = defaultdict(list)
    ends = defaultdict(list)
    epochs = set()
    for row in raw["aicore_tasks"]:
        core, task, _, begin, end, _, epoch, block, blocks = map(int, row)
        source = mapping[task]
        if not (0 <= core < len(cores) and 0 < begin <= end and 0 <= block < blocks == tasks[source]["blocks"]):
            raise ValueError(f"Invalid SWA worker interval {row}")
        epochs.add(epoch)
        seen[source][block, cores[core]] += 1
        starts[source].append(begin)
        ends[source].append(end)
    if len(raw["aicore_tasks"]) != EXPECTED_EXECUTIONS or len(epochs) != 1:
        raise ValueError("Unexpected execution count or epoch in SWA L2 capture")
    for source, task in tasks.items():
        expected = Counter(
            (block, role)
            for block in range(task["blocks"])
            for role, kernel in zip(("aic", "aiv"), task["kernels"][:2])
            if kernel >= 0
        )
        if seen[source] != expected:
            raise ValueError(f"Missing or duplicated worker executions on source task {source}")
    first = min(min(values) for values in starts.values())
    scale = 1_000_000 / frequency
    return {
        "capture": str(capture),
        "clock_freq_hz": frequency,
        "executions": EXPECTED_EXECUTIONS,
        "worker_wall_us": (max(max(values) for values in ends.values()) - first) * scale,
        "tasks": {
            source: {
                "first_start_us": (min(starts[source]) - first) * scale,
                "last_end_us": (max(ends[source]) - first) * scale,
            }
            for source in tasks
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=int)
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    device, build = args.device, args.build_dir.resolve()
    if device < 0 or os.environ.get("TASK_DEVICE", str(device)) != str(device):
        parser.error("Use the allocated A6 device")
    if not os.environ.get("ASCEND_HOME_PATH"):
        parser.error("Load the CANN SDK before running SWA")
    metadata = read_json(build / "build.json")
    if (
        metadata["platform"] != "a6"
        or metadata["runtime"] != RUNTIME
        or metadata["case"] != "swa"
        or metadata["simpler_commit"] != git_head(REPO)
        or metadata["references"] != EXPECTED_REFERENCES
        or metadata["executions"] != EXPECTED_EXECUTIONS
    ):
        parser.error("Prepare SWA on this checkout before running it")
    runner, bundle = build / "host/native-runner", build / "bundle"
    for path, key in (
        (runner, "runner_sha256"),
        (bundle / "callable.bin", "callable_sha256"),
        (bundle / "plan-rank0.bin", "plan_sha256"),
    ):
        if sha256(path) != metadata[key]:
            raise ValueError(f"Prepared SWA artifact has changed: {path}")
    libraries = REPO / "build/lib/a6/onboard"
    runtime_files = {
        name: libraries / RUNTIME / name for name in ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o")
    }
    runtime_files["dispatcher"] = libraries.parent / "dispatcher/libsimpler_aicpu_dispatcher.so"
    output = args.output.resolve()
    artifact_hashes = {name: sha256(path) for name, path in runtime_files.items()}
    output.mkdir(parents=True)
    summary = {"build": metadata, "runtime_sha256": artifact_hashes, "device": device}
    for level, rounds in ((0, 10), (2, 1)):
        warmup = 2
        destination = output / f"L{level}"
        ascend = destination / "ascend"
        ascend.mkdir(parents=True)
        rank = destination / "rank0"
        with (destination / "console.log").open("w", encoding="utf-8") as log:
            subprocess.run(
                [
                    runner,
                    bundle,
                    libraries,
                    str(device),
                    "0",
                    destination / "rootinfo",
                    rank,
                    str(level),
                    str(warmup),
                    str(rounds),
                    f"--runtime={RUNTIME}",
                ],
                env={**os.environ, "ASCEND_PROCESS_LOG_PATH": str(ascend), "SIMPLER_DEVICE_STRACE_ENABLE": "1"},
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        result = read_json(rank / "result.json")
        if not all(
            result[key] for key in ("passed", "snapshot_inputs", "validated_against_fused_prefix", "numerical_validation")
        ):
            raise ValueError(f"Frozen SWA numerical validation failed for L{level}")
        log = read_log(rank)
        bindings = [
            tuple(map(int, pair))
            for pair in re.findall(r"A6 calendar: CntNotify bind add_offset=0x20 slots=(\d+) expected=(\d+)", log)
        ]
        if not bindings or any(count <= 0 or count != expected for count, expected in bindings):
            raise ValueError(f"L{level} did not record a complete A6 CntNotify binding")
        report = {
            "validated_references": EXPECTED_REFERENCES,
            "warmup": warmup,
            "rounds": rounds,
            "cntnotify_slots": sorted({count for count, _ in bindings}),
        }
        if level == 0:
            report.update(summarize_l0(log, warmup, rounds))
        else:
            report.update(summarize_l2(rank / f"run{warmup}", metadata["source_tasks"]))
        summary[f"L{level}"] = report
        save_json(output / "summary.json", summary)
        print(f"SWA L{level}: {EXPECTED_REFERENCES} reference buffers validated in every round", flush=True)
    print(f"SWA results: {output / 'summary.json'}")


if __name__ == "__main__":
    main()
