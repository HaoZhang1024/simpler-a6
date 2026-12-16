# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Validate the matched CntNotify, polled HSCB and hardware-wait sweep on CPU."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import waitspr as testbed
    from test_a6_exit_poll import case_build, diamond_trace
    from test_a6_hscb_limits import BOARD, capture, write_native_job
finally:
    del sys.path[:2]


def test_bad_routes_never_count_as_hardware_wait():
    trace = capture()
    with pytest.raises(ValueError, match="HSCB"):
        testbed.wait_evidence(trace, "N", testbed.CHAIN)
    with pytest.raises(ValueError, match="coverage"):
        testbed.wait_evidence(trace, "W", testbed.CHAIN)


def test_disassembly_checks_real_instructions():
    with pytest.raises(ValueError, match="WAIT_SPR"):
        testbed.instructions("100: 00 ST_HSCB.no_comp.b64 x0, x1\n", "W")
    with pytest.raises(ValueError, match="WAIT_SPR"):
        testbed.instructions("100: 00 ST_HSCB.no_comp.b64 x0, x1\n108: 00 WAIT_SPR.S X0\n", "C")
    assert testbed.instructions("100: 00 ST_HSCB.no_comp.b64 x0, x1\n108: 00 WAIT_SPR.S X0\n", "W") == 1


def test_stop_on_first_failed_pass(tmp_path):
    with (
        patch.object(testbed, "verify", return_value=builds()),
        patch.object(testbed.field, "select_queue", return_value=None),
        patch.object(testbed.field, "submit", side_effect=RuntimeError("launch failed")) as send,
        pytest.raises(RuntimeError, match="launch failed"),
    ):
        testbed.collect(tmp_path, 3)
    assert send.call_count == 1


def builds():
    return {
        a: {
            c: {**case_build(c, a), "runtime_receipt": {"backend": mode, "revision": "test"}, "comparison": {"text": a}}
            for c in testbed.CASES
        }
        for a, mode in testbed.MODES.items()
    }


def write_trace(path, case, arm):
    raw = testbed.read_json(path)
    if case == testbed.DIAMOND:
        diamond_trace(path, raw)
        for row in raw["calendar_task_events"]["records"]:
            if row["kind"] == "hscb_wait_satisfied" and row["task_id"] == 3 and row["group"] == 0:
                row["threshold"] = 2
    else:
        events = raw["calendar_task_events"]
        rows = [e for e in events["records"] if e["kind"] == "kernel_end"]
        for task, count in enumerate((0, 54, 54, 54, 1, 54)):
            for e in [f for f in rows if f["task_id"] == task][:count]:
                rows.append(
                    dict(
                        kind="hscb_wait_satisfied",
                        task_id=task,
                        worker_id=e["worker_id"],
                        block_index=e["block_index"],
                        group=0,
                        threshold=(0, 54, 162, 216, 324, 326)[task],
                        cycles=e["kernel_start_cycles"] - 5,
                    )
                )
        events["records"] = rows
    if arm == "N":
        events = raw["calendar_task_events"]
        events.update(
            records=[e for e in events["records"] if e["kind"] == "kernel_end"], hscb_terminal=[], hscb_group_count=0
        )
    testbed.save_json(path, raw)


LOG_ENV = {"ASCEND_GLOBAL_LOG_LEVEL": "2", "ASCEND_MODULE_LOG_LEVEL": None, "ASCEND_SLOG_PRINT_TO_STDOUT": None}


@pytest.mark.parametrize("initial", [{}, {key: "1" for key in LOG_ENV}])
def test_worker_sets_warning_before_native_run(tmp_path, initial):
    argv = ["waitspr.py", "one", str(tmp_path), "W", testbed.CHAIN, "trace"]
    with (
        patch.dict(os.environ, initial, clear=True),
        patch.object(sys, "argv", argv),
        patch.object(testbed.limits, "run_pass") as run,
    ):
        seen = []
        run.side_effect = lambda *args, **kwargs: seen.append({key: os.environ.get(key) for key in LOG_ENV})
        testbed.main()
        assert seen == [LOG_ENV]


def test_schedule_report_and_replay(tmp_path):
    arms = builds()
    visits = []

    def submit(queue, device, cmd):
        arm, case, segment = cmd[-3:]
        visits.append((case, arm, segment))
        level, warmup, rounds = testbed.poll.PASSES[segment]
        folder = tmp_path / "runs" / case / arm / segment / level / "attempt-1/native"
        write_native_job(folder, testbed.limits.LEVELS[level], warmup, rounds)
        info = {
            "status": "completed",
            "pass": level,
            "warmup": warmup,
            "rounds": rounds,
            "build": arms[arm][case],
            "host": "test",
            "clock_freq_hz": 1_000_000_000,
            "board": BOARD,
            "log_environment": LOG_ENV,
        }
        testbed.save_json(folder.parent / "feedback.json", info)
        for path in folder.rglob("chip_swimlane_records.json"):
            write_trace(path, case, arm)
        n = 1 if case == testbed.CHAIN else 2
        note = {
            "N": f"A6 calendar: CntNotify bind add_offset=0x20 slots={n + 1} expected={n + 1}",
            "C": f"A6 calendar: HSCB groups={n} GM watermark/fallback slots={n}",
            "W": f"A6 WaitSpr: groups={n} slots={n} task_gm=0 task_cntnotify=0",
        }[arm]
        (folder / "rank0/host/host.998.log").write_text(note + "\n")

    with (
        patch.object(testbed, "verify", return_value=arms),
        patch.object(testbed.field, "select_queue", return_value=None),
        patch.object(testbed.field, "submit", side_effect=submit),
    ):
        testbed.collect(tmp_path, 3)
        testbed.collect(tmp_path, 3)
        assert len(set(visits)) == len(visits) == 18
        for case in testbed.CASES:
            assert "".join(a for c, a, _ in visits if c == case) == "NCWNCWWCN"
        with pytest.raises(ValueError, match="device"):
            testbed.report(tmp_path, 2)
        testbed.report(tmp_path, 3)
        text = (tmp_path / "feedback.md").read_text(encoding="utf-8")
        assert "W−N" in text and "W−C" in text
        assert "mpmd_diamond" in text and "full_wave_mix_chain" in text
        assert "0.000 / 0.009 / 0.004" in text
        assert "ASCEND_GLOBAL_LOG_LEVEL=2" in text

        # A completed sweep remains readable even if its original log policy differs.
        for path in tmp_path.rglob("feedback.json"):
            info = testbed.read_json(path)
            info["log_environment"] = dict.fromkeys(LOG_ENV)
            testbed.save_json(path, info)
        with patch.dict(os.environ, {"ASCEND_GLOBAL_LOG_LEVEL": "2"}):
            testbed.report(tmp_path, 3)
        assert "ASCEND_GLOBAL_LOG_LEVEL=未设" in (tmp_path / "feedback.md").read_text(encoding="utf-8")
        with pytest.raises(ValueError, match="ASCEND_GLOBAL_LOG_LEVEL"):
            testbed.collect(tmp_path, 3)
        assert len(visits) == 18
