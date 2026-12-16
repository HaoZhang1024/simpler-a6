# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the three A6 backends with saved single-card records, without a device."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import mixed_suite as suite
    from test_a6_hscb_limits import BOARD, write_model_trace, write_native_job
    from test_a6_waitspr import builds, write_trace
finally:
    del sys.path[:2]


def host_bind(folder, arm, groups):
    path = folder / "rank0/host/host.098.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = {"C": "A6 calendar", "W": "A6 mixed WaitSpr"}
    line = "A6 calendar: CntNotify bind add_offset=0x20 slots=28 expected=28"
    if arm in prefix:
        line = f"{prefix[arm]}: HSCB groups={groups} GM watermark/fallback slots=28"
    path.write_text(line + "\n")


def test_run_order_and_stop(tmp_path):
    steps = list(suite.schedule())
    assert len(set(steps)) == len(steps) == 48
    assert steps[:3] == [("lowlat", arm, "l2") for arm in "NCW"]
    seen = set()
    calls = []

    def saved(root, case, arm, level, device, cohort):
        return (case, arm, level) if (case, arm, level) in seen else None

    def submit(queue, device, cmd):
        item = tuple(cmd[-3:])
        calls.append(item)
        if len(calls) == 3:
            raise RuntimeError("first failure")
        seen.add(item)

    with (
        patch.object(suite, "verify"),
        patch.object(suite.field, "select_queue", return_value=None),
        patch.object(suite.field, "submit", side_effect=submit),
        patch.object(suite, "saved", side_effect=saved),
        patch.object(suite, "measure"),
    ):
        with pytest.raises(RuntimeError, match="first failure"):
            suite.collect(tmp_path, 3)
        assert calls == steps[:3]
        suite.collect(tmp_path, 3)
        suite.collect(tmp_path, 3)
    assert calls == steps[:3] + steps[2:]


def test_generic_trace_distinguishes_uncovered_and_wrong_routes(tmp_path):
    path, raw, graph = write_model_trace(tmp_path)
    events = raw["calendar_task_events"]
    events["records"] = [e for e in events["records"] if e["kind"] == "kernel_end"]
    events["hscb_group_count"] = 0
    suite.save_json(path, raw)
    n = suite.trace(tmp_path, path, graph, "N")
    w = suite.trace(tmp_path, path, graph, "W")
    assert n["placement"] == w["placement"] and not w["waits"]
    member = events["records"][0]
    events["hscb_group_count"] = 1
    events["records"].append(dict(member, kind="hscb_wait_satisfied", group=0, threshold=1))
    suite.save_json(path, raw)
    assert suite.trace(tmp_path, path, graph, "W")["waits"] == 1
    with pytest.raises(ValueError, match="CntNotify"):
        suite.trace(tmp_path, path, graph, "N")
    events["records"][-1]["worker_id"] = 999
    suite.save_json(path, raw)
    with pytest.raises(ValueError, match="member"):
        suite.trace(tmp_path, path, graph, "W")


def test_lowlat_worker_and_receipt(tmp_path, monkeypatch):
    folder = tmp_path / "W/lowlat/prepared"
    folder.mkdir(parents=True)
    suite.save_json(folder / "build.json", {})
    digest = suite.manifest_hash(tmp_path / "W", "lowlat")
    suite.save_json(tmp_path / "matrix.json", dict(arms={"W": dict(packages={"lowlat": digest})}))

    def run(root, action, info, backend):
        assert backend == "hscb-mixed-waitspr"
        assert action == "l2"
        assert info["log_environment"] == suite.waitspr.LOG_ENV
        info.update(
            board=BOARD,
            package=digest,
            pgo=False,
            action=action,
            warmup=0,
            rounds=3,
            checks=[{}] * 3,
            projection_pairs=129,
            projection_members=2580,
            hscb_groups=[8] * 3,
        )
        host_bind(root / action, "W", 8)

    monkeypatch.setattr(suite.lowlat, "run", run)
    with patch.dict(suite.os.environ, {"ASCEND_GLOBAL_LOG_LEVEL": "1"}):
        suite.one(tmp_path, "lowlat", "W", "l2")
    job = suite.saved(tmp_path, "lowlat", "W", "l2", 3, {})
    assert suite.measure("lowlat", "W", "l2", job)["projection_pairs"] == 129
    with pytest.raises(ValueError, match="binding"):
        suite.measure("lowlat", "C", "l2", job)
    with pytest.raises(ValueError, match="environment"):
        suite.saved(tmp_path, "lowlat", "W", "l2", 1, {})
    suite.save_json(folder / "build.json", {"changed": True})
    with pytest.raises(ValueError, match="Invalid Lowlat"):
        suite.saved(tmp_path, "lowlat", "W", "l2", 3, {})


