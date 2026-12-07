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


if __name__ == "__main__":
    unittest.main()
