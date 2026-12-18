# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""CPU checks for matching the direct-counter control to the whole HWTS plan."""

import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import full_calendar as suite
    import hwts_factors as factors
    from test_a6_hscb_limits import BOARD, write_native_job
    from test_a6_waitspr import write_trace
finally:
    del sys.path[:2]


def host(native, arm, n, case):
    folder = native / "rank0/host"
    folder.mkdir(parents=True, exist_ok=True)
    groups = 1 if case == suite.CHAIN else 29
    cuts = 0 if arm != "F" else (5 if case == suite.CHAIN else 367)
    text = "A6 static calendar: plan=0102030405060708 binding=0a12131516171819 waits=20\n"
    if arm == "W":
        text += "A6 mixed WaitSpr: HSCB groups=8 GM watermark/fallback slots=25\n"
    else:
        text += f"A6 direct calendar: mode={9 if arm == 'D' else 10} barriers={cuts} groups={groups} slots={groups} "
        if cuts == 367:
            text += "cube=1 vector=175 mix=191 bridges=0\n"
        else:
            text += f"cube=0 vector=0 mix={cuts} bridges=0\n"
    p = folder / "host.997.log"
    p.write_text(text * n)
    return p


def test_rejects_incomplete_bindings(tmp_path):
    p = host(tmp_path, "F", 2, suite.LOW)
    assert suite.binding(tmp_path, "F", 2)["groups"] == 29
    for stale in ("mode=10", "slots=29", "mix=191"):
        p = host(tmp_path, "F", 2, suite.LOW)
        p.write_text(p.read_text().replace(stale, stale.split("=")[0] + "=1"))
        with pytest.raises(ValueError, match="binding"):
            suite.binding(tmp_path, "F", 2)
    with pytest.raises(ValueError, match="incomplete"):
        suite.binding(tmp_path, "F", 3)


def test_failed_job_stops_before_more_launches(tmp_path):
    with (
        patch.object(suite, "verify", return_value={}),
        patch.object(suite.field, "select_queue", return_value=None),
        patch.object(suite.field, "submit", side_effect=RuntimeError("failed")) as submit,
        pytest.raises(RuntimeError, match="failed"),
    ):
        suite.collect(tmp_path, 3, submit=True)
    submit.assert_called_once()


def test_rejects_changed_order_or_static_plan():
    data = {"order": "a", "bind": {"stamp": ("plan", 1)}}
    suite.verify_plans({"D": {"trace": data}, "F": {"trace": dict(data, bind={"stamp": ("plan", 2)})}})
    for different in (dict(order="b"), dict(bind={"stamp": ("new", 1)})):
        with pytest.raises(ValueError):
            suite.verify_plans({"D": {"trace": data}, "F": {"trace": data | different}})


