# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Validate the Lowlat HWTS experiment from three saved L2 rounds."""

import json
import math
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from hscb_limits import _clock, _round_trace
from lowlat import PASSES, schedule
from peer_ipc0 import read_json

WORKERS = range(108)


def _member(event):
    return event["task_id"], event["block_index"], event["worker_id"]


def _ordered_lanes(raw):
    lanes = defaultdict(list)
    for worker, task, _, start, end, _, block, _ in raw["aicore_tasks"]:
        lanes[worker].append((start, end, (task, block, worker)))
    if set(lanes) != set(WORKERS):
        raise ValueError("Incomplete 108-worker execution order")
    for lane in lanes.values():
        lane.sort()
        if any(a[0] == b[0] for a, b in zip(lane, lane[1:])):
            raise ValueError("Ambiguous per-worker execution order")
    return lanes


def _routes(ends, hscb, waits, lanes, links, rows, arm):
    members = defaultdict(set)
    for lane in lanes.values():
        for _, _, key in lane:
            members[key[0]].add(key)
    wait_members = {key for events in waits.values() for _, _, key in events}
    routes = []
    for producer, consumer in links:
        receivers = ends[consumer]
        expected = members[consumer]
        if len({key[2] for key in expected}) != 20 or len(receivers) != 20 or set(map(_member, receivers)) != expected:
            raise ValueError(f"Projection {producer} -> {consumer} needs all 20 receiver workers")
        hardware = sum(row.get("wait_source") == "hardware_barrier" for row in receivers)
        if hardware == 20:
            if (rows[producer].kind, rows[consumer].kind) != (2, 0) or hscb[consumer] or not expected <= wait_members:
                raise ValueError(f"Invalid HWTS waits for projection receiver {consumer}")
            function = "percounter_wait_calendar_barrier" if arm == "E" else "percounter_advance_calendar_barrier"
            if any(row.get("wait_function", function) != function for row in receivers):
                raise ValueError(f"Unexpected HWTS wait function for projection receiver {consumer}")
            routes.append("HWTS")
        elif hardware == 0 and len(hscb[consumer]) == 20 and set(map(_member, hscb[consumer])) == expected:
            routes.append("HSCB")
        else:
            raise ValueError(f"Incomplete or mixed wait routes for projection receiver {consumer}")
    return routes


def _lane_barriers(lane, waits, signals, count, arm):
    if len(waits) != count:
        raise ValueError(f"Worker {lane[0][2][2]} needs {count} barrier waits, got {len(waits)}")
    if len(signals) != (count if arm == "E" else 0):
        raise ValueError(f"Worker {lane[0][2][2]} has unexpected early signal count {len(signals)}")
    indices = {key: i for i, (_, _, key) in enumerate(lane)}
    waits.sort()
    signals.sort()
    indices_of_waits = []
    for begin, end, key in waits:
        i = indices.get(key)
        if i is None or not 0 < begin <= end <= lane[i][0]:
            raise ValueError(f"Invalid barrier wait interval or row for {key}")
        indices_of_waits.append(i)
    if indices_of_waits != sorted(set(indices_of_waits)):
        raise ValueError("Duplicate or out-of-order barrier wait row")

    return_offsets = []
    for (begin, end, key), (wait_begin, _, _), i in zip(signals, waits, indices_of_waits):
        if i == 0 or key != lane[i - 1][2] or not lane[i - 1][1] <= begin <= end <= wait_begin:
            raise ValueError(f"Early signal for {key} must be on the preceding lane row before its wait")
        return_offsets.append(begin - lane[i - 1][1])
    return return_offsets


