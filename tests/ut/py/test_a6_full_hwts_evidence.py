# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""CPU tests for full HWTS kernel-window measurements."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "support/a6_calendar"))
try:
    from full_hwts_evidence import analyze
    from lowlat import schedule
    from run_full_wave import STAGES
finally:
    sys.path.pop(0)


def _capture(root, case, run=0, *, change=lambda raw: None, shift=0):
    if case == "lowlat":
        rows, edges, links = schedule()
        stages = [(r.blocks, (("aic",), ("aiv",), ("aic", "aiv"))[r.kind]) for r in rows]
        projections = {b for _, b in links}
    else:
        stages = STAGES
        edges = [(i, i + 1) for i in range(5)]
        projections = set()
    tasks, events = [], []
    next_tick = 100 + shift
    for task, (blocks, roles) in enumerate(stages):
        for block in range(blocks):
            # Lowlat may place more than 54 blocks on each role's workers.
            for role in roles:
                worker = block % 54 + (54 if role == "aiv" else 0)
                start = next_tick + 10 * (block // 54)
                end = start + 7
                tasks.append([worker, task, 0, start, end, 0, block, blocks])
                member = dict(task_id=task, worker_id=worker, block_index=block, block_count=blocks)
                events.append(
                    dict(
                        kind="kernel_end",
                        kernel_start_cycles=start,
                        cycles=end,
                        finish_cycles=end,
                        window_prebound=task in projections,
                        **member,
                    )
                )
                if block == 0 and role == roles[0] and (task in projections or task == 1):
                    events.append(dict(kind="handoff_wait_barrier", cycles=start - 2, end_cycles=start - 1, **member))
                    if case == "lowlat":
                        events.append(
                            dict(kind="hscb_wait_satisfied", cycles=start - 1, group=0, threshold=1, **member)
                        )
        next_tick += 10 * ((blocks + 53) // 54)
    terminal = [{"task_id": len(stages) - 1, "group": 0, "target": 1, "observed": 1}] if case != "lowlat" else []
    raw = dict(
        chip_swimlane_level=2,
        metadata=dict(
            platform="a6",
            runtime="host_build_graph",
            scheduler_model="calendar",
            core_types=["aic"] * 54 + ["aiv"] * 54,
            clock_freq_hz=1000000,
        ),
        aicore_tasks=tasks,
        calendar_task_events=dict(
            records=events, dropped=0, unmatched_deferred_updates=0, hscb_group_count=1, hscb_terminal=terminal
        ),
        aicpu_lifecycle_records=[dict(sinks_observed_cycles=next_tick)],
    )
    change(raw)
    folder = root / "rank0" / f"run{run}"
    capture = folder / "recording_0/execution_0"
    capture.mkdir(parents=True)
    (capture / "chip_swimlane_records.json").write_text(json.dumps(raw), encoding="utf-8")
    (folder / "deps.json").write_text(
        json.dumps({"edges": [dict(pred=str(a), succ=str(b)) for a, b in edges]}), encoding="utf-8"
    )


def test_chain_statistics_and_timing_independent_order(tmp_path):
    case = "full_wave_mix_chain"
    _capture(tmp_path, case, 1)
    _capture(tmp_path, case, 2, shift=25)
    evidence = analyze(tmp_path, case, 1, 2)
    assert evidence["groups"] == 1
    assert (
        evidence["rounds"]
        == [
            dict(
                window_us=57,
                blank_us=15,
                critical_us=42,
                terminal=[dict(task_id=5, group=0, target=1, observed=1)],
                gaps_us=[3] * 5,
                hwts_waits=1,
                hscb_waits=0,
                prebound=0,
                proj_prebound=0,
                projection_counter_pairs=0,
            )
        ]
        * 2
    )
    assert analyze(tmp_path, case, 1, 1)["order"] == analyze(tmp_path, case, 2, 1)["order"]


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["aicore_tasks"].pop(),
        lambda r: r["calendar_task_events"]["records"].pop(),
        lambda r: r["calendar_task_events"].update(dropped=1),
        lambda r: r["calendar_task_events"].update(unmatched_deferred_updates=1),
        lambda r: r["calendar_task_events"]["hscb_terminal"][0].update(observed=0),
        lambda r: r["aicpu_lifecycle_records"].clear(),
        lambda r: r["metadata"].update(clock_freq_hz=0),
        lambda r: r["aicore_tasks"][0].__setitem__(3, 0),
    ],
)
def test_invalid_chain_rejected(tmp_path, change):
    _capture(tmp_path, "full_wave_mix_chain", change=change)
    with pytest.raises(ValueError):
        analyze(tmp_path, "full_wave_mix_chain", 0, 1)


def test_missing_round_rejected(tmp_path):
    with pytest.raises(ValueError):
        analyze(tmp_path, "full_wave_mix_chain", 0, 1)


def test_lowlat_overlapping_wait_routes(tmp_path):
    _capture(tmp_path, "lowlat")
    sample = analyze(tmp_path, "lowlat", 0, 1)["rounds"][0]
    assert len(sample["gaps_us"]) == 43
    assert sample["projection_counter_pairs"] == 43
    assert sample["hwts_waits"] >= 43
    assert sample["hscb_waits"] >= 43
    assert sample["proj_prebound"] == 860
    assert sample["prebound"] == 860
    assert 0 < sample["critical_us"] < sample["window_us"]
    assert 0 < sample["blank_us"] < sample["window_us"]
