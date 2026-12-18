# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Measure complete A6 calendar kernel windows without assuming a barrier route."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from hscb_limits import _clock, _member_timings, _round_trace
from lowlat import schedule
from peer_ipc0 import read_json
from run_full_wave import RUNTIME
from run_full_wave import STAGES as CHAIN_STAGES


def _plan(case):
    if case == "full_wave_mix_chain":
        links = [(i - 1, i) for i in range(1, len(CHAIN_STAGES))]
        return CHAIN_STAGES, links, links, set(range(len(CHAIN_STAGES)))
    if case == "lowlat":
        rows, edges, links = schedule()
        stages = [(row.blocks, (("aic",), ("aiv",), ("aic", "aiv"))[row.kind]) for row in rows]
        return stages, sorted(edges), links, {i for i, row in enumerate(rows) if row.sync}
    raise ValueError(f"Unknown full HWTS evidence case: {case}")


def _lanes(raw, stages, sync):
    core_types = raw["metadata"]["core_types"]
    lanes = [[] for _ in core_types]
    members = defaultdict(list)
    for worker, task, _, start, end, _, block, count in raw["aicore_tasks"]:
        if not all(type(value) is int for value in (worker, task, start, end, block, count)):
            raise ValueError("Expected integer member timings and indices")
        if not 0 <= worker < len(lanes) or not 0 <= task < len(stages) or not 0 < start < end:
            raise ValueError("Invalid worker, task or timing")
        if count != stages[task][0] or not 0 <= block < count:
            raise ValueError("Invalid member block")
        members[task].append((block, worker))
        lanes[worker].append((start, end, task, block))
    for task, (blocks, roles) in enumerate(stages):
        actual = Counter((block, core_types[worker]) for block, worker in members[task])
        if actual != Counter((block, role) for block in range(blocks) for role in roles):
            raise ValueError(f"Missing or duplicate members for task {task}")
        if task in sync and len({worker for _, worker in members[task]}) != len(members[task]):
            raise ValueError(f"Task {task} reuses a synchronized worker")
    for lane in lanes:
        lane.sort()
        if any(before[1] > after[0] for before, after in zip(lane, lane[1:])):
            raise ValueError("Overlapping kernels on one worker")
    return lanes, {(task, block, worker) for task, values in members.items() for block, worker in values}


def _wait_stats(events, groups, members, projections):
    hwts_waits = hscb_waits = prebound = proj_prebound = 0
    counter_tasks = set()
    for event in events["records"]:
        kind = event["kind"]
        if kind not in ("kernel_end", "handoff_wait_barrier", "hscb_wait_satisfied"):
            continue
        task = event["task_id"]
        if (task, event["block_index"], event["worker_id"]) not in members:
            raise ValueError(f"Unknown member in {kind}")
        if kind == "handoff_wait_barrier":
            hwts_waits += 1
        elif kind == "hscb_wait_satisfied":
            if not 0 <= event["group"] < groups or event["threshold"] <= 0:
                raise ValueError("Invalid HSCB wait")
            hscb_waits += 1
            counter_tasks.add(task)
        elif event.get("window_prebound"):
            prebound += 1
            proj_prebound += task in projections

    return {
        "hwts_waits": hwts_waits,
        "hscb_waits": hscb_waits,
        "prebound": prebound,
        "proj_prebound": proj_prebound,
        "projection_counter_pairs": len(projections & counter_tasks),
    }


