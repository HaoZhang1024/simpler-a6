#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Prepare, collect and analyze separate A6 HSCB case invocations."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median, quantiles

from hscb_pair import l0_samples
from hscb_smoke import (
    NATIVE_RUNNER,
    device_lock,
    failure_log_lines,
    native_host_arch,
    unpack,
    verify_bundle,
    verify_round,
)
from peer_ipc0 import fingerprint, identify_board, read_json, run_native
from run_full_wave import CLUSTERS, REPO, RUNTIME, STAGES, _capture_file, initial_and_expected

WARMUP = 1
ROUNDS = 10
MEMBERS = tuple(blocks * len(roles) for blocks, roles in STAGES)
EDGES = tuple((i, i + 1) for i in range(len(STAGES) - 1))
FULL_WAVE = "full_wave_mix_chain"
LEVELS = {"l0": 0, "l2": 2}
PASSES = (*LEVELS, "ideal")
FULL_WAVE_CASE = {"case": FULL_WAVE, "kernel_count": 2, "validation": {"kind": "analytical", "reference_count": 6}}
PREPARED_MANIFEST = "prepared.json"


def _artifact_hashes(package):
    files = {}
    for folder in ("bin", "lib", "bundle", "case-bundle"):
        directory = package / folder
        if directory.is_symlink():
            raise ValueError(f"Prepared inputs must have local directories: {directory}")
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"Prepared inputs must be regular files: {path}")
            if path.is_file():
                files[path.relative_to(package).as_posix()] = fingerprint(path)
    return files


def prepare(archive, package, model_bundle=None):
    if platform.system() != "Linux":
        raise ValueError("Preparing the native A6 HSCB package requires Linux")
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    receipt = unpack(archive, package)
    (package / "a6-runtime.json").write_text(json.dumps(receipt), encoding="utf-8")
    verified_build(REPO, package, "hscb")
    verify_bundle(package)
    revision = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    if model_bundle is None:
        bundle = package / "bundle"
        _verify_full_wave_bundle(bundle)
        case = FULL_WAVE_CASE
        producer = None
    else:
        bundle = package / "case-bundle"
        producer = read_json(model_bundle.parent / "build.json")
        shutil.copytree(model_bundle, bundle, symlinks=True)
        case = _verify_model_bundle(package / NATIVE_RUNNER, bundle)
    files = _artifact_hashes(package)
    if producer is not None:
        expected = {
            **case,
            "bundle_sha256": {
                name.split("/", 1)[1]: digest for name, digest in files.items() if name.startswith("case-bundle/")
            },
            "simpler_commit": revision,
            "pto_isa_commit": receipt["pto_isa_pin"],
            "source_lock_sha256": fingerprint(Path(__file__).with_name("model_cases") / "sources.json"),
            "platform": "a6",
            "backend": "hscb",
        }
        if any(producer.get(key) != value for key, value in expected.items()):
            raise ValueError("The model bundle differs from its current A6 preparation receipt")
    manifest = {
        "archive_sha256": fingerprint(archive),
        "runner_sha256": fingerprint(package / NATIVE_RUNNER),
        "callable_sha256": fingerprint(bundle / "callable.bin"),
        "host_arch": native_host_arch(),
        "runtime_receipt": receipt,
        "checkout_revision": revision,
        "bundle": bundle.name,
        "case": case,
        "files": files,
    }
    if producer is not None:
        manifest["case_producer"] = producer
    _write_json(package / PREPARED_MANIFEST, manifest)
    return manifest


def _verify_full_wave_bundle(bundle):
    initial, _ = initial_and_expected()
    rank = [
        "DSV41_NATIVE_V1",
        "1 0",
        str(len(initial)),
        *(f"DEVICE 7 {len(words) * words.itemsize} 1 {len(words)} RAW input{i}.bin" for i, words in enumerate(initial)),
        "0",
        "VALIDATE_ZERO 0",
    ]
    if (
        (bundle / "snapshot.txt").read_text().split() != ["analytical"]
        or (bundle / "slice.txt").read_text().split() != ["0", "5"]
        or (bundle / "rank0.txt").read_text().split() != " ".join(rank).split()
    ):
        raise ValueError("Expected the analytical full_wave_mix_chain bundle with all six output buffers")


