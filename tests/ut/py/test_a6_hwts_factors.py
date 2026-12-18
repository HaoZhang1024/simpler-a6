# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Single-change controls for the A6 HWTS measurements."""

import sys
from pathlib import Path

import pytest

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / "support/a6_calendar"))
try:
    import hwts_factors as exp
finally:
    sys.path.pop(0)


def test_vector_budget_is_the_only_changed_input():
    rows, _, links = exp.lowlat.schedule()
    budgets = exp.vector_rows(rows)
    affected = [i for i, (before, after) in enumerate(zip(rows, budgets, strict=True)) if before != after]
    assert len(affected) == 85
    assert sum(rows[i].blocks for i in affected) == 2090
    assert all(rows[i].kind == 2 for i in affected)
    assert not {a for a, _ in links}.intersection(affected)
    for before, after in zip(rows, budgets, strict=True):
        assert before == after._replace(v1=before.v1)
        assert max(after.v0, after.v1) == before.v0


def test_isolated_device_specialization():
    code = exp.poll.overlay((exp.poll.REPO / exp.poll.HEADER).read_text(encoding="utf8"), "C")
    assert exp.specialize(code, "F") == code
    for arm, key in (("S", "Stage"), ("I", "Preload"), ("R", "SampleProgress")):
        source = exp.specialize(code, arm)
        assert source != code
        assert source.replace(f"= A6CalendarProbe::{key};", "= A6CalendarProbe::Off;") == code
        with pytest.raises(ValueError):
            exp.specialize(source, arm)
    with pytest.raises(ValueError):
        exp.specialize(code, "V")


def test_rejects_extra_changes():
    baseline = {exp.CORE: "core", "bin/runner": "runner", **dict.fromkeys(exp.BUDGETS, "schedule")}
    edited = {**baseline, exp.CORE: "new"}
    exp.validate_delta(exp.CHAIN, "S", baseline, edited)
    exp.validate_delta(exp.LOW, "V", baseline, {**baseline, **dict.fromkeys(exp.BUDGETS, "v0")})
    for arm, wrong in [("V", edited), ("I", baseline), ("R", {**edited, "bin/runner": "new"})]:
        with pytest.raises(ValueError, match="changed files"):
            exp.validate_delta(exp.LOW, arm, baseline, wrong)


def test_rejects_unmatched_plans():
    control = {
        "bind": {"barriers": 367, "groups": 29, "kinds": [1, 175, 191, 0], "stamp": "a"},
        "order": "workers",
        "rounds": [{"hscb_waits": 17628}],
    }
    for bad in ({"order": "other"}, {"bind": {**control["bind"], "stamp": "b"}}, {"rounds": [{"hscb_waits": 17627}]}):
        with pytest.raises(ValueError):
            exp.verify_plans(exp.LOW, {"F": {"trace": control}, "V": {"trace": control | bad}})


def test_failed_launch_preserves_partial_output(tmp_path, monkeypatch):
    exp.save_json(tmp_path / "factors.json", {})
    monkeypatch.setattr(exp, "check_matrix", lambda *_: None)
    monkeypatch.setattr(exp.field, "select_queue", lambda _: None)
    monkeypatch.setattr(exp.full, "read_step", lambda *a, **kw: None)
    visits = []

    def submit(queue, device, cmd):
        visits.append(cmd[-3:])
        exp.full.step_dir(tmp_path, *cmd[-3:]).mkdir(parents=True)
        raise RuntimeError("timeout")

    monkeypatch.setattr(exp.field, "submit", submit)
    with pytest.raises(RuntimeError, match="timeout"):
        exp.collect(tmp_path, 0, submit=True)
    with pytest.raises(ValueError, match="interrupted"):
        exp.collect(tmp_path, 0, submit=True)
    assert visits == [[exp.CHAIN, "B", "trace"]]
