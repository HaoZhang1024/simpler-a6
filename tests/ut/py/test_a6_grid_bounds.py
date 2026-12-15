# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the offline A6 grid constraints and independent schedule checks."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import grid_bounds as grid
    import hscb_limits as limits
    from model_cases import prepare as model_cases
    from test_a6_hscb_limits import write_pass
finally:
    del sys.path[:2]


def unit(task, block, worker, start, ticks, kind="aiv"):
    return grid.Member(task, block, worker, kind, start, start + ticks * 100, ticks)


def diamond():
    return {
        "order": [0, 1, 2, 3],
        "edges": [(0, 1), (0, 2), (1, 3), (2, 3)],
        "cap": {"aiv": 2},
        "sync": set(),
        "members": {
            0: [unit(0, 0, 0, 100, 3)],
            1: [unit(1, 0, 0, 500, 5)],
            2: [unit(2, 0, 1, 600, 7)],
            3: [unit(3, 0, 0, 1400, 2)],
        },
    }


def shared_workers(sync):
    return {
        "order": [0, 1],
        "edges": [],
        "cap": {"aiv": 2},
        "sync": {1} if sync else set(),
        "members": {
            0: [unit(0, 0, 0, 100, 100)],
            1: [unit(1, 0, 1, 10200, 10), unit(1, 1, 0, 10200, 10)],
        },
    }