def _verify_model_bundle(runner, bundle):
    from model_cases.prepare import EXPECTED_COUNTS, verify_reference_coverage  # noqa: PLC0415

    case = read_json(bundle / "case.json")
    marker = {"analytical": "analytical", "frozen_forward": "rank0"}.get(case["validation"]["kind"])
    if (
        case.get("case") not in EXPECTED_COUNTS
        or case.get("device_count") != 1
        or case.get("runtime") != RUNTIME
        or marker is None
        or (bundle / "snapshot.txt").read_text().split() != [marker]
        or not (bundle / "slice.txt").is_file()
    ):
        raise ValueError("Expected the checked single-device analytical or frozen-forward bundle")
    layout = json.loads(subprocess.check_output([runner, "--describe-layout", bundle / "callable.bin"]))
    if case["kernel_count"] != len(layout["kernels"]):
        raise ValueError("The registered kernel count differs from the model bundle manifest")
    tasks, executions, reference_count = EXPECTED_COUNTS[case["case"]]
    validation = case["validation"]
    expected = verify_reference_coverage(bundle, layout["signature"], reference_count)
    if sorted(expected) != sorted(validation["reference_files"]) or validation["reference_count"] != reference_count:
        raise ValueError("Reference scope does not cover every writable device tensor")
    stages = case["source"]["stages"]
    planned_ids = {k for stage in stages for k in stage["kernel_ids"] if 0 <= k < 0xFFFFFFFF}
    children = layout["kernels"]
    if (
        {child["id"] for child in children} != planned_ids
        or len(children) != len(planned_ids)
        or any(child.get("completes_on_return") is not True for child in children)
    ):
        raise ValueError("The callable must register the synchronous business kernels referenced by the replay")
    if (
        len(set(case["source"]["task_ids"])) != tasks
        or not {stage["source_task_id"] for stage in stages} <= set(case["source"]["task_ids"])
        or len({stage["source_task_id"] for stage in stages}) != len(stages)
        or not 0 < len(stages) <= tasks
        or case["source"]["tasks"] != tasks
        or any(len(stage["kernel_ids"]) != 3 or stage["block_num"] <= 0 or _lane_count(stage) == 0 for stage in stages)
        or sum(stage["block_num"] * _lane_count(stage) for stage in stages) != executions
        or case["source"]["executions"] != executions
    ):
        raise ValueError("Model case has an invalid executable task and member manifest")
    return case


def _lane_count(stage):
    return sum(0 <= kernel < 0xFFFFFFFF for kernel in stage["kernel_ids"])


def _member_timings(raw):
    """Join the kernel events to the independently validated worker/block layout."""
    members = {
        (task, worker, block, count): (start, end)
        for worker, task, _, start, end, _, block, count in raw["aicore_tasks"]
    }
    stages = defaultdict(list)
    for row in raw["calendar_task_events"]["records"]:
        if row["kind"] != "kernel_end":
            continue
        task, worker, block, count = (row[name] for name in ("task_id", "worker_id", "block_index", "block_count"))
        start, end, finish = (row[name] for name in ("kernel_start_cycles", "cycles", "finish_cycles"))
        if not all(type(value) is int for value in (task, worker, block, count, start, end, finish)):
            raise ValueError("Expected integer kernel events and member IDs")
        key = (task, worker, block, count)
        if members.pop(key, None) != (start, end) or not 0 < start < end <= finish:
            raise ValueError(f"Missing, duplicate or inconsistent kernel timing for member {key}")
        stages[task].append((start, end, finish))
    if members:
        raise ValueError("Missing kernel timings for AICore members")
    return stages


