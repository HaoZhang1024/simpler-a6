# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Field actions keep profiling, timing, and the cold Host diagnostic separate."""

import json
import shlex
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

support = Path(__file__).resolve().parents[2] / "support/a6_calendar"
sys.path[:0] = [str(support), str(Path(__file__).resolve().parent)]
try:
    import field_hscb as field
    from test_a6_hscb_limits import write_pass
finally:
    del sys.path[:2]


class FieldTest(TestCase):
    def test_chain_report_reads_old_captures_without_other_cases_or_ideal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "results" / field.limits.FULL_WAVE
            for name in ("l0", "l2"):
                folder = write_pass(out, name)
                feedback = folder.parent / "feedback.json"
                info = json.loads(feedback.read_bytes())
                info["build"].update(checkout_revision="current-checkout", runtime_receipt={"pto_isa_pin": "new-pin"})
                info["log_environment"] = {"ASCEND_GLOBAL_LOG_LEVEL": "2"}
                feedback.write_text(json.dumps(info), encoding="utf-8")
            path = field.report_chain(root)
            self.assertEqual(path.parent, out)
            text = path.read_text(encoding="utf-8")
            for label in ("current-checkout", "new-pin", "t0->t1", "t4->t5", "434/434"):
                self.assertIn(label, text)

    def test_chain_report_requires_only_l2(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "results" / field.limits.FULL_WAVE
            folder = write_pass(out, "l2")
            feedback = folder.parent / "feedback.json"
            info = json.loads(feedback.read_bytes())
            info["build"].update(checkout_revision="current-checkout", runtime_receipt={"pto_isa_pin": "new-pin"})
            feedback.write_text(json.dumps(info), encoding="utf-8")
            result = field.report_chain(root).read_text(encoding="utf-8")
            self.assertIn("L2 核窗口", result)
            self.assertIn("t4->t5", result)
            self.assertNotIn("AICore L0", result)

    def test_handoff_table_uses_instant_arguments_and_checks_exclusive_total(self):
        args = {
            "worker_id": 54,
            "from_task": 1,
            "from_block": 2,
            "to_task": 2,
            "to_block": 2,
            "handoff_us": 2.035,
            "phase_exclusive_us": {"Finish t1 [2]": 0.911, "Prepare t2 [2]": 1.118, "Wait t2 [2]": 0.006},
        }
        trace = {"traceEvents": [{"cat": "calendar_handoff", "ph": "i", "args": args}]}
        report = "\n".join(field.handoff_table(field.handoff_rows(trace, 3)))
        self.assertIn("| t1 → t2 | 1 | 2.035 / 2.035 / 2.035 | 0.911 | 1.118 | 0.006 | 0.000 |", report)
        self.assertIn("worker 54", report)
        args["phase_exclusive_us"]["Wait t2 [2]"] = 0.003
        with self.assertRaisesRegex(ValueError, "phase totals"):
            field.handoff_rows(trace, 3)

    def test_queue_collects_only_missing_passes_in_individual_allocations(self):
        root = Path("batch with space")
        build = {"case": {"case": "swa"}}
        evidence = {"build": build, "board": {"device": 3}}
        completed = {"l0": (root, evidence)}
        calls = []

        def queue(args, *, check):
            calls.append(args)
            if "--run" in args:
                command = shlex.split(args[-1])
                self.assertIn(str(root / "prepared/swa"), command)
                completed[command[command.index("--pass") + 1]] = root, evidence

        with (
            patch.object(field.shutil, "which", return_value="task-submit"),
            patch.object(field.subprocess, "run", side_effect=queue),
            patch.object(field.limits, "_read_prepared", return_value=build),
            patch.object(field.limits, "_completed_passes", return_value=completed),
            patch.object(field.limits, "analyze") as verify,
        ):
            self.assertEqual(field.collect(root, 3, ["swa"]), 0)
            verify.assert_called_once()
        self.assertEqual([c[1] for c in calls], ["--help", "--skill", "--device", "--device"])
        runs = [shlex.split(c[-1]) for c in calls[2:]]
        self.assertEqual(
            [c[c.index("--pass") + 1 :] for c in runs],
            [
                ["l2", "--warmup", "2", "--rounds", "5"],
                ["ideal", "--warmup", "0", "--rounds", "2"],
            ],
        )
        self.assertTrue(all(c[2] == "3" for c in calls[2:]))

    def test_direct_mode_checks_the_allocated_device_before_starting(self):
        with patch.object(field.shutil, "which", return_value=None), patch.dict(field.os.environ, {"TASK_DEVICE": "4"}):
            with self.assertRaisesRegex(ValueError, "TASK_DEVICE=0"):
                field.collect(Path("batch"), 0, ["swa"])

    def test_chain_l0_forwards_warning_and_submits_one_pass(self):
        root = Path("batch")
        case = field.limits.FULL_WAVE
        build = {"case": {"case": case}}
        completed = {}
        calls = []

        def queue(args, *, check):
            if "--run" not in args:
                return
            calls.append(args)
            completed["l0"] = (root, {"build": build, "board": {"device": 0}})

        with (
            patch.dict(field.os.environ, {"ASCEND_GLOBAL_LOG_LEVEL": "2"}, clear=True),
            patch.object(field.shutil, "which", return_value="task-submit"),
            patch.object(field.subprocess, "run", side_effect=queue),
            patch.object(field.limits, "_read_prepared", return_value=build),
            patch.object(field.limits, "_completed_passes", return_value=completed),
        ):
            self.assertEqual(field.collect(root, 0, [case], ("l0",)), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][3:5], ["--env", "ASCEND_GLOBAL_LOG_LEVEL"])
        self.assertEqual(shlex.split(calls[0][-1])[-6:], ["--pass", "l0", "--warmup", "1", "--rounds", "10"])
