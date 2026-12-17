# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""CPU checks of the static calendar C/W sweep and its rejection conditions."""

import os
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import fixed_compare as fixed
    from test_a6_hscb_limits import BOARD, write_model_trace, write_native_job
    from test_a6_mixed_suite import host_bind
finally:
    del sys.path[:2]

LOG = "A6 static calendar: plan=0123456789abcdef binding=1123456789abcdef waits=502\n"
MATRIX = dict(identity={"revision": "host", "suite": "device"}, packages={"C": {}, "W": {}})


def test_static_log_checks_every_launch(tmp_path):
    host_bind(tmp_path, "C", 4)
    path = tmp_path / "rank0/host/host.099.log"
    path.write_text(LOG * 3)
    assert fixed.host_stamp(tmp_path, "C", 3)[-1] == 4
    for text in [LOG * 2, LOG * 2 + LOG.replace("012345", "112345"), LOG * 2 + LOG.replace("112345", "212345")]:
        path.write_text(text)
        with pytest.raises(ValueError, match="static receipts"):
            fixed.host_stamp(tmp_path, "C", 3)


def test_plan_checks_include_member_order_and_waits():
    c = dict(stamp=("p", "b", "502", 4), hz=1, waits=[5] * 3, keys=[("place", "order", "target")])
    assert fixed.mismatch(dict(C=c, W=c)) == ""
    for change in (
        dict(stamp=("p", "different", "502", 4)),
        dict(keys=[("other", "order", "target")]),
        dict(keys=[("place", "reverse", "target")]),
        dict(keys=[("place", "order", "other")]),
        dict(keys=c["keys"] * 2),
        dict(waits=[5, 0, 5]),
        dict(hz=2),
    ):
        assert fixed.mismatch(dict(C=c, W=c | change))


def test_runner_keeps_snapshot_and_verifies_pgo_result(tmp_path, monkeypatch):
    spec = fixed.limits.FULL_WAVE_CASE | {"validation": {"kind": "frozen_forward", "reference_count": 6}}
    args = dict(level=0, warmup=3, rounds=10)

    def native(*paths, **kwargs):
        assert kwargs == dict(args, pgo="disabled")
        write_native_job(paths[-1], **args)
        verdict = paths[-1] / "rank0/result.json"
        fixed.save_json(
            verdict,
            fixed.read_json(verdict) | dict(execution="replay", pgo_enabled=False, validated_against_fused_prefix=True),
        )

    monkeypatch.setattr(fixed.limits, "run_native", native)
    record = dict(board=BOARD, build=dict(case=spec, bundle="case-bundle"), pgo_enabled=False, warmup=3, rounds=10)
    record["pass"] = "l0"
    fixed.limits._collect_pass(tmp_path, tmp_path / "native", record, {})
    with pytest.raises(ValueError, match="validated"):
        fixed.limits._verify_numeric(tmp_path / "native", 3, 0, 3, 10, spec)


def test_abba_reuse_and_saved_evidence(tmp_path, monkeypatch):
    visits = []
    packages = {}
    matrix = dict(identity=MATRIX["identity"], packages={"C": {}, "W": {}})
    for arm in "CW":
        for case in fixed.CASES:
            src = fixed.package(tmp_path, arm, case)
            src.mkdir(parents=True)
            _, _, spec = write_model_trace(tmp_path / "model" / arm / case)
            spec.update(case=case, kernel_count=2, validation=dict(kind="frozen_forward"))
            build = dict(case=spec, bundle="case-bundle", runtime_receipt=dict(backend=fixed.suite.MODES[arm]))
            packages[src] = build
            fixed.save_json(src / "prepared.json", build)
            matrix["packages"][arm][case] = fixed.suite.manifest_hash(tmp_path / arm, case)
    fixed.save_json(tmp_path / "fixed.json", matrix)

    def submit(queue, device, cmd):
        arm, case, segment = cmd[-3:]
        visits.append((case, segment, arm))
        fixed.run_one(tmp_path, arm, case, segment)

    def native(*paths, level, warmup, rounds, pgo):
        arm = visits[-1][-1]
        assert pgo == "disabled"
        folder = paths[-1]
        write_native_job(folder, level, warmup, rounds)
        verdict = folder / "rank0/result.json"
        fixed.save_json(
            verdict,
            fixed.read_json(verdict) | dict(execution="replay", pgo_enabled=False, validated_against_fused_prefix=True),
        )
        host_bind(folder, arm, 1)
        (folder / "rank0/host/host.099.log").write_text(LOG * (warmup + rounds))
        if level == 2:
            for i in range(warmup, warmup + rounds):
                path, raw, _ = write_model_trace(folder / f"rank0/run{i}")
                events = raw["calendar_task_events"]
                member = next(e for e in events["records"] if e["kind"] == "kernel_end")
                events["records"] = [e for e in events["records"] if e["kind"] == "kernel_end"]
                events["records"].append(dict(member, kind="hscb_wait_satisfied", group=0, threshold=1))
                fixed.save_json(path, raw)

    monkeypatch.setattr(fixed, "revision", lambda: "host")
    monkeypatch.setattr(fixed.suite.field, "submit", submit)
    monkeypatch.setattr(fixed.limits, "device_lock", nullcontext)
    monkeypatch.setattr(fixed.limits, "_read_prepared", lambda path, backend: packages[path])
    monkeypatch.setattr(fixed.limits, "identify_board", lambda _: BOARD)
    monkeypatch.setattr(fixed.limits, "run_native", native)
    with patch.dict(os.environ, {"ASCEND_GLOBAL_LOG_LEVEL": "1"}):
        assert fixed.analyze(tmp_path, 3, collect=True) == 0
        assert fixed.analyze(tmp_path, 3, collect=True) == 0
        assert fixed.analyze(tmp_path, 3) == 0
    assert len(visits) == 12
    for case in fixed.CASES:
        assert "".join(arm for name, seg, arm in visits if name == case) == "CWCWWC"
    report = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert report.count("| 合计 |") == 2
    assert "C→W" in report and "W→C" in report
    with pytest.raises(ValueError, match="changed package"):
        fixed.analyze(tmp_path, 1)
    logs = fixed.output(tmp_path, "W", "swa", "reverse")
    marker = next(logs.rglob("host.099.log"))
    marker.write_text(marker.read_text().replace("112345", "212345"))
    assert fixed.analyze(tmp_path, 3) == 1
    report = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert "L0 与 L2" in report and report.count("| 合计 |") == 1


def test_skip_mismatched_case_before_l0(tmp_path, monkeypatch):
    calls = []

    def sample(root, arm, case, segment, device, cohort):
        calls.append((case, segment))
        return dict(stamp=(arm, "b", "1", 1), keys=[], waits=[1], windows=[1], hz=1)

    monkeypatch.setattr(fixed, "checked", sample)
    monkeypatch.setattr(fixed, "verify", lambda _: MATRIX)
    assert fixed.analyze(tmp_path, 3, collect=True) == 1
    assert len(calls) == 4 and all(s == "trace" for _, s in calls)
    assert "合计" not in (tmp_path / "feedback.md").read_text(encoding="utf8")


def test_device_failure_stops_remaining_submissions(tmp_path):
    with (
        patch.object(fixed, "verify", return_value=MATRIX),
        patch.object(fixed, "checked", return_value=None),
        patch.object(fixed.suite.field, "submit", side_effect=RuntimeError("failed")) as send,
        pytest.raises(RuntimeError, match="failed"),
    ):
        fixed.analyze(tmp_path, 3, collect=True)
    send.assert_called_once()