def _stats(values):
    values = list(values)
    return {"mean": mean(values), "median": median(values)}


def _comparison(actual, model):
    delta = actual - model
    return {"actual_minus_model_us": delta, "signed_percent_of_model": 100 * delta / model if model else None}


def _compare_summaries(actual, models):
    return {
        stat: {name: _comparison(actual[stat], models[name][stat]) for name in ("model_0us", "model_1us")}
        for stat in ("mean", "median")
    }


def analyze_trace(path):
    proof = verify_round(path)
    deps = read_json(path.parents[2] / "deps.json")
    if {(edge["pred"], edge["succ"]) for edge in deps["edges"]} != {(str(pred), str(succ)) for pred, succ in EDGES}:
        raise ValueError(f"{path.parent}: expected exactly the six-stage chain dependencies")
    raw = read_json(path)
    hz = raw["metadata"]["clock_freq_hz"]
    if type(hz) is not int or hz <= 0:
        raise ValueError(f"{path}: clock_freq_hz must be a positive integer")
    us_per_tick = 1_000_000 / hz
    by_task = _member_timings(raw)
    timings = [by_task[task] for task in range(len(STAGES))]
    stages = []
    bound_tenths = 0
    for task, rows in enumerate(timings):
        start = min(row[0] for row in rows)
        end = max(row[1] for row in rows)
        finish = max(row[2] for row in rows)
        longest = max(member_end - member_start for member_start, member_end, _ in rows)
        span = end - start
        # A5 011 truncates each stage's longest member to 0.1 us before summing.
        duration_tenths = longest * 10_000_000 // hz
        stages.append(
            {
                "task_id": task,
                "members": len(rows),
                "first_kernel_start_cycles": start,
                "last_kernel_end_cycles": end,
                "last_finish_cycles": finish,
                "max_member_duration_cycles": longest,
                "stage_span_cycles": span,
                "within_stage_skew_cycles": span - longest,
                "quantization_remainder_us": longest * us_per_tick - duration_tenths / 10,
                "model_0us_start_us": bound_tenths / 10,
                "model_0us_end_us": (bound_tenths + duration_tenths) / 10,
                "model_1us_start_us": (bound_tenths + 10 * task) / 10,
                "model_1us_end_us": (bound_tenths + duration_tenths + 10 * task) / 10,
            }
        )
        bound_tenths += duration_tenths

    handoffs = {}
    gap_cycles = []
    for pred, succ in EDGES:
        before, after = stages[pred], stages[succ]
        gap = after["first_kernel_start_cycles"] - before["last_kernel_end_cycles"]
        if gap < 0:
            raise ValueError(f"{path}: t{succ} starts before t{pred} ends")
        gap_cycles.append(gap)
        delays = [(start - before["last_finish_cycles"]) * us_per_tick for start, _, _ in timings[succ]]
        handoffs[f"t{pred}->t{succ}"] = {
            "gap_cycles": gap,
            "gap_us": gap * us_per_tick,
            "finish_to_start_first_us": min(delays),
            "finish_to_start_p50_us": median(delays),
            "finish_to_start_p95_us": quantiles(delays, n=20, method="inclusive")[18],
        }

    window = stages[-1]["last_kernel_end_cycles"] - stages[0]["first_kernel_start_cycles"]
    span = sum(stage["stage_span_cycles"] for stage in stages)
    gaps = sum(gap_cycles)
    if window != span + gaps:
        raise ValueError(f"{path}: inconsistent six-stage kernel window")
    bound = bound_tenths / 10
    model = (bound_tenths + 10 * len(EDGES)) / 10
    actual = window * us_per_tick
    return {
        "proof": proof,
        "clock_freq_hz": hz,
        "kernel_window_cycles": window,
        "stages": stages,
        "handoffs": handoffs,
        "timing_us": {
            "kernel_window": actual,
            "model_0us": bound,
            "model_1us": model,
            "quantization_remainder": sum(stage["quantization_remainder_us"] for stage in stages),
            "within_stage_skew": sum(stage["within_stage_skew_cycles"] for stage in stages) * us_per_tick,
            "sum_stage_spans": span * us_per_tick,
            "sum_gaps": gaps * us_per_tick,
        },
        "l2_actual_vs_model": {"model_0us": _comparison(actual, bound), "model_1us": _comparison(actual, model)},
    }


