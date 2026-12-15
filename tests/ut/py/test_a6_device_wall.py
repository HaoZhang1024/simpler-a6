# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check saved phase clocks and the one-variable logging experiment."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import device_wall as wall
    from test_a6_hscb_limits import BOARD, BUILD, write_native_job, write_pass
finally:
    del sys.path[:2]


def test_saved_matches_l2_thread_markers_without_cross_core_clock_subtraction(tmp_path):
    case = wall.limits.FULL_WAVE
    write_pass(tmp_path / case, "l0")
    native = write_pass(tmp_path / case, "l2")
    rank = native / "rank0"
    log = rank / "host/host.123.log"
    lines = []
    for line in log.read_text().splitlines():
        if f"name={wall.DEVICE_WALL} " in line:
            run = int(line.split(" inv=")[1].split()[0]) - 1
            begin = 2**55 + run * 1_000_000
            line += f" clk=dev dev_id=3 dev_start_cycle={begin} dev_end_cycle={begin + 90000} dev_cnt_hz=1000000000"
            if run:
                path = rank / f"run{run}/recording_0/execution_1/chip_swimlane_records.json"
                raw = json.loads(path.read_text())
                raw["aicpu_lifecycle_records"] = [
                    {"ready_publish_start_cycles": begin + 40000},
                    {"sinks_observed_cycles": begin + 60000},
                ]
                path.write_text(json.dumps(raw))
        lines.append(line)
    log.write_text("\n".join(lines))
    with patch.object(wall, "CASES", (case,)):
        assert wall.saved(tmp_path)
    report = json.loads((tmp_path / "device-wall.json").read_text())
    l2 = report[case]["l2"][0]
    assert [l2[k] for k in ("before_start_us", "start_to_sinks_us", "after_sinks_us")] == [40, 20, 30]
    assert report[case]["l0"][0]["outside_us"] == 79


@pytest.mark.parametrize("fault", ["none", "duration", "duplicate", "missing", "receipt"])
def test_chain_l0_endpoint_receipt(tmp_path, fault):
    case = wall.limits.FULL_WAVE
    native = write_pass(tmp_path / case, "l0")
    feedback = native.parent / "feedback.json"
    info = json.loads(feedback.read_text())
    info["board"]["device"] = 0
    feedback.write_text(json.dumps(info))
    verdict = native / "rank0/result.json"
    data = json.loads(verdict.read_text())
    data["device"] = 0
    verdict.write_text(json.dumps(data))
    lines = []
    for inv in range(1, 12):
        head = f"[STRACE] pid=22 inv={inv} clk=dev ts=0"
        dev = 30000 if inv == 1 else 527825 + (fault == "receipt")
        lines.append(
            f"{head} name={wall.DEVICE_WALL} dev_id=0 dur={dev} dev_cnt_hz=1000000000 "
            f"dev_start_cycle=99 dev_end_cycle={99 + dev}"
        )
        if fault == "missing" and inv == 4:
            continue
        lines.append(
            f"{head} name={wall.AICORE_WALL} dur={9974 + 2 * (fault == 'duration' and inv == 4)} "
            f"clock_source=aicore aicore_cnt_hz=500000000 aicore_start_cycle={2**55} "
            f"aicore_end_cycle={2**55 + 4987}"
        )
        if fault == "duplicate" and inv == 4:
            lines.append(lines[-1])
    (native / "rank0/host/host.123.log").write_text("\n".join(lines))
    assert wall.audit_endpoints(tmp_path) == (fault == "none")
    assert ("PASS" if fault == "none" else "FAIL") in (tmp_path / "l0-endpoints.md").read_text(encoding="utf-8")


def test_rejects_mismatched_clock_and_unordered_lifecycle():
    dev = SimpleNamespace(
        attrs="dev_id=0 dev_start_cycle=100 dev_end_cycle=140 dev_cnt_hz=1000000000", dur=40, is_device=True
    )
    raw = {"metadata": {"platform": "a6", "clock_freq_hz": 100}, "aicpu_lifecycle_records": []}
    with pytest.raises(ValueError, match="frequency"):
        wall.cpu_segments(dev, raw, 0)
    raw["metadata"]["clock_freq_hz"] = 1_000_000_000
    raw["aicpu_lifecycle_records"] = [{"ready_publish_start_cycles": 141, "sinks_observed_cycles": 160}]
    with pytest.raises(ValueError, match="out of order"):
        wall.cpu_segments(dev, raw, 0)


def test_logging_comparison_uses_four_fresh_runs_of_identical_input(tmp_path):
    case = wall.limits.FULL_WAVE
    build = {**BUILD, "runner_sha256": "native"}
    passdir = write_pass(tmp_path / "results" / case, "l2").parent
    record = wall.limits.read_json(passdir / "feedback.json")
    record["build"] = build
    wall.save_json(passdir / "feedback.json", record)
    settings = []

    def run(cmd, *, env, check):
        assert check and cmd[-6:] == ["--pass", "l0", "--warmup", "1", "--rounds", "5"]
        output = Path(cmd[4])
        folder = output / "l0/attempt-1/native"
        write_native_job(folder, 0, warmup=1, rounds=5)
        level = env["ASCEND_GLOBAL_LOG_LEVEL"]
        settings.append(level)
        wall.save_json(
            folder.parent / "feedback.json",
            {
                "status": "completed",
                "pass": "l0",
                "build": build,
                "board": BOARD,
                "host": "a6",
                "warmup": 1,
                "rounds": 5,
                "log_environment": {"ASCEND_GLOBAL_LOG_LEVEL": level},
            },
        )

    with (
        patch.object(wall.shutil, "which", return_value=None),
        patch.dict(os.environ, {"TASK_DEVICE": "3"}),
        patch.object(wall.limits, "_read_prepared", return_value=build),
        patch.object(wall.subprocess, "run", side_effect=run),
    ):
        wall.compare_logs(tmp_path, 3)
    assert settings == ["1", "2", "2", "1"]
    result = wall.limits.read_json(next(tmp_path.glob("device-wall-logs-*/device-wall-ab.json")))
    assert result["runner"] == "native"
    assert [len(b["samples"]) for b in result["blocks"]] == [5, 5, 5, 5]
    assert result["blocks"][0]["device_log"]["entry_lines"] is None
