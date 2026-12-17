# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Validate the matched Lowlat sweep without launching an operator."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import hwts_compare as bench
    from test_a6_hscb_limits import BOARD
    from test_a6_hwts_evidence import _capture
finally:
    del sys.path[:2]


def images():
    return dict(revision="test", arms={arm: dict(package=arm) for arm in bench.MODES})


def result(arm):
    w = arm == "W"
    return dict(
        stamp=("plan", "baseline" if w else "hwts", "1", 8),
        order="order",
        targets=["same"] * 3,
        routes=["HSCB" if w else "HWTS"] + ["HSCB"] * 42,
        barriers=int(not w),
    )


def test_only_same_barrier_cuts_are_comparable():
    groups = {arm: result(arm) for arm in bench.MODES}
    bench.verify_traces(groups)
    for other in (
        dict(stamp=("new", "hwts", "1", 8)),
        dict(stamp=("plan", "new", "1", 8)),
        dict(order="reordered"),
        dict(routes=groups["E"]["routes"][::-1]),
        dict(targets=["changed"] * 3),
    ):
        with pytest.raises(ValueError):
            bench.verify_traces({**groups, "E": groups["E"] | other})


def test_single_vector_assembly():
    pipe = "SET_INTRA_BLOCKI.S #6 WAIT_INTRA_BLOCKI.MTE1 #6 SET_CROSS_CORE.MTE1 WAIT_FLAG_DEVI.MTE1 #8 "
    pipe += "SET_INTRA_BLOCKI.MTE1 #7 SET_FLAGI.MTE1.S #0 WAIT_FLAGI.MTE1.S #0 WAIT_INTRA_BLOCKI.S #7"
    bench.check_instructions(pipe, "P")
    bench.check_instructions(pipe, "E")
    with pytest.raises(ValueError, match="second Vector"):
        bench.check_instructions(pipe + " WAIT_INTRA_BLOCKI.MTE1 #22", "E")
    with pytest.raises(ValueError, match="missing"):
        bench.check_instructions(pipe, "L")


def test_real_step_validation_and_order(tmp_path, monkeypatch):
    matrix = images()
    visits = []
    monkeypatch.setattr(bench, "verify", lambda _: matrix)
    monkeypatch.setattr(bench.field, "select_queue", lambda _: None)
    original = bench.hwts_evidence.analyze

    def analyze(native, arm):
        data = original(native, arm)
        # The reduced fixture contains only cut members for the HWTS arms.
        data["order"] = "order"
        return data

    def submit(queue, device, cmd):
        arm, stage = cmd[-2:]
        visits.append((stage, arm))
        folder = tmp_path / arm / stage
        action = "l2" if stage == "trace" else "normal"
        n = bench.lowlat.PASSES[action][1]
        info = dict(
            host="cpu",
            board=BOARD,
            passed=True,
            checks=[{}] * n,
            rounds=n,
            warmup=bench.lowlat.WARMUP[action],
            action=action,
            pgo=False,
            revision="test",
            log_environment=bench.waitspr.LOG_ENV,
            backend=bench.MODES[arm],
            package=arm,
        )
        if action == "l2":
            _capture(folder, arm)
            info.update(kernel_window_us=7200, targets=["same"] * 3, hscb_groups=[8] * 3)
        else:
            info.update(samples=[dict(aicore_us=7140, device_us=7190)] * n)
        host = folder / "rank0/host"
        host.mkdir(parents=True)
        lines = "A6 mixed WaitSpr: HSCB groups=8 GM watermark/fallback slots=25\n"
        lines += "A6 static calendar: plan=0123456789abcdef binding=1123456789abcdef waits=20\n"
        if arm != "W":
            lines += f"A6 HWTS: mode={bench.COUNTERS[arm]} barriers=1 groups=8\n"
        (host / "host.1.log").write_text(lines * (n + info["warmup"]))
        bench.save_json(folder / "feedback.json", info)

    monkeypatch.setattr(bench.field, "submit", submit)
    monkeypatch.setattr(bench.hwts_evidence, "analyze", analyze)
    bench.analyze(tmp_path, 3, collect=True)
    assert "".join(a for _, a in visits) == "WLPEWLPEEPLW"
    bench.analyze(tmp_path, 3, collect=True)
    assert len(visits) == 12
    output = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert "1/43" in output and "E−P" in output and "7140.000" in output
    with pytest.raises(ValueError, match="device"):
        bench.analyze(tmp_path, 0)
    f = tmp_path / "E/forward/rank0/host/host.1.log"
    f.write_text(f.read_text().replace("112345", "212345"))
    with pytest.raises(ValueError, match="L0 and L2"):
        bench.analyze(tmp_path, 3)


def test_failed_device_job_stops_sequence(tmp_path):
    with (
        patch.object(bench, "verify", return_value=images()),
        patch.object(bench.field, "select_queue", return_value=None),
        patch.object(bench.field, "submit", side_effect=RuntimeError("launch failed")) as submit,
        pytest.raises(RuntimeError, match="launch failed"),
    ):
        bench.analyze(tmp_path, 3, collect=True)
    submit.assert_called_once()
