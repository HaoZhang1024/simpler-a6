# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Offline checks for mixed WaitSpr placement, target and variability reporting."""

import sys
from pathlib import Path

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import mixed_audit as audit
    from test_a6_hscb_limits import write_model_trace
finally:
    del sys.path[:2]


def fixture(worker=0, threshold=6, reverse=False):
    tasks = [[worker, t, 0, start, start + 1, 0, 0, 1] for t, start in enumerate((2, 1) if reverse else (1, 2))]
    event = dict(kind="hscb_wait_satisfied", task_id=1, worker_id=worker, block_index=0, group=0, threshold=threshold)
    raw = dict(
        metadata=dict(core_types=["aic", "aic", "aiv"]), aicore_tasks=tasks, calendar_task_events=dict(records=[event])
    )
    row = dict(
        placement=audit.digest([(0, worker, 0), (1, worker, 0)]), targets=audit.digest([(1, worker, 0, 0, threshold)])
    )
    return raw, row


def test_worker_change_keeps_same_role_and_threshold():
    x = audit.trace_key(*fixture())
    y = audit.trace_key(*fixture(worker=1))
    assert x[0] != y[0] and x[2] != y[2] and x[3] == y[3]
    assert x[3] != audit.trace_key(*fixture(worker=2))[3]
    assert x[3] != audit.trace_key(*fixture(threshold=7))[3]
    reverse = audit.trace_key(*fixture(reverse=True))
    assert reverse[0] == x[0] and reverse[1] != x[1]
    with pytest.raises(ValueError, match="evidence"):
        audit.trace_key(fixture(worker=1)[0], fixture()[1])


def test_overlap_is_weighted_by_smaller_stratum_size():
    c = {"a": [1, 3, 2], "b": [2], "c": [0]}
    w = {"a": [1, 1], "b": [4, 4], "d": [100]}
    assert audit.matched_windows(dict(C=c, W=w)) == (3, 0)
    assert audit.matched_windows(dict(C=c, W={"z": [1]})) == (0, None)


def test_lowlat_links_survive_reordering_and_reject_duplicates(tmp_path):
    jobs, reports = {}, {}
    for arm, offset in (("C", 1), ("W", 0)):
        folder = tmp_path / arm
        folder.mkdir()
        jobs[arm, "l2"] = folder, None
        rows = []
        for i in range(3):
            links = [dict(producer=k, consumer=k + 1, gap_us=i + offset) for k in range(43)]
            rows.append(dict(projection_links=links if offset else links[::-1], placement="p", targets="t"))
        reports[arm] = dict(l2=dict(placement=["p"] * 3, targets=["t"] * 3, projection_first_start_mean_us=1 + offset))
        audit.suite.save_json(folder / "handoffs.json", rows)
    assert "43/43" in audit.compare_links(jobs, reports)[1]
    rows[1]["projection_links"][0] = rows[1]["projection_links"][1]
    audit.suite.save_json(folder / "handoffs.json", rows)
    with pytest.raises(ValueError, match="43"):
        audit.compare_links(jobs, reports)


def test_saved_report_reads_original_raw_files(tmp_path, monkeypatch):
    jobs = {}
    results = {name: {} for name in audit.suite.CASES}
    for case, arms in results.items():
        for arm in audit.suite.MODES:
            native = tmp_path / case / arm
            native.mkdir(parents=True)
            info = dict(warmup=0, rounds=1, samples=[{"aicore_us": 4}])
            jobs[case, arm, "l0"] = native, info
            jobs[case, arm, "l2"] = native, info
            if case == audit.suite.LOW:
                links = [dict(producer=i, consumer=i + 1, gap_us=0.5) for i in range(43)]
                rows = [dict(projection_links=links, placement="same", targets="same")] * 3
                audit.suite.save_json(native / "handoffs.json", rows)
                data = dict(placement=["same"] * 3, targets=["same"] * 3, projection_first_start_mean_us=0.5)
            elif case in audit.suite.waitspr.CASES:
                data = {}
            else:
                path, _, _ = write_model_trace(native / "rank0/run0")
                raw, meta = fixture()
                audit.suite.save_json(path, raw)
                data = dict(rows=[dict(meta, path=str(path.relative_to(native)), waits=1, window=3)])
            arms[arm] = dict(l2=data, l0=dict(aicore_us=4))

    audit.suite.save_json(
        tmp_path / "details.json", dict(missing=[], results=results, cohort=dict(board=dict(device=3)))
    )
    monkeypatch.setattr(audit.suite, "verify", lambda root: dict(revision="test"))
    monkeypatch.setattr(audit.suite, "saved", lambda root, c, a, level, d, h: jobs[c, a, level])
    monkeypatch.setattr(audit.suite.limits, "l0_samples", lambda *args: [dict(aicore_us=4)])
    audit.report(tmp_path)
    text = (tmp_path / "audit.md").read_text(encoding="utf8")
    assert "swa | 1 / 1 / 1 | 1 | 1 / 1 / 1 | 1/1 | 0.000" in text
    assert "lowlat | 4.000" in text
    results["swa"]["W"]["l0"]["aicore_us"] = 5
    with pytest.raises(ValueError, match="original sweep"):
        audit.l0_values("swa", "W", jobs["swa", "W", "l0"], results["swa"]["W"]["l0"])