@pytest.mark.parametrize("arm", list("NCW"))
def test_saved_chain(tmp_path, arm):
    name = suite.limits.FULL_WAVE
    base = tmp_path / arm
    prepared = suite.package(base, name)
    prepared.mkdir(parents=True)
    build = builds()[arm][name]
    suite.save_json(prepared / "prepared.json", build)
    cohort = {}
    for level in ("l2", "l0"):
        native = base / "results" / name / level / "attempt-1/native"
        warmup, rounds = suite.counts(name, level)
        write_native_job(native, suite.limits.LEVELS[level], warmup, rounds)
        host_bind(native, arm, 1)
        for path in native.rglob("chip_swimlane_records.json"):
            write_trace(path, name, arm)
        info = dict(
            pass_name=level,
            status="completed",
            warmup=warmup,
            rounds=rounds,
            build=build,
            log_environment=suite.waitspr.LOG_ENV,
            host="test",
            board=BOARD,
            clock_freq_hz=10**9,
        )
        info["pass"] = level
        suite.save_json(native.parent / "feedback.json", info)
        job = suite.saved(tmp_path, name, arm, level, 3, cohort)
        result = suite.measure(name, arm, level, job)
        if level == "l2":
            assert result["hscb_waits"] == [0 if arm == "N" else 217] * rounds
            assert all(len(row["stages"]) == 6 for row in result["rows"])
        else:
            assert result["aicore_us"] == 17.5


def test_report_with_unmatched_placements_and_partial_coverage(tmp_path, monkeypatch):
    matrix = dict(
        revision="runtime",
        source="source",
        arms={a: dict(binary=dict(waitspr_sites=24 if a == "W" else 0)) for a in "NCW"},
    )

    def saved(root, case, arm, level, device, cohort):
        cohort.update(board=BOARD)
        return root, dict(build=dict(case=dict(case=case)))

    def measure(case, arm, level, job):
        if level == "l0":
            return dict(aicore_us=3.0, device_us=31.0)
        return dict(
            kernel_window_us=4,
            placement=[1 if case == "swa" and arm == "N" else 0],
            targets=[arm if case == "engram" else 1],
            hscb_groups=[1],
            hscb_waits=[10],
            projection_hscb_members=0 if arm == "N" else 2500,
            projection_members=2580,
            projection_pairs=129,
            projection_hscb_pairs=129,
            projection_first_start_mean_us=0.5,
            projection_first_start_p50_us=0.4,
            projection_first_start_p95_us=0.8,
            rows=[
                dict(
                    path="x", stages=[dict(skew=0.1)] * 3, gaps=[dict(gap=1, before=0, wait=1, after=0, unknown=0)] * 2
                )
            ],
        )

    monkeypatch.setattr(suite, "verify", lambda root: matrix)
    monkeypatch.setattr(suite, "saved", saved)
    monkeypatch.setattr(suite, "measure", measure)
    monkeypatch.setattr(
        suite.grid,
        "analyze_round",
        lambda *args: {"fixed_worker_1us": dict(ticks=25), "zero_gap": dict(lower_ticks=10, optimal=False)},
    )
    assert suite.report(tmp_path, 3, 1) == 0
    text = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert "0.500 / 0.400 / 0.800" in text
    assert "lowlat | 投影覆盖不全 | — | —" in text
    assert "swa | 落核变化 | — | —" in text
    assert "engram | 等待目标变化 | — | —" in text
    assert "1.000 | 2.500 | +20.00% | 0/1" in text
    assert "c1a_reuse | 一致 | +0.000 | +0.000" in text
