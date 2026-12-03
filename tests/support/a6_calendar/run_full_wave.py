#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run and validate the A6 six-stage MIX chain on the HBG calendar."""

import argparse
import hashlib
import json
import logging
import re
import shutil
import subprocess
from array import array
from collections import Counter
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BACKENDS = ("cntnotify", "gm-lddev", "gm-atomic")
PLATFORM = "a6"
RUNTIME = "host_build_graph"
SCHEDULER_MODE_CALENDAR = 5
CLUSTERS = 54
WORDS_PER_MEMBER = 16
PHASE = 2
PAD = -1
STAGES = (
    (CLUSTERS, ("aic",)),
    (CLUSTERS, ("aic", "aiv")),
    (CLUSTERS, ("aiv",)),
    (CLUSTERS, ("aic", "aiv")),
    (1, ("aic", "aiv")),
    (CLUSTERS, ("aic", "aiv")),
)
EXECUTIONS = sum(blocks * len(roles) for blocks, roles in STAGES)
CNTNOTIFY_BIND = re.compile(r"A6 calendar: CntNotify bind add_offset=0x20 slots=(\d+) expected=(\d+)\b")
GM_BIND = re.compile(r"A6 calendar: GM completion bind mode=(gm-lddev|gm-atomic) slots=(\d+) expected=(\d+)\b")
AICORE_WALL = "chip.run.runner_run.aicore_wall"
DEVICE_WALL = "chip.run.runner_run.device_wall"


def initial_and_expected():
    """Return L2-compatible host buffers and an independent value for every word."""
    initial = [array("q", range(11, 11 + CLUSTERS * WORDS_PER_MEMBER))]
    previous = initial[0][::WORDS_PER_MEMBER]
    expected = []
    for stage, (blocks, roles) in enumerate(STAGES, start=1):
        members = blocks * len(roles)
        initial.append(array("q", [PAD]) * (members * WORDS_PER_MEMBER))
        words = initial[-1][:]
        previous = array("q", (previous[i % len(previous)] + stage * PHASE + i for i in range(members)))
        words[::WORDS_PER_MEMBER] = previous
        expected.append(words)
    return initial, expected


def _focused_handoff(raw, source, epoch, stages, us_per_tick):
    events = raw.get("calendar_task_events")
    if not isinstance(events, dict) or events.get("dropped") != 0:
        raise ValueError(f"{source} lacks a complete calendar event stream for t3->t4")

    issued = []
    inputs_ready = []
    for row in events["records"]:
        if row["run_epoch"] != epoch:
            raise ValueError(f"{source} contains a calendar event from another epoch")
        if row["task_id"] == 3 and row["kind"] == "completion_issue" and row["contribution"] == 1:
            issued.append(int(row["cycles"]))
        if row["task_id"] == 4 and row["kind"] == "inputs_ready" and row["cluster_lane"] == 0:
            inputs_ready.append(int(row["cycles"]))
    if not issued or len(inputs_ready) != 1:
        raise ValueError(f"{source} lacks t3 completion issues or exactly one t4 cube input-ready event")

    last_return = stages[3]["last_tick"]
    last_issue = max(issued)
    first_ready = inputs_ready[0]
    first_start = stages[4]["first_tick"]
    # Independent cores sample the issue and observation points. Report signed deltas.
    return {
        "completion_issues": len(issued),
        "last_return_to_last_issue_us": (last_issue - last_return) * us_per_tick,
        "last_issue_to_cube_inputs_ready_us": (first_ready - last_issue) * us_per_tick,
        "cube_inputs_ready_to_first_start_us": (first_start - first_ready) * us_per_tick,
    }