def _round(raw, arm, links, rows):
    lanes = _ordered_lanes(raw)
    ends, hscb, waits, signals = (defaultdict(list) for _ in range(4))
    for event in raw["calendar_task_events"]["records"]:
        kind = event["kind"]
        if kind == "kernel_end":
            ends[event["task_id"]].append(event)
        elif kind == "hscb_wait_satisfied":
            hscb[event["task_id"]].append(event)
        elif kind in ("handoff_wait_barrier", "handoff_signal_barrier"):
            worker = event["worker_id"]
            if worker not in WORKERS:
                raise ValueError(f"Unexpected barrier worker {worker}")
            target = waits if kind == "handoff_wait_barrier" else signals
            target[worker].append((event["cycles"], event["end_cycles"], _member(event)))

    routes = _routes(ends, hscb, waits, lanes, links, rows, arm)
    count = routes.count("HWTS")
    if (count != 0) != (arm != "W"):
        raise ValueError(f"Arm {arm} has unexpected HWTS pair count {count}")

    offsets = [_lane_barriers(lanes[worker], waits[worker], signals[worker], count, arm) for worker in WORKERS]
    sequence = [key for worker in WORKERS for _, _, key in lanes[worker]]
    order = sha256(json.dumps(sequence, separators=(",", ":")).encode()).hexdigest()
    us = 1e6 / _clock(raw)
    # Align each generation by per-lane order, then identify its projection
    # from the actual twenty receiving blocks. These are software timestamps.
    receivers = {b: a for (a, b), route in zip(links, routes) if route == "HWTS"}
    generations = []
    for index in range(count):
        generation = [waits[w][index] for w in WORKERS]
        consumers = [key[0] for _, _, key in generation if key[0] in receivers]
        if len(consumers) != 20 or len(set(consumers)) != 1:
            raise ValueError("Mismatched HWTS generation across workers")
        consumer = consumers[0]
        producer = receivers.pop(consumer)
        returned = max(e["cycles"] for e in ends[producer])
        first = min(e["kernel_start_cycles"] for e in ends[consumer])
        starts = [signals[w][index][0] if arm == "E" else waits[w][index][0] for w in WORKERS]
        last = max(starts)
        if last > first:
            raise ValueError("Last HWTS participant reached the cut after receiver launch")
        generations.append(
            dict(
                consumer=consumer,
                last_entry_after_return_us=(last - returned) * us,
                last_entry_to_first_kernel_us=(first - last) * us,
                entered_by_return=sum(t <= returned for t in starts),
            )
        )
    # The host derives this marker from the executed window's binding
    # timestamps. An ordinary binding can also be prefetched, so its timing
    # relative to kernel entry alone cannot prove a window was used.
    bound = {_member(e) for records in ends.values() for e in records if e.get("window_prebound")}
    issuers = {key for records in signals.values() for _, _, key in records}
    receivers = {key for records in waits.values() for _, _, key in records}
    if receivers & bound:
        raise ValueError("A hardware acquire was consumed in a prebound window")
    producers = {a for (a, _), route in zip(links, routes) if route == "HWTS"}
    timing = {
        "prebound_rows": len(bound),
        "prebound_senders": len(issuers & bound),
        "prebound_projection_senders": sum(key[0] in producers for key in issuers & bound),
        "generations": generations,
        "wait_entry_spread_us": [
            (max(group) - min(group)) * us for group in zip(*([begin for begin, _, _ in waits[w]] for w in WORKERS))
        ],
        "signal_end_spread_us": [
            (max(group) - min(group)) * us for group in zip(*([end for _, end, _ in signals[w]] for w in WORKERS))
        ],
        "signal_begin_minus_lane_kernel_return_us": [[value * us for value in lane] for lane in offsets]
        if arm == "E"
        else [],
    }
    return routes, order, count, timing


def analyze(native: Path, arm: str) -> dict:
    """Return route, execution-order, and per-round timing evidence for W/L/P/E."""
    if arm not in ("W", "L", "P", "E"):
        raise ValueError(f"Unknown HWTS experiment arm {arm}")
    rounds = PASSES["l2"][1]
    reports = read_json(native / "handoffs.json")
    if len(reports) != rounds:
        raise ValueError(f"Expected {rounds} Lowlat handoff rounds")
    rows, _, links = schedule()
    gaps, timing = [], []
    reference = None
    for i, report in enumerate(reports):
        pairs = report["projection_links"]
        if [(p["producer"], p["consumer"]) for p in pairs] != links:
            raise ValueError(f"Round {i}: handoff report differs from the Lowlat projection sequence")
        values = [p["gap_us"] for p in pairs]
        if any(not math.isfinite(value) for value in values):
            raise ValueError(f"Round {i}: non-finite projection gap")
        gaps.append(values)
        try:
            routes, order, count, stats = _round(read_json(_round_trace(native / "rank0", i)), arm, links, rows)
        except ValueError as exc:
            raise ValueError(f"Round {i}: {exc}") from exc
        if reference is None:
            reference = (routes, order)
        elif (routes, order) != reference:
            raise ValueError(f"Round {i}: projection routes or per-worker execution order changed")
        timing.append(stats)
    return {
        "routes": routes,
        "order": order,
        "gaps": gaps,
        "barriers": count,
        "early": count if arm == "E" else 0,
        "timing": timing,
    }