def frozen_round(folder, name, allocation_ids):
    lock = model_cases.swa.read_json(model_cases.HERE / "sources.json")
    _, source_tasks, converted, _, _ = model_cases.expected_case(name, lock, folder / "bundle")
    # The archived source IDs are deliberately different from the runtime IDs.
    runtime = {source: 100 + i for i, source in enumerate(sorted(set(source_tasks) | set(allocation_ids)))}
    (folder / "source-task-map.txt").write_text(
        "".join(f"{source} {task}\n" for source, task in runtime.items()), encoding="utf-8"
    )
    stages, timings, graph = [], [], []
    for source, (blocks, kernels) in converted.items():
        task = runtime[source]
        graph.append({"task_id": str(task), "block_num": blocks, "kernel_ids": kernels})
        active = [lane for lane, kernel in enumerate(kernels) if kernel >= 0]
        if not active:
            continue
        stages.append({"source_task_id": source, "block_num": blocks, "kernel_ids": kernels, "sync_start": False})
        for block in range(blocks):
            start = task * 10_000 + 200 * (block // 54)
            for lane in active:
                worker = block % 54 + (54 if lane else 0)
                timings.append([worker, task, 0, start, start + 100, 0, block, blocks])
    raw = {
        "aicore_tasks": timings,
        "metadata": {"core_types": ["aic"] * 54 + ["aiv"] * 54, "clock_freq_hz": 1_000_000_000},
        "calendar_task_events": {"inline_completed_task_ids": [runtime[source] for source in allocation_ids]},
    }
    case = {
        "case": name,
        "source": {"tasks": len(source_tasks), "task_ids": list(source_tasks), "stages": stages},
    }
    path = folder / "recording_0/execution_1/chip_swimlane_records.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path, case, graph, runtime


FROZEN_ALLOCATIONS = {
    "swa": [10, 11, 13, 14, 15, 21, 23, 25, 28, 29, 31, 32],
    "c2a_full": [140, 141, 143, 144, 145, 152, 153, 161, 163, 164, 167, 170, 172, 175, 176, 178, 179],
    "c1a_reindex": [1576, 1577, 1579, 1580, 1581, 1590, 1591, 1592, 1593, 1595, 1598, 1600, 1603, 1604, 1606, 1607],
    "c1a_reuse": [1390, 1391, 1393, 1394, 1395, 1401, 1404, 1406, 1409, 1410, 1412, 1413],
}


def write_dependencies(folder, tasks, edges):
    payload = {
        "tasks": tasks,
        "edges": [{"pred": str(pred), "succ": str(succ), "source": kind} for pred, succ, kind in edges],
    }
    (folder / "deps.json").write_text(json.dumps(payload), encoding="utf-8")


class GridBoundsTest(unittest.TestCase):
    def test_fork_join_and_same_worker_handoffs_use_maximum_not_sum(self):
        problem = diamond()
        fixed = grid.fixed_worker_model(problem)
        self.assertEqual(fixed["ticks"], 32)
        self.assertEqual(fixed["schedule"][-1]["start"], 30)
        zero = grid.zero_gap_model(problem, grid.DIAMOND, 1)
        self.assertEqual((zero["lower_ticks"], zero["feasible_ticks"], zero["optimal"]), (12, 12, True))

    def test_shared_worker_common_start_joins_constraints_without_preemption(self):
        fixed = grid.fixed_worker_model(shared_workers(sync=True))
        self.assertEqual(fixed["ticks"], 120)
        self.assertEqual([row["start"] for row in fixed["schedule"][1:]], [110, 110])
        separate = grid.fixed_worker_model(shared_workers(sync=False))
        self.assertEqual([row["start"] for row in separate["schedule"][1:]], [0, 110])
        with self.assertRaisesRegex(ValueError, "common-start"):
            grid.verify_schedule(shared_workers(sync=True), separate["schedule"])

    def test_incompatible_fixed_worker_order_has_no_schedule(self):
        problem = shared_workers(sync=True)
        problem["members"][1] = [unit(1, 0, 1, 10200, 10), unit(1, 1, 1, 11300, 10)]
        with self.assertRaisesRegex(ValueError, "Cyclic scheduling constraints"):
            grid.fixed_worker_model(problem)

    def test_unverified_or_incomplete_schedule_is_refused(self):
        problem = diamond()
        rows = grid.zero_gap_model(problem, grid.DIAMOND, 1)["schedule"]
        with self.assertRaisesRegex(ValueError, "omits members"):
            grid.verify_schedule(problem, rows[:-1])
        wrong_order = [{**row, "start": 0, "end": row["end"] - row["start"]} for row in rows]
        with self.assertRaisesRegex(ValueError, "dependency ordering"):
            grid.verify_schedule(problem, wrong_order)
        with self.assertRaisesRegex(ValueError, "exceeds typed capacity"):
            grid.verify_schedule({**problem, "cap": {"aiv": 1}}, rows)

    def test_optional_solver_reports_fixed_only_without_pinned_library(self):
        with patch.object(grid, "_optional_solver", return_value=None):
            result = grid.zero_gap_model(shared_workers(sync=True), "engram", 1)
        self.assertEqual(
            result,
            {"status": "solver_unavailable", "required_ortools": "9.15.6755", "optimal": False},
        )

    @unittest.skipUnless(grid._optional_solver() is not None, "pinned OR-Tools is optional")
    def test_cp_sat_proves_distinct_sync_and_no_sync_optima(self):
        for sync, expected in ((True, 110), (False, 100)):
            with self.subTest(sync=sync):
                result = grid.zero_gap_model(shared_workers(sync), "engram", 3)
                self.assertEqual(
                    (result["lower_ticks"], result["feasible_ticks"], result["optimal"]), (expected, expected, True)
                )

    def test_l2_only_grid_keeps_missing_dependency_round_separate(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            rank = write_pass(output, "l2") / "rank0"
            for iteration in range(2, 11):
                path = rank / f"run{iteration}/deps.json"
                data = json.loads(path.read_text())
                data["tasks"] = [
                    {
                        "task_id": str(i),
                        "block_num": blocks,
                        "kernel_ids": [0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1],
                    }
                    for i, (blocks, roles) in enumerate(limits.STAGES)
                ]
                path.write_text(json.dumps(data), encoding="utf-8")
            result = limits.grid(output, 1)
        self.assertEqual(result["samples"][0]["zero_gap"]["status"], "unavailable")
        self.assertEqual(result["samples"][1]["zero_gap"]["lower_ticks"], 6)
        self.assertEqual(result["samples"][1]["fixed_worker_1us"]["ticks"], 56)
        self.assertNotIn("fixed_worker_1us_ticks_time_us", result)
        self.assertFalse(result["zero_gap_all_optimal"])

    def test_frozen_cases_preserve_real_edges_and_resolve_edge_only_allocations(self):
        for name, allocations in FROZEN_ALLOCATIONS.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temporary:
                folder = Path(temporary)
                path, case, graph, runtime = frozen_round(folder, name, allocations)
                allocation = allocations[0]
                first = min(case["source"]["task_ids"])
                last = max(case["source"]["task_ids"])
                real_edges = [(runtime[first], runtime[last], "tensormap")]
                if name == "c2a_full":
                    dummy = runtime[166]
                    real_edges.extend(((runtime[first], dummy, "explicit"), (dummy, runtime[last], "explicit")))
                write_dependencies(folder, graph, [*real_edges, (runtime[allocation], runtime[last], "creator")])
                problem = grid.read_problem(path, case)
                self.assertEqual(problem["inline_allocations"], {runtime[allocation]: allocation})
                self.assertEqual(problem["members"][runtime[allocation]], [])
                self.assertTrue({(pred, succ) for pred, succ, _ in real_edges} <= set(problem["edges"]))
                self.assertEqual(grid.fixed_worker_model(problem)["status"], "computed")
                if name == "c2a_full":
                    self.assertEqual(problem["members"][dummy], [])
                    self.assertNotIn(dummy, problem["inline_allocations"])

    def test_inline_allocation_has_no_device_handoff_but_dummy_keeps_it(self):
        problem = {
            "order": [0, 1],
            "edges": [(0, 1)],
            "cap": {"aiv": 1},
            "sync": set(),
            "members": {0: [], 1: [unit(1, 0, 0, 100, 2)]},
        }
        self.assertEqual(grid.fixed_worker_model(problem)["ticks"], 12)
        self.assertEqual(grid.fixed_worker_model({**problem, "inline_allocations": {0: 10}})["ticks"], 2)

    def test_unknown_source_id_and_invalid_allocation_edge_remain_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            path, case, graph, runtime = frozen_round(folder, "swa", FROZEN_ALLOCATIONS["swa"])
            for pred, succ, kind, unknown in (
                (999, runtime[12], "creator", 999),
                (runtime[8], runtime[10], "explicit", runtime[10]),
                (runtime[10], runtime[12], "tensormap", runtime[10]),
            ):
                with self.subTest(pred=pred, succ=succ, kind=kind):
                    write_dependencies(folder, graph, [(pred, succ, kind)])
                    result = grid.analyze_round(path, case, 1)
                    self.assertEqual(result["fixed_worker_1us"]["status"], "unavailable")
                    self.assertEqual(result["zero_gap"]["status"], "unavailable")
                    self.assertEqual(result["unattributed_dependencies"]["task_ids"], [str(unknown)])
                    self.assertEqual(result["unattributed_dependencies"]["incident_edges"][0]["source"], kind)

    def test_allocation_must_have_runtime_inline_completion_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            path, case, graph, runtime = frozen_round(folder, "swa", FROZEN_ALLOCATIONS["swa"])
            write_dependencies(folder, graph, [(runtime[10], runtime[12], "creator")])
            raw = json.loads(path.read_text())
            raw["calendar_task_events"]["inline_completed_task_ids"].remove(runtime[10])
            path.write_text(json.dumps(raw), encoding="utf-8")
            result = grid.analyze_round(path, case, 1)
        self.assertEqual(result["zero_gap"]["status"], "unavailable")
        self.assertEqual(result["unattributed_dependencies"]["task_ids"], [str(runtime[10])])

    def test_missing_source_map_keeps_a_diagnostic_for_edge_only_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            path, case, graph, runtime = frozen_round(folder, "swa", FROZEN_ALLOCATIONS["swa"])
            write_dependencies(folder, graph, [(runtime[10], runtime[12], "explicit")])
            (folder / "source-task-map.txt").unlink()
            result = grid.analyze_round(path, case, 1)
        self.assertEqual(result["zero_gap"]["status"], "unavailable")
        self.assertEqual(result["unattributed_dependencies"]["task_ids"], [str(runtime[10])])
        self.assertEqual(result["unattributed_dependencies"]["incident_edges"][0]["source"], "explicit")


if __name__ == "__main__":
    unittest.main()