def measure_swimlane(source, *, runtime=RUNTIME, require_completion_events=True):
    """Check per-stage block and role coverage, and derive the five inter-stage gaps."""
    raw = json.loads(source.read_text())
    metadata = raw["metadata"]
    field_calendar = runtime in ("percounter", "percounter_hscb") and "percounter_task_events" in raw
    if (
        raw.get("chip_swimlane_level") != 2
        or metadata.get("runtime") != runtime
        or metadata.get("scheduler_model", "calendar" if field_calendar else None) != "calendar"
    ):
        raise ValueError(f"{source} must be a level-2 {runtime} calendar capture")
    frequency = int(metadata["clock_freq_hz"])
    core_types = metadata["core_types"]
    if frequency <= 0 or Counter(core_types) != Counter({"aic": CLUSTERS, "aiv": CLUSTERS}):
        raise ValueError(f"{source} must report a positive clock and a 54C+54V worker topology")
    records = raw["aicore_tasks"]
    if len(records) != EXECUTIONS:
        raise ValueError(f"{source} expected {EXECUTIONS} AICore records, got {len(records)}")

    by_stage = [[] for _ in STAGES]
    epochs = set()
    for row in records:
        if len(row) != 9:
            raise ValueError(f"{source} has an invalid calendar row width {len(row)}")
        core, stage, _, begin, end, _, epoch, block, block_num = map(int, row)
        if not (0 <= core < len(core_types) and 0 <= stage < len(STAGES) and 0 < begin <= end):
            raise ValueError(f"{source} has an invalid worker span {row}")
        if block_num != STAGES[stage][0] or not 0 <= block < block_num:
            raise ValueError(f"{source} has an invalid block index or count {row}")
        epochs.add(epoch)
        by_stage[stage].append((block, core, begin, end))
    if len(epochs) != 1:
        raise ValueError(f"{source} combines multiple run epochs")

    stages = []
    for stage, ((blocks, roles), rows) in enumerate(zip(STAGES, by_stage)):
        expected = Counter((block, role) for block in range(blocks) for role in roles)
        actual = Counter((block, core_types[core]) for block, core, _, _ in rows)
        if actual != expected or len({core for _, core, _, _ in rows}) != len(rows):
            raise ValueError(f"{source} t{stage} has missing, duplicate or misplaced workers")
        stages.append(
            {
                "task": stage,
                "members": len(rows),
                "first_tick": min(begin for _, _, begin, _ in rows),
                "last_tick": max(end for _, _, _, end in rows),
            }
        )
    worker_order = [[] for _ in core_types]
    for stage, rows in enumerate(by_stage):
        for block, core, begin, _ in rows:
            worker_order[core].append((begin, stage, block))
    layout = [
        (kind, [(stage, block) for _, stage, block in sorted(rows)])
        for kind, rows in zip(core_types, worker_order)
    ]
    placement = hashlib.sha256(json.dumps(layout, separators=(",", ":")).encode()).hexdigest()
    us_per_tick = 1_000_000 / frequency
    gaps = [
        (after["first_tick"] - before["last_tick"]) * us_per_tick
        for before, after in zip(stages, stages[1:])
    ]
    if min(gaps) < 0:
        raise ValueError(f"{source} starts a successor before the previous stage ends: {gaps}")
    return {
        "capture": str(source),
        "clock_freq_hz": frequency,
        "executions": EXECUTIONS,
        "placement_sha256": placement,
        "stages": stages,
        "worker_wall_us": (stages[-1]["last_tick"] - stages[0]["first_tick"]) * us_per_tick,
        "handoff_us": {f"t{i}->t{i + 1}": value for i, value in enumerate(gaps)},
        "t3_to_t4": _focused_handoff(raw, source, next(iter(epochs)), stages, us_per_tick)
        if require_completion_events else None,
    }


def _build_callable():
    from simpler.task_interface import ArgDirection  # noqa: PLC0415
    from simpler_setup.scene_test import compile_chip_callable_spec  # noqa: PLC0415

    signature = [ArgDirection.IN, ArgDirection.INOUT, *([ArgDirection.IN] * 3)]
    spec = {
        "orchestration": {
            "source": str(HERE / "full_wave_mix_chain.cpp"),
            "function_name": "aicpu_orchestration_entry",
            "config_name": "aicpu_orchestration_config",
            "signature": [ArgDirection.IN, *([ArgDirection.INOUT] * len(STAGES)), ArgDirection.IN],
        },
        "incores": [
            {
                "func_id": i,
                "source": str(HERE / "full_wave_mix_member.cpp"),
                "core_type": core,
                "signature": signature,
            }
            for i, core in enumerate(("aic", "aiv"))
        ],
    }
    return compile_chip_callable_spec(spec, PLATFORM, RUNTIME, (__file__, PLATFORM))


def _runtime_identity(backend):
    from simpler_setup.runtime_builder import _runtime_source_stamp, a6_completion_build_root  # noqa: PLC0415

    libraries = a6_completion_build_root(backend) / "lib"
    paths = (
        "a6/onboard/host_build_graph/libhost_runtime.so",
        "a6/onboard/host_build_graph/libaicpu_kernel.so",
        "a6/onboard/host_build_graph/aicore_kernel.o",
        "a6/dispatcher/libsimpler_aicpu_dispatcher.so",
    )
    hashes = {}
    for relative in paths:
        path = libraries / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"missing or nonlocal A6 runtime artifact: {path}")
        hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "backend": backend,
        "revision": subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip(),
        "pto_isa_pin": (REPO / "pto_isa.pin").read_text().strip(),
        "runtime_source_sha256": _runtime_source_stamp(REPO),
        "runtime_sha256": hashes,
    }