def _check_board(board):
    if (
        board.get("passed") is not True
        or not str(board.get("soc")).startswith("Ascend960")
        or type(board.get("device")) is not int
        or board["device"] < 0
        or (board.get("aic"), board.get("aiv")) != (CLUSTERS, CLUSTERS)
    ):
        raise ValueError("A6 HSCB collection requires an allocated 54C+54V Ascend960")


def _verify_numeric(folder, device, level, warmup, rounds, case, *, pgo_enabled=True):
    """Recover the native runner's per-round validation evidence from the saved files."""
    result = read_json(folder / "rank0/result.json")
    analytical = case["validation"]["kind"] == "analytical"
    required = {
        "passed": True,
        "numerical_validation": True,
        "pgo_enabled": pgo_enabled,
        "snapshot_inputs": True,
        "isolated_case": True,
        "original_kernels": case["kernel_count"],
        "rank": 0,
        "ranks": 1,
        "device": device,
        "runtime": RUNTIME,
        "warmup": warmup,
        "rounds": rounds,
        "execution": "analytical_snapshot" if analytical else "replay",
        "validated_against_fused_prefix": not analytical,
    }
    if any(type(result.get(key)) is not type(value) or result[key] != value for key, value in required.items()):
        raise ValueError(
            f"{folder}: missing validated native runner result for the {case['validation']['kind']} snapshot"
        )
    console = (folder / "console.log").read_text(errors="replace").splitlines()
    expected = [f"run={i} scheduler_mode=5 profiling={level} warmup={int(i < warmup)}" for i in range(warmup + rounds)]
    if [line.strip() for line in console if line.strip().startswith("run=")] != expected:
        raise ValueError(f"{folder}: incomplete per-round numeric validation or calendar mode evidence")
    return result


def _round_trace(rank, run):
    return _capture_file(rank / f"run{run}")


def _clock(raw):
    hz = raw["metadata"]["clock_freq_hz"]
    if type(hz) is not int or hz <= 0:
        raise ValueError("clock_freq_hz must be a positive integer")
    return hz


def read_replay_task_map(path, source):
    # The native replay also writes ALLOCATE IDs into this file. Only the
    # original SUBMIT and DUMMY records are nodes of the scheduling model.
    expected = set(source["task_ids"])
    task_map = {}
    for line in (path.parents[2] / "source-task-map.txt").read_text().splitlines():
        original, task = map(int, line.split())
        if original not in expected:
            continue
        if original in task_map:
            raise ValueError(f"{path}: duplicate source task mapping")
        task_map[original] = task
    if set(task_map) != expected or len(expected) != source["tasks"] or len(set(task_map.values())) != len(task_map):
        raise ValueError(f"{path}: incomplete or ambiguous source task mapping")
    return task_map


def _validate_model_members(path, raw, case):
    task_map = read_replay_task_map(path, case["source"])
    core_types = raw["metadata"]["core_types"]
    tasks = defaultdict(Counter)
    seen = set()
    for worker, task, _, start, end, _, block, blocks in raw["aicore_tasks"]:
        if not 0 <= worker < len(core_types) or not 0 <= block < blocks or not 0 < start < end:
            raise ValueError(f"{path}: invalid AICore worker timing")
        if (task, worker, block) in seen:
            raise ValueError(f"{path}: duplicate AICore member")
        seen.add((task, worker, block))
        tasks[task][block, core_types[worker], blocks] += 1
    expected = {}
    for stage in case["source"]["stages"]:
        blocks = stage["block_num"]
        roles = [role for role, kernel in zip(("aic", "aiv", "aiv"), stage["kernel_ids"]) if 0 <= kernel < 0xFFFFFFFF]
        expected[task_map[stage["source_task_id"]]] = Counter(
            (block, role, blocks) for block in range(blocks) for role in roles
        )
    if len(seen) != case["source"]["executions"] or tasks != expected:
        raise ValueError(f"{path}: physical members differ from the prepared replay plan")


