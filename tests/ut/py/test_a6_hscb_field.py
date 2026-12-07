# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Field actions keep profiling, timing, and the cold Host diagnostic separate."""

import shlex
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

support = Path(__file__).resolve().parents[2] / "support/a6_calendar"
sys.path.insert(0, str(support))
try:
    import field_hscb as field
finally:
    sys.path.pop(0)


class FieldTest(TestCase):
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