def _prepared_path(backend):
    from simpler_setup.runtime_builder import a6_completion_build_root  # noqa: PLC0415

    return a6_completion_build_root(backend) / "a6-runtime.json"


def _seal_runtime(backend):
    path = _prepared_path(backend)
    manifest = _runtime_identity(backend)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    temporary.replace(path)


def prepare_comparison(backend):
    from simpler_setup.runtime_builder import RuntimeBuilder, a6_completion_build_root  # noqa: PLC0415

    root = a6_completion_build_root(backend)
    builder = RuntimeBuilder(PLATFORM)
    builder._LIB_DIR = root / "lib"
    builder._CACHE_DIR = root / "cache"
    builder.get_binaries(
        RUNTIME, build=True, profiling_config={"SIMPLER_DFX": "1"}, a6_completion_counters=backend
    )
    _build_callable()
    _seal_runtime(backend)


def _select_runtime(backend):
    from simpler_setup.runtime_builder import RuntimeBuilder, a6_completion_build_root  # noqa: PLC0415

    path = _prepared_path(backend)
    if not path.is_file():
        raise ValueError(f"prepare the {backend} runtime from this checkout before collecting")
    provenance = _runtime_identity(backend)
    if json.loads(path.read_text()) != provenance:
        raise ValueError(f"the {backend} runtime differs from its current-checkout build manifest: {path}")
    RuntimeBuilder._LIB_DIR = a6_completion_build_root(backend) / "lib"
    return provenance


def _capture_file(directory):
    paths = sorted(directory.glob("chip_swimlane_records*.json"))
    if len(paths) != 1:
        raise ValueError(f"{directory} should have exactly one raw chip swimlane, found {paths}")
    return paths[0]


def run_level(options):
    from simpler.task_interface import (  # noqa: PLC0415
        CallConfig,
        DataType,
        TaskArgs,
        TensorArgType,
        _bind_host_log_session_directory,
        _flush_host_log,
    )
    from simpler.worker import Worker  # noqa: PLC0415

    logging.getLogger("simpler").setLevel(logging.INFO)
    directory = options.output.resolve()
    native_log_directory = Path(_bind_host_log_session_directory())
    initial, expected = initial_and_expected()
    provenance = _select_runtime(options.backend)
    worker = Worker(level=2, platform=PLATFORM, runtime=RUNTIME, device_id=options.device)
    try:
        handle = worker.register(_build_callable())
        worker.init()
        buffers = [worker.malloc(len(values) * values.itemsize) for values in initial]
        args = TaskArgs()
        for i, (buffer, values) in enumerate(zip(buffers, initial)):
            access = TensorArgType.INPUT if i == 0 else TensorArgType.INOUT
            args.add_tensor(buffer.tensor((len(values),), DataType.INT64), access)
        args.add_scalar(PHASE)

        for i in range(options.warmup + options.rounds):
            for buffer, values in zip(buffers, initial):
                worker.copy_to(buffer, values)
            config = CallConfig()
            capture_dir = directory / f"run-{i - options.warmup + 1:03d}"
            if options.level == 2 and i >= options.warmup:
                capture_dir.mkdir()
                config.enable_chip_swimlane = 2
                config.output_prefix = str(capture_dir)
            worker.run(handle, args, config)
            if worker.scheduler_runtime_mode != SCHEDULER_MODE_CALENDAR:
                raise RuntimeError(f"expected HBG calendar mode, got {worker.scheduler_runtime_mode}")
            for stage, (buffer, reference) in enumerate(zip(buffers[1:], expected)):
                actual = array("q", [PAD]) * len(reference)
                worker.copy_from(actual, buffer)
                if actual != reference:
                    word = next(j for j, values in enumerate(zip(actual, reference)) if values[0] != values[1])
                    raise ValueError(
                        f"run {i + 1}, t{stage}, word {word}: got {actual[word]}, expected {reference[word]}"
                    )
            if options.level == 2 and i >= options.warmup:
                measure_swimlane(_capture_file(capture_dir))
            print(f"run {i + 1}: six outputs and padding verified", flush=True)
    finally:
        worker.close()
        if not _flush_host_log():
            raise RuntimeError("could not flush native log")
        shutil.copytree(native_log_directory, directory / "host-logs")

    return {
        "level": options.level,
        "warmup": options.warmup,
        "rounds": options.rounds,
        "verified_outputs": len(STAGES) * options.rounds,
        "device": options.device,
        "provenance": provenance,
        "callable_sha256": handle.digest.hex(),
    }


def _host_lines(directory):
    paths = sorted(directory.rglob("*.log"))
    paths = [path for path in paths if path.is_file() and path.parent.name != "ascend"]
    if not paths:
        raise ValueError(f"{directory} has no host logs")
    return [line for path in paths for line in path.read_text(errors="replace").splitlines()]


