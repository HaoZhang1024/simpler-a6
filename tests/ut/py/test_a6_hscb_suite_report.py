# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check partial reports and compact proof summaries without a device or solver."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "support/a6_calendar"))
try:
    import hscb_suite_report as suite
    import run_suite
finally:
    del sys.path[0]

CHAIN = suite.limits.FULL_WAVE


def feedback(root, case, name, status="completed", **extras):
    path = root / case / name / "attempt-1/feedback.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "pass": name,
                "status": status,
                "host": "a6-test",
                "board": {"passed": True, "soc": "Ascend960", "device": 0, "aic": 54, "aiv": 54},
                "build": {"case": {"case": case}},
                **extras,
            }
        ),
        encoding="utf-8",
    )
    return path


def stats(mean, p50=None):
    return {"mean": mean, "median": mean if p50 is None else p50}


def timing_result(folder):
    case = folder.name
    measured = {"aicore_us": stats(10, 9), "device_us": stats(150, 140)}
    winner = {"variant": "backfill", "iteration": 2, "plan": "0000000000000001", "us": 4.25}
    outer = {"kind": "outer", "zero_gap": winner, "one_us_gap": {**winner, "us": 8.0, "variant": "submission"}}
    expected = {
        "case": {"case": case},
        "L0_actual": {"host_timing_us": measured, "samples": [{"raw_sample_marker": 1}]},
        "L2_profiled": {"host_timing_us": measured, "kernel_timing_us": {"kernel_window": stats(11)}},
        "host_ideal": {"status": "verified", "by_key": {"calendar-1": outer}, "iterations": ["raw_model_marker"]},
    }
    if case == "c2a_full":
        expected["host_ideal"]["by_key"]["calendar-2"] = {**outer, "kind": "body"}
    else:
        expected["L0_mean_actual_vs_host_ideal"] = {"one_us_gap": {"signed_percent_of_model": 25}}
    l2 = expected["L2_profiled"]
    terminal = [{"task_id": 5, "group": 0, "target": 434, "observed": 434}]
    proof = {"aicpu_observed_sink": True}
    if case == CHAIN:
        proof.update(waits=[[i, 0, n] for i, n in enumerate((54, 162, 216, 324, 326), 1)], terminal=terminal)
        l2["kernel_timing_us"].update(
            model_0us=stats(4),
            model_1us=stats(9),
            quantization_remainder=stats(0.2),
            within_stage_skew=stats(4),
            sum_stage_spans=stats(8.2),
            sum_gaps=stats(2.8),
        )
        l2["handoff_timing_us"] = {
            f"t{i}->t{i + 1}": {
                "gap_us": stats(0.5),
                "finish_to_start_first_us": stats(0.4),
                "finish_to_start_p50_us": stats(0.5),
                "finish_to_start_p95_us": stats(0.6),
            }
            for i in range(5)
        }
    else:
        proof.update(hscb_group_count=2, hscb_waits=[[1, 1, 10]], hscb_terminal=terminal)
    l2["samples"] = [{"proof": proof}]
    return expected


def grid_result(folder, seconds):
    upper = 43 if folder.name == "swa" else 40
    optimal = upper == 40
    return {
        "case": folder.name,
        "quantum_ns": 100,
        "samples": [
            {
                "zero_gap": {
                    "status": "OPTIMAL" if optimal else "FEASIBLE",
                    "lower_ticks": 40,
                    "feasible_ticks": upper,
                    "optimal": optimal,
                    "schedule": ["raw_schedule_marker"],
                },
                "fixed_worker_1us": {"status": "computed", "ticks": 80},
            }
        ],
        "fixed_worker_1us_ticks_time_us": stats(8),
        "zero_gap_lower_ticks_time_us": stats(4),
        "zero_gap_feasible_ticks_time_us": stats(upper / 10),
        "L0_signed_percent_of_mean_fixed_worker_1us": 25,
        "solver_seconds": seconds,
    }