@pytest.mark.parametrize("single_factor", [False, True])
def test_replay_mixed_chain_and_lowlat(tmp_path, monkeypatch, single_factor):
    runner = factors if single_factor else suite
    cases = runner.CASES
    controls = {arm: "F" for arms in cases.values() for arm in arms} if single_factor else {a: a for a in suite.MODES}
    visits = []
    builds = {}
    matrix = dict(
        revision="local",
        baseline="prior",
        matched=False,
        arms={a: dict(packages={}, preload_sites=int(a == "I")) for a in controls},
    )
    for case, arms in cases.items():
        for arm in arms:
            target = suite.package(tmp_path, arm, case)
            target.mkdir(parents=True)
            data = dict(
                bundle="bundle",
                case=suite.limits.FULL_WAVE_CASE,
                runtime_receipt=dict(backend=suite.MODES[controls[arm]]),
            )
            builds[target] = data
            suite.save_json(target / ("build.json" if case == suite.LOW else "prepared.json"), data)
            matrix["arms"][arm]["packages"][case] = suite.mixed.manifest_hash(tmp_path / arm, case)
    suite.save_json(tmp_path / ("factors.json" if single_factor else "full.json"), matrix)

    def submit(queue, device, cmd):
        case, arm, stage = cmd[-3:]
        visits.append((case, arm, stage))
        runner.one(tmp_path, case, arm, stage)

    def run_native(*paths, level, warmup, rounds, pgo):
        assert pgo == "disabled"
        arm = controls[visits[-1][1]]
        native = paths[-1]
        write_native_job(native, level, warmup, rounds)
        host(native, arm, warmup + rounds, suite.CHAIN)
        result = native / "rank0/result.json"
        suite.save_json(result, dict(suite.read_json(result), pgo_enabled=False))
        for dep in native.rglob("deps.json"):
            g = suite.read_json(dep)
            g["tasks"] = [
                dict(
                    task_id=str(i),
                    block_num=n,
                    kernel_ids=[0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1],
                )
                for i, (n, roles) in enumerate(suite.limits.STAGES)
            ]
            suite.save_json(dep, g)
        for f in native.rglob("chip_swimlane_records.json"):
            write_trace(f, suite.CHAIN, "E")
            raw = suite.read_json(f)
            events = raw["calendar_task_events"]
            if arm == "F":
                for ev in events["records"]:
                    if ev["kind"] == "hscb_wait_satisfied":
                        ev["kind"] = "handoff_wait_barrier"
                events["hscb_terminal"] = [dict(group=0, task_id=5, target=108, observed=108)]
            suite.save_json(f, raw)

    def low_run(target, action, info, backend, output):
        case, arm, stage = visits[-1]
        name, warmup, n = suite.counts(case, stage)
        assert name == action and backend == suite.MODES[controls[arm]]
        write_native_job(output, 0, warmup, n)
        host(output, controls[arm], warmup + n, case)
        info.update(
            action=name,
            backend=backend,
            rounds=n,
            warmup=warmup,
            checks=[{}] * n,
            revision="local",
            pgo=False,
            board=BOARD,
            package=matrix["arms"][arm]["packages"][case],
        )

    actual = suite.full_hwts_evidence.analyze

    def analyze(native, case, warmup, n):
        if case == suite.CHAIN:
            return actual(native, case, warmup, n)
        arm = controls[native.parents[2].name]
        row = dict(
            window_us=7000,
            blank_us=42,
            critical_us=4600,
            gaps_us=[0.2] * 43,
            hwts_waits=int(arm == "F"),
            hscb_waits=17628,
            prebound=12515,
            proj_prebound=720,
            projection_counter_pairs=7,
        )
        return dict(groups=8 if arm == "W" else 29, order="flat", rounds=[row] * n)

    monkeypatch.setattr(suite.field, "select_queue", lambda d: None)
    monkeypatch.setattr(suite.field, "submit", submit)
    monkeypatch.setattr(suite.lowlat, "run", low_run)
    monkeypatch.setattr(suite.lowlat, "revision", lambda: "local")
    monkeypatch.setattr(suite.lowlat, "verify", lambda *args, **kw: True)
    monkeypatch.setattr(suite.limits, "_read_prepared", lambda p, backend: builds[p])
    monkeypatch.setattr(suite.limits, "device_lock", nullcontext)
    monkeypatch.setattr(suite.limits, "identify_board", lambda _: BOARD)
    monkeypatch.setattr(suite.limits, "run_native", run_native)
    monkeypatch.setattr(suite.full_hwts_evidence, "analyze", analyze)
    if single_factor:
        monkeypatch.setattr(factors, "check_matrix", lambda *_: None)
    with patch.dict(suite.os.environ, {}):
        runner.collect(tmp_path, 3, submit=True)
        runner.collect(tmp_path, 3, submit=True)
        runner.collect(tmp_path, 3, submit=False)
    if single_factor:
        assert len(visits) == len(set(visits)) == 27
        assert "".join(arm for _, arm, _ in visits) == "BFSIBFSIISFB" + "BFVIRBFVIRRIVFB"
        text = (tmp_path / "feedback.md").read_text(encoding="utf8")
        assert "五处间隔" in text and "投影间隔" in text and "正序" in text
        with pytest.raises(ValueError, match="device"):
            runner.collect(tmp_path, 2, submit=False)
        return
    assert len(visits) == len(set(visits)) == 15
    assert "".join(arm for _, arm, _ in visits) == "DFDFFD" + "WDFWDFFDW"
    text = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert "五处交接" in text and "720.0/860" in text and "F−D" in text
    assert "434 / 434" in text and "108 / 108" in text
    assert "每轮 O-B 预绑定 —" in text and text.count("720.0/860") == 2
    with pytest.raises(ValueError, match="device"):
        runner.collect(tmp_path, 2, submit=False)
