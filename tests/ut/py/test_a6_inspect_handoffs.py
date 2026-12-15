# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check gap accounting without a board or new traces."""

import json
import sys
from pathlib import Path

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import inspect_handoffs as inspect
    from test_a6_hscb_limits import write_native_job, write_pass
finally:
    del sys.path[:2]


def event(task, start, end, wait=None):
    row = dict(
        task_id=task,
        worker_id=task,
        block_index=0,
        kernel_start_cycles=start,
        cycles=end,
        row_begin_cycles=start - 8,
        kernel_completion_cycles=end + 3,
    )
    if wait is not None:
        row.update(wait_start_cycles=wait[0], inputs_ready_cycles=wait[1])
    return row


def test_clip_wait_to_business_gap_and_keep_publish_separate():
    before = [event(0, 1, 100), event(1, 21, 94)]
    after = [event(2, 120, 150, (104, 116)), event(3, 112, 133, (92, 109))]
    row = inspect.crossing(before, after, {(3, 3, 0)}, 1.0)
    assert row["gap"] == 12
    assert (row["before"], row["wait"], row["after"], row["unknown"]) == (0, 9, 3, 0)
    assert row["publish"] == 3
    assert row["hscb"] is True


def test_missing_wait_stays_unattributed_and_negative_gap_fails():
    first = [event(0, 1, 100)]
    row = inspect.crossing(first, [event(1, 103, 104)], set(), 0.5)
    assert row["gap"] == row["unknown"] == 1.5
    assert row["wait"] == 0
    with pytest.raises(ValueError, match="Completion"):
        inspect.crossing([dict(first[0], kernel_completion_cycles=90)], [event(1, 103, 104)], set(), 1.0)
    with pytest.raises(ValueError, match="overlap"):
        inspect.crossing(first, [event(1, 99, 112)], set(), 0.5)


def test_diamond_two_parallel_arms_count_once(tmp_path):
    # Source IDs and worker IDs need not match the graph's task IDs.
    (tmp_path / "source-task-map.txt").write_text("0 11\n1 14\n2 13\n3 19\n")
    directory = tmp_path / "recording_0/execution_1"
    directory.mkdir(parents=True)
    path = directory / "chip_swimlane_records.json"
    events = [event(11, 10, 20), event(14, 35, 54), event(13, 33, 45), event(19, 59, 60)]
    for e in events:
        e.update(kind="kernel_end", block_count=1, finish_cycles=e["cycles"] + 1)
    payload = dict(
        metadata=dict(clock_freq_hz=1_000_000),
        calendar_task_events=dict(records=events, dropped=0, unmatched_deferred_updates=0),
        aicore_tasks=[
            [r["worker_id"], r["task_id"], 0, r["kernel_start_cycles"], r["cycles"], 0, 0, 1] for r in events
        ],
    )
    path.write_text(json.dumps(payload))
    case = {"case": "mpmd_diamond", "source": {"tasks": 4, "task_ids": [0, 1, 2, 3]}}
    stages, gaps = inspect.split_trace(path, case, 50)
    assert [r["span"] for r in stages] == [10, 21, 1]
    assert [r["gap"] for r in gaps] == [13, 5]
    assert stages[1]["skew"] == 2
    with pytest.raises(ValueError, match="window"):
        inspect.split_trace(path, case, 60)


def test_replay_saved_chain_includes_cold_actuals_and_separates_model(tmp_path):
    for level in ("l0", "l2"):
        job = write_pass(tmp_path, level)
        if level == "l2":
            for path in job.rglob("chip_swimlane_records.json"):
                data = json.loads(path.read_text())
                for row in data["calendar_task_events"]["records"]:
                    if row["kind"] == "hscb_wait_satisfied":
                        row.update(block_index=0, worker_id=54 if row["task_id"] == 2 else 0)
                path.write_text(json.dumps(data))
    measured = inspect.limits.analyze(tmp_path)
    # Two on-device spans in the diagnostic process differ from both model scores.
    write_native_job(tmp_path / "ideal/attempt-1/native", level=0, warmup=0, rounds=2)
    measured["passes"]["ideal"] = "ideal/attempt-1"
    measured["host_ideal"] = dict(zero_us=3.0, one_us=8.0)
    output = "\n".join(inspect.report_case(tmp_path, measured))
    assert "10.000 / 11.000 µs" in output
    assert "3.000 / 8.000 µs" in output
    assert "t1 → t2 | 0.756" in output
    assert "10/10" in output