def analyze_model_trace(path, case, *, allow_no_hscb=False):
    raw = read_json(path)
    meta = raw["metadata"]
    if (
        raw.get("chip_swimlane_level") != 2
        or meta.get("platform") != "a6"
        or meta.get("runtime") != RUNTIME
        or meta.get("scheduler_model") != "calendar"
        or Counter(meta["core_types"]) != {"aic": CLUSTERS, "aiv": CLUSTERS}
    ):
        raise ValueError(f"{path}: expected a full A6 L2 HBG calendar trace")
    hz = _clock(raw)
    _validate_model_members(path, raw, case)
    events = raw["calendar_task_events"]
    rows = events["records"]
    if events["dropped"] != 0 or events.get("unmatched_deferred_updates") != 0:
        raise ValueError(f"{path}: truncated or inconsistent calendar events")
    timings = _member_timings(raw)
    groups = events.get("hscb_group_count", 0)
    waits = {(row["task_id"], row["group"], row["threshold"]) for row in rows if row["kind"] == "hscb_wait_satisfied"}
    if (
        not 0 <= groups <= 8
        or (not allow_no_hscb and not waits)
        or any(task not in timings or not 0 <= group < groups or threshold <= 0 for task, group, threshold in waits)
    ):
        raise ValueError(f"{path}: no corroborated HSCB wait route")
    terminal = events.get("hscb_terminal", [])
    if any(not 0 <= row["group"] < groups or not 0 < row["target"] <= row["observed"] for row in terminal):
        raise ValueError(f"{path}: an exported HSCB sink watermark is below its target")
    if not any(row.get("sinks_observed_cycles", 0) > 0 for row in raw["aicpu_lifecycle_records"]):
        raise ValueError(f"{path}: AICPU sink observation is missing")
    start = min(row[0] for members in timings.values() for row in members)
    end = max(row[1] for members in timings.values() for row in members)
    return {
        "clock_freq_hz": hz,
        "kernel_window_cycles": end - start,
        "timing_us": {"kernel_window": (end - start) * 1_000_000 / hz},
        "proof": {
            "members": sum(map(len, timings.values())),
            "hscb_group_count": groups,
            "hscb_waits": sorted(waits),
            "hscb_terminal": terminal,
            "aicpu_observed_sink": True,
            "route": "HSCB waits observed. The runtime can also use GM fallback slots."
            if waits
            else "No observed HSCB waits.",
            "sink_proof": "hscb_watermark" if terminal else "aicpu_sink_observation",
        },
    }


def _level_samples(folder, output, pass_name, info):
    level, case = LEVELS[pass_name], info["build"]["case"]
    warmup, rounds = info["warmup"], info["rounds"]
    rank = folder / "rank0"
    result = _verify_numeric(folder, info["board"]["device"], level, warmup, rounds, case)
    samples = l0_samples(rank, warmup=warmup, rounds=rounds)
    for run, sample in enumerate(samples, warmup):
        sample["run"] = run
        if level == 2:
            path = _round_trace(rank, run)
            proof = analyze_trace(path) if case["case"] == FULL_WAVE else analyze_model_trace(path, case)
            sample.update(trace=path.relative_to(output).as_posix(), **proof)
    return {"native_result": result, "samples": samples}


