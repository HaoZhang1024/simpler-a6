# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the standalone EXIT polling experiment with synthetic device receipts."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import exit_poll as poll
    from test_a6_hscb_limits import BOARD, write_native_job
finally:
    del sys.path[:2]


def test_overlay_separates_check_and_retirement_without_changing_baseline():
    header = (poll.REPO / poll.HEADER).read_text(encoding="utf-8")
    assert poll.overlay(header, "A") == header
    for arm, expected in (("B", (16000, 0, 384)), ("C", (384, 4, 16000)), ("D", (16000, 0, 16000))):
        source = poll.overlay(header, arm)
        idle, stride, active = expected
        assert f"PERCOUNTER_EXIT_POLL_CYCLES = {idle};" in source
        assert f"PERCOUNTER_EXIT_POLL_STRIDE_CYCLES = {stride};" in source
        assert f"now - last_poll < {active}U" in source
        assert source.count("percounter_soc_sram_read(") == header.count("percounter_soc_sram_read(")
    with pytest.raises(ValueError, match="interval users"):
        poll.overlay(header + "PERCOUNTER_EXIT_POLL_CYCLES", "B")


def test_only_core_image_changes_and_collisions_are_rejected(tmp_path):
    base = dict(
        runtime_receipt=dict(runtime_source_sha256="tree", runtime_sha256={poll.CORE: "old", "host": "same"}),
        archive_sha256="archive",
        files={"lib/" + poll.CORE: "old", "reference": "same"},
    )
    build = poll.edited_build(base, "B", "new", "code", "overlay")
    assert build["files"] == {"lib/" + poll.CORE: "new", "reference": "same"}
    assert build["runtime_receipt"]["runtime_sha256"] == {poll.CORE: "new", "host": "same"}
    assert base["runtime_receipt"]["runtime_sha256"][poll.CORE] == "old"
    with (
        patch.object(poll, "originals", return_value={}),
        patch.object(poll, "check_arm", return_value={poll.CHAIN: build}),
        pytest.raises(ValueError, match="distinct"),
    ):
        poll.verify(tmp_path)


def test_failure_stops_before_second_device_submission(tmp_path):
    with (
        patch.object(poll, "verify", return_value={"A": {poll.DIAMOND: {}}}),
        patch.object(poll.field, "select_queue", return_value=None),
        patch.object(poll.field, "submit", side_effect=RuntimeError("device failed")) as submit,
        pytest.raises(RuntimeError, match="device failed"),
    ):
        poll.collect(tmp_path, 3)
    assert submit.call_count == 1


def case_build(case, arm):
    spec = poll.limits.FULL_WAVE_CASE.copy()
    if case == poll.DIAMOND:
        stages = [
            dict(source_task_id=i, block_num=1, kernel_ids=[0, -1, -1] if i in (0, 3) else [-1, 1, -1])
            for i in range(4)
        ]
        spec.update(case=case, source=dict(tasks=4, task_ids=list(range(4)), executions=4, stages=stages))
    return dict(checkout_revision="experiment", poll=dict(text=arm), case=spec)


def diamond_trace(path, raw):
    records = []
    workers = []
    for i, (w, start) in enumerate(((0, 20), (54, 44), (55, 46), (1, 72))):
        workers.append([w, i, 0, start, start + 10, 0, 0, 1])
        key = dict(task_id=i, worker_id=w, block_index=0)
        records.append(
            dict(
                **key,
                cycles=start + 10,
                kind="kernel_end",
                kernel_start_cycles=start,
                finish_cycles=start + 12,
                block_count=1,
                wait_start_cycles=start - 20,
                inputs_ready_cycles=start - 3,
                kernel_completion_cycles=start + 11,
            )
        )
        if i:
            records.append(dict(**key, kind="hscb_wait_satisfied", cycles=start - 16, threshold=1, group=0))
        if i == 3:
            records.append(dict(**key, kind="hscb_wait_satisfied", cycles=start - 7, threshold=1, group=1))
    raw["aicore_tasks"] = workers
    raw["calendar_task_events"].update(records=records, hscb_group_count=2, hscb_terminal=[])
    (path.parents[2] / "source-task-map.txt").write_text("0 0\n1 1\n2 2\n3 3\n")


def test_mirrored_collection_resume_and_report(tmp_path):
    arms = {a: {case: case_build(case, a) for case in poll.CASES} for a in poll.ARMS}
    calls = []

    def submit(queue, device, cmd):
        root = Path(cmd[4])
        case, arm, segment = root.parts[-3:]
        level, warmup, rounds = poll.PASSES[segment]
        assert cmd[-6:] == ["--pass", level, "--warmup", str(warmup), "--rounds", str(rounds)]
        calls.append((case, arm, segment))
        folder = root / level / "attempt-1/native"
        write_native_job(folder, poll.limits.LEVELS[level], warmup, rounds)
        info = {
            "status": "completed",
            "pass": level,
            "warmup": warmup,
            "rounds": rounds,
            "build": arms[arm][case],
            "host": "test",
            "board": BOARD,
            "log_environment": {},
        }
        poll.save_json(folder.parent / "feedback.json", info)
        for path in folder.rglob("chip_swimlane_records.json"):
            raw = json.loads(path.read_text())
            if case == poll.DIAMOND:
                diamond_trace(path, raw)
            else:
                for row in raw["calendar_task_events"]["records"]:
                    if row["kind"] == "hscb_wait_satisfied":
                        row.update(block_index=0, worker_id=54 if row["task_id"] == 2 else 0)
            poll.save_json(path, raw)

    with (
        patch.object(poll, "verify", return_value=arms),
        patch.object(poll.field, "select_queue", return_value=None),
        patch.object(poll.field, "submit", side_effect=submit),
    ):
        poll.collect(tmp_path, 3)
        poll.collect(tmp_path, 3)
        assert len(calls) == len(set(calls)) == 24
        for case in poll.CASES:
            assert "".join(a for c, a, _ in calls if c == case) == "ABCDDCBAABCD"
        with pytest.raises(ValueError, match="device"):
            poll.report(tmp_path, 2)
        poll.report(tmp_path, 3)
    result = (tmp_path / "exit-poll/feedback.md").read_text(encoding="utf-8")
    assert "B−A" in result and "D−C" in result and "0.000 / 0.009 / 0.004" in result
    assert result.count("落核与 HSCB 等待目标一致") == 2
    assert "17.500 / 17.500" in result
