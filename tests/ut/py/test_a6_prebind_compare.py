# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check restored senders, matched controls and replay of a complete W/E/E2 sweep."""

import sys
from pathlib import Path

import pytest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import prebind_compare as bench
    from test_a6_hscb_limits import BOARD
    from test_a6_hwts_compare import result
    from test_a6_hwts_evidence import _capture
finally:
    del sys.path[:2]


def test_early_arrival_from_prebound_window(tmp_path):
    def mark(raw):
        events = raw["calendar_task_events"]["records"]
        signal = next(e for e in events if e["kind"] == "handoff_signal_barrier")
        producer = next(e for e in events if e["kind"] == "kernel_end" and e["cycles"] == signal["cycles"] + 2)
        sender = next(row for row in raw["aicore_tasks"] if row[1] == signal["task_id"])
        sender[1] = signal["task_id"] = producer["task_id"]
        producer["window_prebound"] = True

    _capture(tmp_path, "E")
    for p in tmp_path.rglob("chip_swimlane_records.json"):
        data = bench.read_json(p)
        mark(data)
        bench.save_json(p, data)
    records = bench.hwts.hwts_evidence.analyze(tmp_path, "E")["timing"]
    for row in records:
        assert row["prebound_rows"] == row["prebound_senders"] == row["prebound_projection_senders"] == 1
    p = next(tmp_path.rglob("chip_swimlane_records.json"))
    data = bench.read_json(p)
    receiver = next(e for e in data["calendar_task_events"]["records"] if e.get("wait_source") == "hardware_barrier")
    receiver["window_prebound"] = True
    bench.save_json(p, data)
    with pytest.raises(ValueError, match="acquire"):
        bench.hwts.hwts_evidence.analyze(tmp_path, "E")


def test_reject_changed_placement_credits_or_missing_signal():
    traces = {name: result(arm) | dict(early=int(arm == "E")) for name, arm in bench.ARMS.items()}
    bench.verify_traces(traces)
    for change in (
        dict(order="other"),
        dict(routes=traces["E"]["routes"][::-1]),
        dict(early=0),
        dict(targets=["new"] * 3),
        dict(stamp=("plan", "new", "1", 8)),
    ):
        with pytest.raises(ValueError):
            bench.verify_traces(traces | {"E2": traces["E2"] | change})


def test_experiment_reuses_successes_and_checks_old_and_new_packages(tmp_path, monkeypatch):
    matrix = dict(revision="checkout", baseline="old", arms={label: dict(package=label) for label in bench.ARMS})
    for label in bench.ARMS:
        (tmp_path / label / "prepared").mkdir(parents=True)
    bench.save_json(tmp_path / "hwts.json", matrix)
    monkeypatch.setattr(bench, "verify", lambda root: matrix)
    monkeypatch.setattr(bench.hwts.field, "select_queue", lambda _: None)
    monkeypatch.setattr(bench.hwts, "fingerprint", lambda p: p.parents[1].name)
    visits = []

    def run(target, action, info, backend, output):
        label = target.name
        arm = bench.ARMS[label]
        stage = output.name
        assert backend == bench.hwts.MODES[arm]
        n = bench.lowlat.PASSES[action][1]
        warmup = bench.lowlat.WARMUP[action]
        info.update(
            board=BOARD,
            revision="checkout",
            package=label,
            pgo=False,
            backend=backend,
            action=action,
            checks=[{}] * n,
            warmup=warmup,
            rounds=n,
        )
        if action == "l2":
            info.update(kernel_window_us=7200, targets=["same"] * n, hscb_groups=[8] * n)
        else:
            core = dict(W=7136, E=7143, E2=7133)[label]
            info["samples"] = [dict(aicore_us=core, device_us=core + 35)] * n
        host = output / "rank0/host"
        host.mkdir(parents=True)
        line = "A6 mixed WaitSpr: HSCB groups=8 GM watermark/fallback slots=25\n"
        line += "A6 static calendar: plan=0123456789abcdef binding=1123456789abcdef waits=20\n"
        if arm == "E":
            line += "A6 HWTS: mode=8 barriers=1 groups=8\n"
        (host / "host.1.log").write_text(line * (warmup + n))
        visits.append((stage, label))

    def submit(queue, device, cmd):
        label, stage = cmd[-2:]
        bench.hwts.run_one(tmp_path, bench.ARMS[label], stage, label=label)

    def evidence(native, arm):
        count = int(arm == "E")
        return dict(
            order="same",
            routes=["HWTS" if count else "HSCB"] + ["HSCB"] * 42,
            barriers=count,
            early=count,
            gaps=[[0.3] * 43] * 3,
            timing=[dict(prebound_rows=8, prebound_senders=2, prebound_projection_senders=1)] * 3,
        )

    monkeypatch.setattr(bench.lowlat, "run", run)
    monkeypatch.setattr(bench.hwts.field, "submit", submit)
    monkeypatch.setattr(bench.hwts.hwts_evidence, "analyze", evidence)
    monkeypatch.setattr(bench.hwts.waitspr, "configure_logging", lambda: None)
    for key, value in bench.hwts.waitspr.LOG_ENV.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    bench.analyze(tmp_path, 3, collect=True)
    bench.analyze(tmp_path, 3, collect=True)
    bench.analyze(tmp_path, 3)
    assert visits == [(stage, label) for stage, order in bench.ORDER.items() for label in order]
    assert [label for stage, label in visits if stage != "trace"] == ["W", "E", "E2", "E2", "E", "W"]
    output = (tmp_path / "feedback.md").read_text(encoding="utf8")
    assert "E2−E" in output and "合计 -10.000" in output and "合计 -3.000" in output
    assert "实际预绑定行 [8, 8, 8]" in output
    marker = tmp_path / "E2/reverse/rank0/host/host.1.log"
    marker.write_text(marker.read_text().replace("112345", "212345"))
    with pytest.raises(ValueError, match="bindings"):
        bench.analyze(tmp_path, 3)