def _attach_host_model(analysis, model):
    if model.get("status") != "verified" or model.get("clock_freq_hz") != analysis["L2_profiled"]["clock_freq_hz"]:
        raise ValueError("Host ideal replay lacks verification with the formal L2 clock")
    analysis["host_ideal"] = model
    if "zero_us" in model and "one_us" in model:
        actual = analysis["L0_actual"]["host_timing_us"]["aicore_us"]["mean"]
        analysis["L0_mean_actual_vs_host_ideal"] = {
            "zero_gap": _comparison(actual, model["zero_us"]),
            "one_us_gap": _comparison(actual, model["one_us"]),
        }


def _write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _completed_passes(output):
    completed = {}
    for name in PASSES:
        for record in sorted((output / name).glob("attempt-*/feedback.json")):
            info = read_json(record)
            if info.get("status") == "completed":
                if info["pass"] != name:
                    raise ValueError(f"{record}: invalid pass identifier")
                _check_board(info["board"])
                completed[name] = (record.parent / "native", info)
    _check_cohort(info for _, info in completed.values())
    return completed


def _check_cohort(records):
    cohort = None
    for info in records:
        current = (info["host"], info["board"], info["build"])
        if cohort is not None and current != cohort:
            raise ValueError("Passes must use the same prepared package, business callable, host and allocated device")
        cohort = current


def analyze(output, *, require_l0=True):
    completed = _completed_passes(output)
    if "l2" not in completed:
        raise ValueError("A completed l2 pass is required")
    if require_l0 and "l0" not in completed:
        raise ValueError("Both a completed l0 pass and a completed l2 pass are required")
    batches = {
        name: _level_samples(completed[name][0], output, name, completed[name][1])
        for name in LEVELS
        if name in completed
    }
    for batch in batches.values():
        batch["host_timing_us"] = {
            name: _stats(row[name] for row in batch["samples"]) for name in ("aicore_us", "device_us")
        }
    l2 = batches["l2"]
    rows = l2["samples"]
    clocks = {row["clock_freq_hz"] for row in rows}
    if len(clocks) != 1:
        raise ValueError("Formal L2 traces disagree on clock_freq_hz")
    clock_hz = clocks.pop()
    l2["clock_freq_hz"] = clock_hz
    l2_timing = {name: _stats(row["timing_us"][name] for row in rows) for name in rows[0]["timing_us"]}
    l2["kernel_timing_us"] = l2_timing
    provenance = completed["l2"][1]
    analysis = {
        "case": provenance["build"]["case"],
        "board": provenance["board"],
        "host": provenance["host"],
        "build": provenance["build"],
        "passes": {name: path.parent.relative_to(output).as_posix() for name, (path, _) in completed.items()},
        "L2_profiled": l2,
        "host_ideal": {"status": "missing"},
        "comparison_definition": "signed percent = 100 * (actual - model) / model. Null when the model is zero.",
    }
    if l0 := batches.get("l0"):
        analysis["L0_actual"] = l0
    if provenance["build"]["case"]["case"] == FULL_WAVE:
        l2["handoff_timing_us"] = {
            edge: {name: _stats(row["handoffs"][edge][name] for row in rows) for name in ref if name.endswith("_us")}
            for edge, ref in rows[0]["handoffs"].items()
        }
        if l0 is not None:
            analysis["L0_actual_vs_011_L2_models"] = _compare_summaries(l0["host_timing_us"]["aicore_us"], l2_timing)
        analysis["L2_profiled_vs_011_L2_models"] = _compare_summaries(l2_timing["kernel_window"], l2_timing)
    if "ideal" in completed and l0 is not None:
        from host_ideal import analyze_host_model  # noqa: PLC0415

        ideal_folder, ideal_info = completed["ideal"]
        if ideal_info["clock_freq_hz"] != clock_hz:
            raise ValueError("The cold Host model and the formal L2 captures disagree on clock_freq_hz")
        _attach_host_model(analysis, analyze_host_model(ideal_folder, clock_hz=clock_hz))
    return analysis


