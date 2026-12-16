# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the offline comparison of WaitSpr and saved EXIT runs."""

import gzip
import sys
from pathlib import Path

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import waitspr_audit as audit
    from test_a6_hscb_limits import BOARD, write_native_job
finally:
    del sys.path[:2]


def saved_chain(root):
    build = {"case": audit.limits.FULL_WAVE_CASE, "runner_sha256": "runner", "runtime_receipt": {"backend": "hscb"}}
    cohort = {"host": "test", "board": BOARD, "log_environment": {"ASCEND_GLOBAL_LOG_LEVEL": "2"}}
    for segment, (level, warmup, rounds) in audit.poll.PASSES.items():
        path = root / "runs" / audit.poll.CHAIN / "C" / segment / level / "attempt-1/native"
        write_native_job(path, audit.limits.LEVELS[level], warmup, rounds)
        audit.save_json(
            path.parent / "feedback.json",
            {**cohort, "status": "completed", "pass": level, "warmup": warmup, "rounds": rounds, "build": build},
        )
        if level == "l2":
            for dep in path.rglob("deps.json"):
                graph = audit.read_json(dep)
                graph["tasks"] = [
                    dict(
                        task_id=str(i),
                        block_num=width,
                        kernel_ids=[0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1],
                    )
                    for i, (width, roles) in enumerate(audit.limits.STAGES)
                ]
                audit.save_json(dep, graph)
    return build, cohort


def test_model_quantization_and_missing_evidence(tmp_path):
    build, cohort = saved_chain(tmp_path)
    info = audit.inspect_case(tmp_path, audit.poll.CHAIN, "C", build, cohort)
    assert info["core"] == 17.5
    assert info["outside"] == 72.5
    assert info["zero"] == pytest.approx(0.6)
    assert info["fixed"] == pytest.approx(5.6)
    assert info["info"] is None
    assert info["tail"] is None
    assert info["endpoint_error_ns"] is None
    next(tmp_path.rglob("deps.json")).unlink()
    info = audit.inspect_case(tmp_path, audit.poll.CHAIN, "C", build, cohort)
    assert info["zero"] is None and info["fixed"] is None
    assert info["core"] == 17.5


def test_wrong_baseline_refused(tmp_path):
    build, cohort = saved_chain(tmp_path)
    with pytest.raises(ValueError, match="Different image"):
        audit.inspect_case(tmp_path, audit.poll.CHAIN, "C", dict(build, runner_sha256="changed"), cohort)


def test_log_presence_is_distinct_from_level_setting(tmp_path):
    folder = tmp_path / "rank0/ascend"
    folder.mkdir(parents=True)
    assert audit.count_info(tmp_path) is None
    (folder / "device.log").write_text("unrelated debug text\n")
    assert audit.count_info(tmp_path) == 0
    with gzip.open(folder / "device.log.1.gz", "wb") as log:
        log.write(b"aicpu_execute: Starting AICPU kernel execution\n" * 2)
    assert audit.count_info(tmp_path) == 2


def test_matched_c_run_audit_on_saved_files(tmp_path, monkeypatch):
    current = tmp_path / "new"
    prior = tmp_path / "old"
    build, cohort = saved_chain(current)
    saved_chain(prior)
    for root in (current, prior):
        audit.save_json(root / "details.json", dict(cohort=cohort))
    for path in current.rglob("feedback.json"):
        data = audit.read_json(path)
        data["build"]["comparison"] = {"text": "test"}
        audit.save_json(path, data)
    arms = {"C": {audit.poll.CHAIN: dict(build, comparison={"text": "test"})}}
    monkeypatch.setattr(audit.waitspr, "verify", lambda _: arms)
    monkeypatch.setattr(audit.waitspr, "MODES", {"C": "hscb"})
    monkeypatch.setattr(audit.poll, "CASES", (audit.poll.CHAIN,))
    audit.report(current, prior)
    out = (current / "audit.md").read_text(encoding="utf-8")
    assert "上轮 C | 17.500 | 0.600 | 5.600" in out
    info = audit.read_json(current / "audit.json")
    assert info["full_wave_mix_chain/C"] == info["full_wave_mix_chain/上轮 C"]
    data = audit.read_json(prior / "details.json")
    data["cohort"]["host"] = "other"
    audit.save_json(prior / "details.json", data)
    audit.report(current, prior)
    assert "full_wave_mix_chain/上轮 C" not in audit.read_json(current / "audit.json")


def test_duration_residual_includes_all_l0_pairs(tmp_path):
    host = tmp_path / "rank0/host"
    host.mkdir(parents=True)
    prefix = "[STRACE] pid=23 inv=2 ts=0 clk=dev name=chip.run.runner_run."
    (host / "host.999.log").write_text(
        prefix
        + "device_wall dev_id=3 dev_start_cycle=1000 dev_end_cycle=2050 dev_cnt_hz=1000000000 dur=1050\n"
        + prefix
        + "aicore_wall clock_source=aicore aicore_start_cycle=1100 "
        "aicore_end_cycle=1800 aicore_cnt_hz=1000000000 dur=698\n"
    )
    info = dict(warmup=0, rounds=1, board=BOARD)
    assert audit.endpoints(tmp_path, info) == 2
    assert audit.endpoints(tmp_path, dict(info, rounds=2)) is None
