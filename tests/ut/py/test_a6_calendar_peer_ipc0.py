# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Tests for distinguishing an actual V-to-C return hint from SRAM polling."""

import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[2] / "support/a6_calendar/peer_ipc0.py"
module = runpy.run_path(str(MODULE))
inspect_trace = module["inspect_trace"]


def event(kind, task, worker, cycles, **fields):
    return dict(kind=kind, task_id=task, worker_id=worker, cycles=cycles, run_epoch=3, block_index=0, **fields)


class PeerEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.events = [
            event("kernel_end", 1, 0, 20), event("kernel_end", 2, 1, 30), event("kernel_end", 3, 2, 60),
            event("completion_issue", 2, 1, 31, contribution=1),
            event("peer_dmb_write_begin", 2, 1, 34, target_worker=2, token=44),
            event("peer_dmb_published", 2, 1, 38, target_worker=2, token=44),
            event("peer_dmb_mov_changed", 3, 2, 36, token=44),
            event("peer_dmb_observed", 3, 2, 40, token=44, ready_inputs=2),
        ]
        self.raw = {"chip_swimlane_level": 2, "metadata": {"scheduler_model": "calendar",
                    "core_types": ["aiv", "aiv", "aic"]},
                    "calendar_task_events": {"dropped": 0, "records": self.events}}
        self.events.insert(0, event("kernel_end", 0, 2, 5))

    def inspect(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chip_swimlane_records.json"
            path.write_text(json.dumps(self.raw))
            return inspect_trace(path)

    def test_receive_can_precede_the_senders_post_store_timestamp(self):
        result = self.inspect()
        self.assertEqual(result["status"], "matched_peer_change")
        self.assertEqual(result["samples"][0]["completion_issue"], [31])
        self.assertEqual(result["samples"][0]["ready_inputs"], [2])

    def test_polling_is_not_a_notification(self):
        del self.events[5:]
        self.assertEqual(self.inspect()["status"], "no_peer_events")

    def test_wrong_worker_token_or_epoch_never_proves_delivery(self):
        for overrides in ({"token": 100}, {"worker_id": 1}, {"run_epoch": 5}, {"cycles": 33}):
            with self.subTest(overrides=overrides), patch.dict(self.events[7], overrides):
                self.assertNotEqual(self.inspect()["status"], "matched_peer_change")

    def test_reused_token_or_missing_publication_is_inconclusive(self):
        self.events.append(event("peer_dmb_published", 9, 0, 35, target_worker=2, token=44))
        self.assertEqual(self.inspect()["status"], "unpaired_events")
        del self.events[-1], self.events[6]
        self.assertEqual(self.inspect()["status"], "unpaired_events")

    def test_truncated_or_non_l2_capture(self):
        with patch.dict(self.raw["calendar_task_events"], dropped=1):
            self.assertEqual(self.inspect()["status"], "trace_incomplete")
        with patch.dict(self.raw, chip_swimlane_level=1):
            self.assertEqual(self.inspect()["status"], "trace_incomplete")
        with patch.dict(self.raw["metadata"], platform="a5"):
            self.assertEqual(self.inspect()["status"], "platform_mismatch")

    @unittest.skipIf(os.name == "nt", "A6 native runner uses Linux directory links")
    def test_field_variant_directory_works_with_an_existing_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cnt = base / "onboard/host_build_graph"
            hscb = cnt.with_name("host_build_graph-hscb")
            dispatcher = base / "dispatcher/libsimpler_aicpu_dispatcher.so"
            dispatcher.parent.mkdir()
            dispatcher.write_bytes(b"dispatcher")
            for folder in (cnt, hscb):
                folder.mkdir(parents=True)
                for name in ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o"):
                    (folder / name).write_bytes(folder.name.encode())
            (base / "callable.bin").touch()
            runner = base / "native-runner"
            runner.touch()
            hashes = module["image_hashes"](runner, base, hscb, "host_build_graph")
            self.assertEqual(hashes["libhost_runtime.so"], module["fingerprint"](hscb / "libhost_runtime.so"))
            with module["_runner_libraries"](hscb, "host_build_graph", base) as root:
                self.assertTrue((root / "host_build_graph/libhost_runtime.so").samefile(hscb / "libhost_runtime.so"))
                self.assertTrue((root.parent / "dispatcher" / dispatcher.name).samefile(dispatcher))
            self.assertFalse(root.exists())
            self.assertEqual((cnt / "libhost_runtime.so").read_bytes(), b"host_build_graph")
            self.assertTrue(hscb.is_dir())

    def test_live_runner_arguments_and_checked_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = SimpleNamespace(identify=root / "identify", runner=root / "runner", bundle=root / "bundle",
                                   libraries=root / "onboard", runtime="percounter", output=root / "output")
            (args.bundle / "reference").mkdir(parents=True)
            (args.bundle / "case.json").write_text('{"case":"mpmd_diamond","variant":"b_last"}')
            (args.bundle / "snapshot.txt").write_text("analytical")
            for path in (args.identify, args.runner, args.bundle / "callable.bin",
                         *(args.libraries / args.runtime / n for n in
                           ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o")),
                         root / "dispatcher/libsimpler_aicpu_dispatcher.so"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()

            def launch(command, **kwargs):
                if command[0] == args.identify:
                    self.assertEqual(command[1:], ["7", "--identify"])
                    return subprocess.CompletedProcess(command, 0, '{"device":7,"passed":true,"soc":"Ascend960DT"}', "")
                self.assertEqual(command[3:5], ["7", "0"])
                self.assertEqual(command[7:], ["2", "0", "1", "--runtime=percounter"])
                rank = command[6]
                (rank / "result.json").write_text(json.dumps(dict(passed=True, numerical_validation=True,
                                                                  runtime="percounter", device=7)))
                (rank / "chip_swimlane_records.json").write_text(json.dumps(self.raw))
                kwargs["stdout"].write("run=0 scheduler_mode=5 profiling=2 warmup=0\n")
                return subprocess.CompletedProcess(command, 0)

            feedback = {}
            with patch.dict(os.environ, TASK_DEVICE="7"), patch.object(subprocess, "run", side_effect=launch):
                result = module["run"](args, feedback)
            self.assertEqual(result[0]["status"], "matched_peer_change")
            self.assertEqual(len(feedback["images"]), 6)


if __name__ == "__main__":
    unittest.main()