def grid(output, seconds):
    from grid_bounds import summarize  # noqa: PLC0415

    completed = _completed_passes(output)
    if "l2" not in completed:
        raise ValueError("A completed l2 pass is required for the offline grid models")
    folder, info = completed["l2"]
    case, warmup, rounds = info["build"]["case"], info["warmup"], info["rounds"]
    _verify_numeric(folder, info["board"]["device"], 2, warmup, rounds, case)
    samples = []
    for run in range(warmup, warmup + rounds):
        path = _round_trace(folder / "rank0", run)
        if case["case"] == FULL_WAVE:
            verify_round(path)
            _member_timings(read_json(path))
        else:
            analyze_model_trace(path, case)
        samples.append({"run": run, "trace": path.relative_to(output).as_posix()})
    measured = {
        "case": case,
        "L2_profiled": {"samples": samples},
        "passes": {"l2": folder.parent.relative_to(output).as_posix()},
    }
    if "l0" in completed:
        folder, info = completed["l0"]
        measured["passes"]["l0"] = folder.parent.relative_to(output).as_posix()
        l0 = _level_samples(folder, output, "l0", info)
        measured["L0_mean_actual_aicore_us"] = mean(row["aicore_us"] for row in l0["samples"])
    return summarize(output, measured, seconds)


def _read_prepared(package, *, backend="hscb"):
    build = read_json(package / PREPARED_MANIFEST)
    bundle = build["bundle"]
    if bundle not in ("bundle", "case-bundle") or build["host_arch"] != native_host_arch():
        raise ValueError("Prepared bundle or native host architecture mismatch")
    files = _artifact_hashes(package)
    receipt = build["runtime_receipt"]
    if (
        files != build["files"]
        or files.get(NATIVE_RUNNER) != build["runner_sha256"]
        or files.get(f"{bundle}/callable.bin") != build["callable_sha256"]
        or receipt["backend"] != backend
        or len(receipt["runtime_sha256"]) != 4
        or any(files.get(f"lib/{name}") != digest for name, digest in receipt["runtime_sha256"].items())
    ):
        raise ValueError("The prepared runtime, runner, callable or case files changed")
    return build


def _collect_pass(package, folder, record, completed):
    name, build = record["pass"], record["build"]
    runner, bundle, libraries = package / NATIVE_RUNNER, package / build["bundle"], package / "lib/a6/onboard"
    device = record["board"]["device"]
    if name == "ideal":
        from host_ideal import collect_host_model  # noqa: PLC0415

        if "l2" not in completed:
            raise ValueError("A completed l2 pass is required before the cold Host model pass")
        l2_folder, l2_info = completed["l2"]
        clock_hz = l2_info["clock_freq_hz"]
        record["clock_freq_hz"] = clock_hz
        record["clock_source"] = l2_folder.parent.name
        model = collect_host_model(runner, bundle, libraries, device, folder, clock_hz=clock_hz)
        if model.get("status") != "verified" or model.get("clock_freq_hz") != clock_hz:
            raise ValueError("The native runner did not verify a cold Host ideal model")
        return
    warmup, rounds = record["warmup"], record["rounds"]
    level = LEVELS[name]
    run_native(
        runner,
        bundle,
        libraries,
        RUNTIME,
        device,
        folder,
        level=level,
        warmup=warmup,
        rounds=rounds,
        pgo="online" if record["pgo_enabled"] else "disabled",
    )
    _verify_numeric(folder, device, level, warmup, rounds, build["case"], pgo_enabled=record["pgo_enabled"])
    if name == "l2":
        record["clock_freq_hz"] = _clock(read_json(_round_trace(folder / "rank0", warmup)))


