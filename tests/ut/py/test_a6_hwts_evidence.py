# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the HWTS analyzer with offline L2 evidence."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "support/a6_calendar"))
try:
    import hwts_evidence
    from lowlat import schedule
finally:
    sys.path.pop(0)


def _event(kind, task, worker, cycles, **fields):
    return dict(kind=kind, task_id=task, worker_id=worker, block_index=worker % 20, cycles=cycles, **fields)


def _capture(root, arm, change=lambda raw: None):
    _, _, links = schedule()
    # Pick one observed HWTS cut and leave the rest as HSCB.
    cut = 4
    tasks, records, pairs = [], [], []
    for index, (producer, consumer) in enumerate(links):
        pairs.append(dict(producer=producer, consumer=consumer, gap_us=index / 10))
        hwts = index == cut and arm != "W"
        start = 1000 + index * 100
        if hwts:
            records.append(_event("kernel_end", producer, 0, start - 26))
            for worker in range(108):
                previous = 2000 + worker
                task = consumer if worker < 20 else 3000 + worker
                tasks.append([worker, previous, 0, start - 40, start - 30, 0, worker % 20, 20])
                if worker >= 20:
                    tasks.append([worker, task, 0, start, start + 20, 0, worker % 20, 20])
                records.append(_event("handoff_wait_barrier", task, worker, start - 10, end_cycles=start - 5))
                if arm == "E":
                    records.append(
                        _event("handoff_signal_barrier", previous, worker, start - 28, end_cycles=start - 27)
                    )
        for worker in range(20):
            tasks.append([worker, consumer, 0, start, start + 20, 0, worker, 20])
            records.append(
                _event(
                    "kernel_end",
                    consumer,
                    worker,
                    start + 20,
                    kernel_start_cycles=start,
                    wait_source="hardware_barrier" if hwts else "hscb",
                )
            )
            if not hwts:
                records.append(_event("hscb_wait_satisfied", consumer, worker, start - 3))
    if arm == "W":
        tasks.extend([worker, 2000 + worker, 0, 100, 110, 0, 0, 1] for worker in range(20, 108))
    records.append(_event("hscb_wait_satisfied", 5000, 0, 50))
    raw = dict(
        aicore_tasks=tasks,
        calendar_task_events={"records": records},
        metadata={"clock_freq_hz": 1000000},
    )
    for i in range(3):
        folder = root / "rank0" / f"run{i}" / "recording_0" / "execution_0"
        folder.mkdir(parents=True)
        if i == 2:
            change(raw)
        (folder / "chip_swimlane_records.json").write_text(json.dumps(raw), encoding="utf-8")
    report = [{"projection_links": pairs}] * 3
    (root / "handoffs.json").write_text(json.dumps(report), encoding="utf-8")


@pytest.mark.parametrize("arm", ["W", "L", "P", "E"])
def test_detects_routes_from_trace(tmp_path, arm):
    _capture(tmp_path, arm)
    result = hwts_evidence.analyze(tmp_path, arm)
    assert result["routes"] == ["HSCB"] * 4 + ["HSCB" if arm == "W" else "HWTS"] + ["HSCB"] * 38
    assert result["gaps"] == [[index / 10 for index in range(43)]] * 3
    assert result["barriers"] == (0 if arm == "W" else 1)
    assert result["early"] == (1 if arm == "E" else 0)
    assert len(result["order"]) == 64
    if arm == "E":
        assert result["timing"][0]["signal_end_spread_us"] == [0]
        assert result["timing"][0]["signal_begin_minus_lane_kernel_return_us"][0] == [2]
        assert result["timing"][0]["generations"][0]["entered_by_return"] == 108
        assert result["timing"][0]["generations"][0]["last_entry_to_first_kernel_us"] == 28


def _remove_record(raw, kind, worker):
    events = raw["calendar_task_events"]["records"]
    events.remove(next(event for event in events if event["kind"] == kind and event["worker_id"] == worker))


def _move_signal(raw):
    signal = next(e for e in raw["calendar_task_events"]["records"] if e["kind"] == "handoff_signal_barrier")
    signal["cycles"] += 40
    signal["end_cycles"] += 40


def _reorder_tasks(raw):
    raw["aicore_tasks"][0][3] = 1103


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda raw: _remove_record(raw, "handoff_wait_barrier", 107), "Worker 107 needs 1 barrier waits"),
        (lambda raw: _remove_record(raw, "handoff_signal_barrier", 107), "unexpected early signal count"),
        (lambda raw: _remove_record(raw, "kernel_end", 0), "needs all 20 receiver workers"),
        (_move_signal, "preceding lane row before its wait"),
        (_reorder_tasks, "execution order changed"),
    ],
)
def test_rejects_incomplete_or_changed_evidence(tmp_path, change, error):
    _capture(tmp_path, "E", change)
    with pytest.raises(ValueError, match=error):
        hwts_evidence.analyze(tmp_path, "E")


def test_requires_hwts_in_treatment(tmp_path):
    _capture(tmp_path, "W")
    with pytest.raises(ValueError, match="unexpected HWTS pair count 0"):
        hwts_evidence.analyze(tmp_path, "L")