def _verify_counter_bind(lines, backend):
    text = "\n".join(lines)
    notify = CNTNOTIFY_BIND.findall(text)
    gm = GM_BIND.findall(text)
    if backend == "cntnotify":
        selected = notify if not gm else []
    else:
        selected = [(mapped, expected) for mode, mapped, expected in gm if mode == backend]
        if notify or len(selected) != len(gm):
            selected = []
    slots = [tuple(map(int, pair)) for pair in selected]
    if not slots or any(mapped == 0 or mapped != expected for mapped, expected in slots):
        raise ValueError(f"missing complete {backend} counter binding evidence")
    return sorted({mapped for mapped, _ in slots})


def _analyze_level(directory, backend):
    from simpler_setup.tools.strace_timing import group_invocations, parse_spans  # noqa: PLC0415

    result = json.loads((directory / "validation.json").read_text())
    if result["provenance"]["backend"] != backend:
        raise ValueError(f"{directory} was captured with different completion counters")
    lines = _host_lines(directory / "host-logs")
    result["counter_bind_slots"] = _verify_counter_bind(lines, backend)
    if backend == "cntnotify":
        result["cntnotify_bind_slots"] = result["counter_bind_slots"]

    if result["level"] == 2:
        result["captures"] = [
            measure_swimlane(_capture_file(directory / f"run-{i:03d}"))
            for i in range(1, result["rounds"] + 1)
        ]
    elif result["level"] == 0:
        sample_count = result["warmup"] + result["rounds"]
        run_samples = []
        for invocation in group_invocations(parse_spans(lines)):
            spans = invocation.by_name()
            if AICORE_WALL in spans or DEVICE_WALL in spans:
                if AICORE_WALL not in spans or DEVICE_WALL not in spans:
                    raise ValueError(f"{directory} is missing device timing for epoch {invocation.inv}")
                run_samples.append(
                    {
                        "epoch": invocation.inv,
                        "aicore_us": spans[AICORE_WALL].dur / 1_000,
                        "device_us": spans[DEVICE_WALL].dur / 1_000,
                    }
                )
        if len(run_samples) != sample_count or any(
            row["aicore_us"] <= 0 or row["device_us"] < row["aicore_us"] for row in run_samples
        ):
            raise ValueError(f"{directory} expected {sample_count} valid L0 timing pairs, got {run_samples}")
        result["samples"] = run_samples[result["warmup"] :]
        result["timing"] = {}
        for field in ("aicore_us", "device_us"):
            values = [row[field] for row in result["samples"]]
            result["timing"][field] = {
                "mean": mean(values),
                "median": median(values),
                "min": min(values),
                "max": max(values),
            }
    else:
        raise ValueError(f"{directory} has an unsupported profiling level")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("build", help="compile the callable and record the current CntNotify runtime")
    prepare = commands.add_parser("prepare-comparison", help="build an isolated A6 GM runtime from this checkout")
    prepare.add_argument("backend", choices=BACKENDS[1:])
    run = commands.add_parser("run", help="validate and capture one profiling level")
    run.add_argument("device", type=int)
    run.add_argument("output", type=Path)
    run.add_argument("--level", type=int, choices=(0, 2), required=True)
    run.add_argument("--backend", choices=BACKENDS, default="cntnotify")
    run.add_argument("--warmup", type=int, required=True)
    run.add_argument("--rounds", type=int, required=True)
    inspect = commands.add_parser("inspect", help="check saved captures and produce a JSON summary")
    inspect.add_argument("output", type=Path)
    inspect.add_argument("--backend", choices=BACKENDS, default="cntnotify")
    replay = commands.add_parser("swimlane", help="analyze a standalone raw L2 capture")
    replay.add_argument("capture", type=Path)
    options = parser.parse_args()

    if options.action == "build":
        _build_callable()
        _seal_runtime("cntnotify")
    elif options.action == "prepare-comparison":
        prepare_comparison(options.backend)
    elif options.action == "run":
        if options.device < 0 or options.warmup < 0 or options.rounds <= 0:
            parser.error("device and warmup must be nonnegative and rounds must be positive")
        result = run_level(options)
        (options.output / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    elif options.action == "inspect":
        result = {name: _analyze_level(options.output / name, options.backend) for name in ("L0", "L2")}
        for field in ("provenance", "device", "callable_sha256"):
            if result["L0"][field] != result["L2"][field]:
                raise ValueError(f"L0/L2 disagree on {field}")
        print(json.dumps(result, indent=2))
    else:
        print(json.dumps(measure_swimlane(options.capture), indent=2))


if __name__ == "__main__":
    main()