def run_pass(package, output, name, warmup=WARMUP, rounds=ROUNDS, *, backend="hscb", pgo_enabled=True):
    if name not in PASSES:
        raise ValueError(f"Unknown pass: {name}")
    if warmup < 0 or rounds <= 0:
        raise ValueError("Warmup must be nonnegative and formal rounds must be positive")
    if name == "ideal":
        if not pgo_enabled:
            raise ValueError("Use measured L2 traces for the static calendar")
        warmup, rounds = 0, 2
    if output.is_relative_to(package):
        raise ValueError("Capture output must be outside the prepared native inputs")
    phase = output / name
    phase.mkdir(parents=True, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix=f"attempt-{time.time_ns()}-", dir=phase))
    feedback = attempt / "feedback.json"
    report = {
        "status": "checking",
        "pgo_enabled": pgo_enabled,
        "pass": name,
        "warmup": warmup,
        "rounds": rounds,
        "log_environment": {
            key: os.environ.get(key)
            for key in ("ASCEND_GLOBAL_LOG_LEVEL", "ASCEND_MODULE_LOG_LEVEL", "ASCEND_SLOG_PRINT_TO_STDOUT")
        },
    }
    _write_json(feedback, report)
    try:
        report["build"] = _read_prepared(package, backend=backend)
        report["host"] = platform.node()
        with device_lock():
            completed = _completed_passes(output)
            if name == "ideal" and "l2" not in completed:
                raise ValueError("A completed l2 pass is required before the cold Host model pass")
            board = identify_board(package / "bin/cntnotify_probe")
            _check_board(board)
            report["board"] = board
            _check_cohort([report, *(info for _, info in completed.values())])
            report["status"] = "running"
            _write_json(feedback, report)
            _collect_pass(package, attempt / "native", report, completed)
            report["status"] = "completed"
            _write_json(feedback, report)
    except Exception as exc:
        report.update(status="failed", error=str(exc), log_lines=failure_log_lines(attempt))
        raise
    except KeyboardInterrupt:
        report["status"] = "interrupted"
        raise
    finally:
        _write_json(feedback, report)
        print(f"{report['status']}: {feedback}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    check = commands.add_parser("prepare", help="validate an HSCB package against the current checkout on CPU")
    check.add_argument("archive", type=Path)
    check.add_argument("prepared", type=Path, help="new persistent directory for verified native files")
    check.add_argument("--bundle", type=Path, help="optional prepared analytical model case")
    run = commands.add_parser("run", help="run one case and one pass on a single allocated A6 device")
    run.add_argument("prepared", type=Path, help="directory created by prepare")
    run.add_argument("output", type=Path, help="shared directory for the separately collected passes")
    run.add_argument("--pass", choices=PASSES, required=True, dest="pass_name")
    run.add_argument("--warmup", type=int, default=WARMUP, help="per-level warmup rounds (A5 011 default: %(default)s)")
    run.add_argument("--rounds", type=int, default=ROUNDS, help="per-level formal rounds (A5 011 default: %(default)s)")
    replay = commands.add_parser("analyze", help="recompute from saved run evidence without acquiring a device")
    replay.add_argument("output", type=Path)
    grid_cmd = commands.add_parser("grid", help="replay optional fixed-worker and typed-capacity models from L2")
    grid_cmd.add_argument("output", type=Path)
    grid_cmd.add_argument("--solver-seconds", type=float, default=3, help="maximum seconds per L2 round")
    single = commands.add_parser("trace", help="analyze a raw L2 JSON and the run’s deps.json on CPU")
    single.add_argument("capture", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            args.prepared.mkdir(parents=True, exist_ok=False)
            bundle = args.bundle.resolve(strict=True) if args.bundle else None
            data = prepare(args.archive.resolve(strict=True), args.prepared.resolve(), bundle)
        elif args.action == "run":
            if args.warmup < 0 or args.rounds <= 0:
                parser.error("warmup must be nonnegative and formal rounds must be positive")
            run_pass(
                args.prepared.resolve(strict=True), args.output.resolve(), args.pass_name, args.warmup, args.rounds
            )
            return 0
        elif args.action == "analyze":
            data = analyze(args.output.resolve())
        elif args.action == "grid":
            data = grid(args.output.resolve(), args.solver_seconds)
        else:
            data = analyze_trace(args.capture)
        print(json.dumps(data, indent=2))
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
        print(f"Failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