class HscbSuiteReportTest(unittest.TestCase):
    def test_stop_at_first_failed_chain_launch(self):
        with (
            patch.object(run_suite, "verify_build", return_value=("rev", "package")),
            patch.object(run_suite.field, "select_queue", return_value=None),
            patch.object(suite.limits, "_read_prepared", side_effect=lambda path: {"case": {"case": path.name}}),
            patch.object(suite.limits, "_completed_passes", return_value={}),
            patch.object(run_suite.field, "submit", side_effect=RuntimeError("device timeout")) as submit,
            patch.object(run_suite, "collect_lowlat") as lowlat,
        ):
            self.assertEqual(run_suite.collect(Path("batch"), 0), 1)
            submit.assert_called_once()
            command = submit.call_args.args[2]
            self.assertIn(str(Path("batch/prepared") / CHAIN), command)
            self.assertEqual(command[command.index("--pass") + 1], "l0")
            lowlat.assert_not_called()

    def test_one_batch_report_checks_packages_and_keeps_lowlat_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "results"
            for case in suite.CASES:
                for name in suite.limits.PASSES:
                    feedback(results, case, name)
            self.assertCountEqual(suite.CASES, run_suite.field.CASES)
            for name, (_, rounds) in run_suite.lowlat.PASSES.items():
                folder = root / "lowlat" / name
                folder.mkdir(parents=True)
                receipt = dict(
                    passed=True,
                    action=name,
                    pgo=False,
                    revision="r",
                    package="p",
                    warmup=run_suite.lowlat.WARMUP[name],
                    rounds=rounds,
                    checks=[{}] * rounds,
                    board=dict(soc="Ascend960", device=0),
                )
                (folder / "feedback.json").write_text(json.dumps(receipt))
            with (
                patch.object(run_suite, "verify_build", return_value=("r", "p")),
                patch.object(suite.limits, "_read_prepared", side_effect=lambda p: {"case": {"case": p.name}}),
                patch.object(suite.limits, "analyze", side_effect=timing_result),
                patch.object(suite.limits, "grid", side_effect=grid_result),
                patch.object(run_suite.lowlat, "summary", return_value="Lowlat ok"),
            ):
                self.assertEqual(run_suite.report(root, 1), 0)
                result = (root / "feedback.md").read_text(encoding="utf-8")
                self.assertIn("t3->t4 0.500", result)
                self.assertIn("Lowlat ok", result)
                for case in suite.CASES:
                    self.assertIn(f"| {case} |", result)
                receipt["package"] = "different"
                (folder / "feedback.json").write_text(json.dumps(receipt))
                self.assertEqual(run_suite.report(root, 1), 1)
                self.assertNotIn("Lowlat ok", (root / "feedback.md").read_text(encoding="utf-8"))

    def test_completed_l2_without_hscb_waits_keeps_l0_outside_completion(self):
        def samples(folder, result_root, name, info):
            if name == "l2":
                raise ValueError("no corroborated HSCB wait route")
            return {"samples": [{"aicore_us": 12.0, "device_us": 140.0}]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feedback(root, "swa", "l0")
            feedback(root, "swa", "l2")
            with patch.object(suite.limits, "_level_samples", side_effect=samples):
                case = suite.summarize_case(root, "swa", 0.25)
            self.assertEqual(case["status"], "incomplete")
            self.assertEqual(case["passes"]["l2"]["status"], "completed")
            self.assertEqual(case["hscb_proof_status"], "failed")
            self.assertEqual(case["l0_us"]["device_us"], stats(140))
            self.assertIn("no corroborated HSCB wait route", case["analysis"]["pass_errors"]["l2"])

    def test_failed_chain_pass_preserves_feedback_and_l0(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feedback(root, CHAIN, "l0")
            failed = feedback(root, CHAIN, "l2", "failed", error=f"{root}: incomplete calendar capture")
            original = failed.read_bytes()
            with (
                patch.object(
                    suite.limits, "_level_samples", return_value={"samples": [{"aicore_us": 8.1, "device_us": 120}]}
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(suite.main([directory]), 1)
            data = json.loads((root / "summary.json").read_text(encoding="utf-8"))
            text = (root / "summary.md").read_text(encoding="utf-8")
            self.assertEqual(data["status"], "incomplete")
            case = next(case for case in data["cases"] if case["case"] == CHAIN)
            self.assertEqual(case["passes"]["l2"]["status"], "failed")
            self.assertEqual(case["hscb_proof_status"], "failed")
            self.assertEqual(case["l0_us"]["aicore_us"], stats(8.1))
            self.assertIsNone(case["l2_kernel_window_us"])
            self.assertIn("L0 numeric and timing only", text)
            self.assertIn("incomplete calendar capture", text)
            self.assertIn(f"{CHAIN}/l2/attempt-1/feedback.json", text)
            self.assertNotIn(str(root), text)
            self.assertEqual(failed.read_bytes(), original)
            self.assertFalse((root / "swa").exists())

    def test_full_suite_keeps_large_details_and_labels_partial_optimality(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for case in suite.CASES:
                for name in suite.limits.PASSES:
                    feedback(root, case, name)
            with (
                patch.object(suite.limits, "analyze", side_effect=timing_result) as analysis,
                patch.object(suite.limits, "grid", side_effect=grid_result) as grid,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(suite.main([directory, "--solver-seconds", "0.25"]), 0)
            self.assertEqual(analysis.call_count, 7)
            self.assertEqual(grid.call_count, 7)
            table = (root / "a6-calendar-table.md").read_text(encoding="utf-8")
            rows = [line.split("|")[1:-1] for line in table.splitlines() if line.startswith("|")][2:]
            self.assertEqual([r[0].strip() for r in rows], list(suite.CASES))
            self.assertTrue(all(len(r) == 5 for r in rows))
            self.assertIn("可执行上界", table)
            self.assertTrue(all(call.args[1] == 0.25 for call in grid.call_args_list))
            summary = (root / "summary.json").read_text(encoding="utf-8")
            details = json.loads(summary)
            swa, c2a = details["cases"][:2]
            self.assertEqual(swa["grid"]["status"], "bounded")
            self.assertEqual(swa["grid"]["zero_optimal_rounds"], 0)
            self.assertEqual(swa["grid"]["zero_feasible"], stats(4.3))
            self.assertEqual(set(c2a["host"]["keys"]), {"calendar-1", "calendar-2"})
            self.assertIsNone(c2a["host"]["l0_mean_comparison"])
            self.assertNotIn("raw_", summary)
            self.assertIn("raw_model_marker", (root / "swa/analysis.json").read_text())
            self.assertIn("raw_schedule_marker", (root / "swa/grid.json").read_text())
            text = (root / "summary.md").read_text(encoding="utf-8")
            self.assertIn("7/7 cases complete", text)
            self.assertIn("4.000–4.300", text)
            self.assertIn("target→observed", text)
            self.assertIn("434→434", text)
            self.assertIn("t5/g0=326", text)
            for i in range(5):
                self.assertIn(f"| t{i}->t{i + 1} |", text)

    def test_unresolved_endpoint_feedback_identifies_real_round_and_edge(self):
        detail = grid_result(Path("swa"), 3)
        detail["samples"][0].update(
            run=2,
            unattributed_dependencies={
                "task_id_count": 1,
                "task_ids": ["401"],
                "incident_edge_count": 1,
                "incident_edges": [{"pred": "401", "succ": "402", "source": "creator"}],
            },
        )
        row = {"case": "swa", "grid": suite.summarize_grid(detail)}
        self.assertIn(
            "swa run 2: 1 unresolved task IDs, 1 incident edges. Sample: 401→402 (creator).",
            suite.grid_lines([row])[-1],
        )

    def test_solver_unavailable_keeps_the_fixed_model(self):
        detail = grid_result(Path("swa"), 3)
        detail.pop("zero_gap_lower_ticks_time_us")
        detail.pop("zero_gap_feasible_ticks_time_us")
        detail["samples"][0]["zero_gap"] = {"status": "solver_unavailable", "optimal": False}
        result = suite.summarize_grid(detail)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["fixed_1us"], stats(8))
        self.assertEqual(result["zero_statuses"], {"solver_unavailable": 1})
        self.assertIsNone(result["zero_lower"])


if __name__ == "__main__":
    unittest.main()
