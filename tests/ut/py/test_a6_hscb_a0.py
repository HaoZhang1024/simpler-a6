# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the A6 paired measurement gates without opening a device."""

import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from itertools import accumulate
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "support/a6_calendar"))
try:
    import compare_hscb_a0 as comparison
    from run_full_wave import AICORE_WALL, DEVICE_WALL
finally:
    sys.path.pop(0)


def trace(arm, *, moved=False, peer=False, terminal=434):
    workers = []
    events = []
    for task, (blocks, roles) in enumerate(comparison.STAGES):
        for block in range(blocks):
            for role in roles:
                core = block + (54 if role == "aiv" else 0) + int(moved and task == 4)
                start = (task + 1) * 1000 + block
                workers.append([core, task, len(workers), start, start + 100, 0, 7, block, blocks])
                events.append({"run_epoch": 7, "task_id": task, "kind": "kernel_end", "cycles": start + 100})
    section = {"records": events, "dropped": 0, "unmatched_deferred_updates": 0}
    if peer and arm == "A0":
        events.append({"run_epoch": 7, "task_id": 3, "kind": "peer_dmb_published", "cycles": 4200})
    if arm == "B":
        for task, threshold in enumerate(accumulate(comparison.MEMBERS[:-1]), 1):
            events.append(
                {"run_epoch": 7, "task_id": task, "kind": "hscb_wait_satisfied", "group": 0, "threshold": threshold}
            )
        section.update(
            hscb_group_count=1, hscb_terminal=[{"task_id": 5, "group": 0, "target": 434, "observed": terminal}]
        )
    return {
        "chip_swimlane_level": 2,
        "metadata": {
            "runtime": "host_build_graph",
            "platform": "a6",
            "scheduler_model": "calendar",
            "core_types": ["aic"] * 54 + ["aiv"] * 54,
            "clock_freq_hz": 1_000_000_000,
        },
        "aicore_tasks": workers,
        "calendar_task_events": section,
        "aicpu_lifecycle_records": [{"sinks_observed_cycles": 9000}],
    }


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def batch(self, *, moved=False, peer=False, terminal=434, bind=True):
        package = self.root / "B"
        a0 = self.root / "A0"
        report = {"runs": []}
        motions = []

        def run(runner, bundle, libs, runtime, device, folder, *, level, warmup, rounds):
            self.assertEqual((runner, bundle), (package / "bin/native-runner", package / "bundle"))
            self.assertEqual((runtime, device), ("host_build_graph", 0))
            arm = "A0" if libs.is_relative_to(a0) else "B"
            motions.append((arm, level, warmup, rounds))
            rank = folder / "rank0"
            (rank / "host").mkdir(parents=True)
            if level == 2:
                formal = rank / "run1"
                formal.mkdir()
                payload = trace(arm, moved=moved and arm == "B", peer=peer, terminal=terminal)
                (formal / "chip_swimlane_records.json").write_text(json.dumps(payload), encoding="utf-8")
            notes = []
            if arm == "A0" and bind:
                notes.append("A6 calendar: CntNotify bind add_offset=0x20 slots=6 expected=6")
            if level == 0:
                delta = -1000 if arm == "B" else 0
                notes.extend(
                    f"[STRACE] v=1 pid=123 tid=1 inv={i + 1} hid=ab depth=2 name={name} ts=0 dur={duration}"
                    for i in range(warmup + rounds)
                    for name, duration in ((AICORE_WALL, 21000 + delta), (DEVICE_WALL, 99000 + delta))
                )
            (rank / "host/host.123.log").write_text("\n".join(notes), encoding="utf-8")
            return {"passed": True, "numerical_validation": True}

        with (
            patch.object(comparison, "run_native", side_effect=run),
            patch.object(comparison, "device_lock", side_effect=nullcontext),
            patch.object(comparison, "identify_board", return_value={"device": 0, "aic": 54, "aiv": 54}),
        ):
            if moved or peer or terminal != 434 or not bind:
                with self.assertRaises(ValueError):
                    comparison.compare(package, a0, self.root, report, lambda: None)
            else:
                comparison.compare(package, a0, self.root, report, lambda: None)
        return report, motions

    def test_formal_l2_then_abba(self):
        report, motions = self.batch()
        self.assertEqual(motions[:2], [("A0", 2, 1, 1), ("B", 2, 1, 1)])
        self.assertEqual(motions[2:], [(arm, 0, 1, 5) for arm in ("A0", "B", "B", "A0")])
        self.assertTrue(report["same_observed_l2_layout"])
        self.assertEqual(report["B_minus_A0_us"]["aicore_us"], {"mean": -1, "median": -1})
        self.assertEqual(report["L2_B_minus_A0_gaps_us"], {f"t{i}->t{i + 1}": 0 for i in range(5)})
        self.assertEqual(sum(report["runs"][0]["capture"]["members"]), 434)
        self.assertEqual(report["runs"][1]["capture"]["waits"][3], (4, 0, 324))

    def test_incomplete_or_unpaired_runs_stop_before_l0(self):
        for options, count in (({"peer": True}, 1), ({"bind": False}, 1), ({"moved": True}, 2), ({"terminal": 433}, 2)):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as temp:
                self.root = Path(temp).resolve()
                _, motions = self.batch(**options)
                self.assertEqual(len(motions), count)
                self.assertTrue(all(level == 2 for _, level, _, _ in motions))

    def test_prepare_only_and_failure_are_reported(self):
        pyz = self.root / "package.pyz"
        pyz.touch()
        with (
            patch.object(comparison, "prepare", return_value={"host_arch": "x86_64"}),
            patch.object(comparison, "compare") as run,
        ):
            output = self.root / "checked"
            self.assertEqual(comparison.main([str(pyz), "--output", str(output), "--prepare-only"]), 0)
            run.assert_not_called()
            self.assertEqual(comparison.read_json(output / "feedback.json")["status"], "prepared")
        with patch.object(comparison, "prepare", side_effect=ValueError("invalid receipt")):
            output = self.root / "failed"
            self.assertEqual(comparison.main([str(pyz), "--output", str(output)]), 1)
            self.assertEqual(comparison.read_json(output / "feedback.json")["error"], "invalid receipt")

    def test_only_missing_a0_builds_in_an_isolated_root(self):
        roots = []

        def verify(repo, root, backend):
            self.assertEqual((repo, backend), (self.root, "cntnotify"))
            return json.loads((root / "a6-runtime.json").read_text())

        def build(root):
            roots.append(root)
            (root / "a6-runtime.json").write_text('{"backend":"cntnotify"}')

        with (
            patch.object(comparison, "REPO", self.root),
            patch.object(comparison, "verify_host_elf"),
            patch.object(comparison, "native_host_arch", return_value="x86_64"),
        ):
            first, _ = comparison.select_a0(None, verified_build=verify, build_a0=build)
            second, _ = comparison.select_a0(None, verified_build=verify, build_a0=build)
            self.assertEqual(first, second)
            self.assertEqual(first.parent, self.root / "build/a6-a0-compare")
            self.assertFalse((self.root / "build/a6-runtime.json").exists())
            with tempfile.TemporaryDirectory() as temp:
                external = Path(temp).resolve()
                (external / "a6-runtime.json").write_text('{"backend":"cntnotify"}')
                self.assertEqual(comparison.select_a0(external, verified_build=verify, build_a0=build)[0], external)
            self.assertEqual(roots, [first])


if __name__ == "__main__":
    unittest.main()