def _measure(raw, stages, edges, links, sync, projections):
    metadata = raw["metadata"]
    if (raw["chip_swimlane_level"], metadata["platform"], metadata["runtime"], metadata["scheduler_model"]) != (
        2,
        "a6",
        RUNTIME,
        "calendar",
    ) or Counter(metadata["core_types"]) != {"aic": 54, "aiv": 54}:
        raise ValueError("Expected a full 54C+54V A6 L2 HBG calendar trace")
    hz = _clock(raw)
    us = 1e6 / hz
    events = raw["calendar_task_events"]
    if events["dropped"] != 0 or events["unmatched_deferred_updates"] != 0:
        raise ValueError("Dropped or unmatched calendar events")
    groups = events.get("hscb_group_count", 0)
    if type(groups) is not int or not 0 <= groups <= 32:
        raise ValueError("Invalid HSCB group count")
    lanes, members = _lanes(raw, stages, sync)
    timings = _member_timings(raw)
    starts = [min(t[0] for t in timings[i]) for i in range(len(stages))]
    ends = [max(t[1] for t in timings[i]) for i in range(len(stages))]
    durations = [max(t[1] - t[0] for t in timings[i]) for i in range(len(stages))]
    if any(ends[a] > starts[b] for a, b in edges):
        raise ValueError("A successor started before its producer ended")
    predecessors = defaultdict(list)
    for a, b in edges:
        predecessors[b].append(a)
    critical = []
    for task, duration in enumerate(durations):
        critical.append(duration + max((critical[a] for a in predecessors[task]), default=0))

    # Merge all running intervals to find the time with no kernel on any worker.
    intervals = sorted((start, end) for lane in lanes for start, end, _, _ in lane)
    first, last = intervals[0]
    blank = 0
    for start, end in intervals[1:]:
        blank += max(0, start - last)
        last = max(last, end)

    sinks = set(range(len(stages))) - {a for a, _ in edges}
    terminals = events.get("hscb_terminal", [])
    if not projections and groups and len(terminals) != 1:
        raise ValueError("Missing or duplicate chain terminal watermark")
    for terminal in terminals:
        if (
            terminal["task_id"] not in sinks
            or not 0 <= terminal["group"] < groups
            or not 0 < terminal["target"] <= terminal["observed"]
        ):
            raise ValueError("Invalid HSCB terminal watermark")
    # Use the paired group watermark above for completion. The AICPU
    # observation and AICore task times may have different clock origins.
    if not any(row.get("sinks_observed_cycles", 0) > 0 for row in raw["aicpu_lifecycle_records"]):
        raise ValueError("Missing AICPU sink observation")
    sequence = [
        (worker, metadata["core_types"][worker], [(task, block) for _, _, task, block in lane])
        for worker, lane in enumerate(lanes)
    ]
    return (
        groups,
        sequence,
        {
            "window_us": (last - first) * us,
            "blank_us": blank * us,
            "critical_us": max(critical) * us,
            "terminal": terminals,
            "gaps_us": [(starts[b] - ends[a]) * us for a, b in links],
            **_wait_stats(events, groups, members, projections),
        },
    )


def analyze(native: Path, case: str, warmup: int, rounds: int) -> dict:
    """Validate measured L2 rounds and report execution order and kernel timings."""
    if type(rounds) is not int or type(warmup) is not int or rounds <= 0 or warmup < 0:
        raise ValueError("Expected nonnegative warmup and positive measured round count")
    stages, edges, links, sync = _plan(case)
    projections = {b for _, b in links} if case == "lowlat" else set()
    orders, samples = [], []
    groups_by_round = set()
    for run in range(warmup, warmup + rounds):
        path = _round_trace(native / "rank0", run)
        try:
            raw = read_json(path)
            graph = read_json(path.parents[2] / "deps.json")
            if {(str(a), str(b)) for a, b in edges} != {(str(e["pred"]), str(e["succ"])) for e in graph["edges"]}:
                raise ValueError("Unexpected dependency graph")
            groups, sequence, stats = _measure(raw, stages, edges, links, sync, projections)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
        groups_by_round.add(groups)
        orders.append(sequence)
        samples.append(stats)
    if len(groups_by_round) != 1:
        raise ValueError("HSCB group count changed across rounds")
    if any(order != orders[0] for order in orders[1:]):
        raise ValueError("Per-worker order changed between static L2 rounds")
    return {
        "order": sha256(json.dumps(orders[0], separators=(",", ":")).encode()).hexdigest(),
        "groups": groups_by_round.pop(),
        "rounds": samples,
    }
