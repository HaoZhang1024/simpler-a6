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
audit_trace = module["audit_trace"]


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

    def test_only_a_checked_threshold_counts_as_ready(self):
        base = dict(kind="peer_dmb_observed", task_id=3, worker_id=2, block_index=0,
                    run_epoch=3, cycles=40, token=44)
        for fields in ({"ready_inputs": 1}, {"count": 0}, {"count": 288},
                       {"count": 288, "join_threshold": 324}):
            with self.subTest(fields=fields), patch.dict(self.events[-1], {**base, **fields}, clear=True):
                result = self.inspect()
                self.assertEqual(result["paired_count"], 1)
                self.assertEqual(result["ordered_ready_pairs"], 0)
                expected_counts = [fields["count"]] if "count" in fields else []
                self.assertEqual(result["samples"][0]["raw_done_counts"], expected_counts)
        with patch.dict(self.events[-1], {**base, "count": 324, "join_threshold": 324}, clear=True):
            self.assertEqual(self.inspect()["ordered_ready_pairs"], 1)
        with patch.dict(self.events[4], cycles=34):
            self.assertEqual(self.inspect()["ordered_ready_pairs"], 0)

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

    def test_raw_audit_tracks_order_and_rejection(self):
        self.raw["metadata"]["platform"] = "a6"
        result = audit_trace(Path("raw.json"), raw=self.raw)
        edge = result["edges"][0]
        self.assertEqual(result["status"], "observed_peer_handoff")
        self.assertEqual(edge["same_target_rechecks"], 1)
        self.assertEqual(edge["a6_credit_ordered_rechecks"], 1)
        with patch.dict(self.raw["calendar_task_events"], dropped=1):
            self.assertEqual(audit_trace(Path("raw.json"), raw=self.raw)["status"], "dropped_events")
        with patch.dict(self.events[-1], run_epoch=4):
            self.assertEqual(audit_trace(Path("raw.json"), raw=self.raw)["status"], "mixed_epochs")
        with patch.dict(self.events[-1], block_index=1):
            edge = audit_trace(Path("raw.json"), raw=self.raw)["edges"][0]
        self.assertEqual(edge["same_target_rechecks"], 0)
        self.assertEqual(edge["limitations"]["missing_same_target_recheck"], 1)

    def test_perfetto_handoff_without_a_write_begin_is_observational(self):
        # The source's DONE-issue sample comes after the publication sample.
        # 'count' is the reread value and carries no threshold.
        del self.events[5]
        self.events[4]["cycles"] = 39
        self.events[5]["transport"] = "MTE3"
        self.events[-1]["count"] = self.events[-1].pop("ready_inputs") * 144
        raw = {"traceEvents": [
            {"ph": "i", "ts": e["cycles"], "args": {**e, "role": "C" if e["worker_id"] == 2 else "V0"}}
            for e in self.events
        ]}
        result = audit_trace(Path("scheduler.json"), raw=raw)
        edge = result["edges"][0]
        sample = edge["samples"][0]
        self.assertEqual(result["evidence_scope"], "observational")
        self.assertEqual(result["status"], "observed_peer_handoff")
        self.assertEqual(sample["transport"], "MTE3")
        self.assertEqual(sample["rechecks"], [{"cycles": 40, "raw_done_count": 288}])
        self.assertEqual(edge["limitations"]["missing_write_begin"], 1)
        self.assertFalse(sample["credit_before_write_proven"])
        self.assertFalse(sample["recheck_ready"])
        self.assertEqual(edge["a6_credit_ordered_rechecks"], 0)

        worker = {"traceEvents": [{"ph": "X", "ts": 1, "dur": 3, "args": {"task": 2}}]}
        self.assertEqual(audit_trace(Path("worker-view.json"), raw=worker)["status"], "insufficient")

    def test_duplicate_token_and_ambiguous_target_do_not_match(self):
        path = Path("raw.json")
        self.events.append(dict(self.events[6]))
        edge = audit_trace(path, raw=self.raw)["edges"][0]
        self.assertEqual(edge["limitations"]["duplicate_token_at_destination"], 1)
        self.assertEqual(edge["same_target_rechecks"], 0)
        self.events.pop()
        del self.events[6]["target_worker"]
        edge = audit_trace(path, raw=self.raw)["edges"][0]
        self.assertEqual(edge["limitations"]["ambiguous_target"], 1)
        self.assertEqual(edge["same_target_rechecks"], 0)

    def test_batch_and_periodic_polls_do_not_match_a_v_to_v_notification(self):
        self.events[:] = [
            event("peer_dmb_batch_issued", 1, 0, 21, transport="MTE3", sequence=44),
            event("peer_dmb_periodic_ready", 2, 1, 35, ready_inputs=1),
        ]
        report = audit_trace(Path("raw.json"), case="six-stage", raw=self.raw)
        edge = report["edges"][1]
        self.assertEqual(report["status"], "inconclusive_peer_events")
        self.assertEqual(edge["direction"], "aiv->aiv")
        self.assertEqual(edge["batch_issue_transports"], {"MTE3": 1})
        self.assertEqual(edge["same_target_rechecks"], 0)

    def test_retained_directory_keeps_captures_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "run1").mkdir()
            (root / "run1/raw.json").write_text(json.dumps(self.raw))
            (root / "worker-view.json").write_text('{"traceEvents":[{"ph":"X","args":{"task":3}}]}')
            (root / "feedback.json").write_text('{"status":"completed"}')
            traces = module["audit_archive"](root, case="diamond")
        self.assertEqual([trace["file"] for trace in traces], ["run1/raw.json", "worker-view.json"])
        self.assertEqual([trace["status"] for trace in traces], ["observed_peer_handoff", "insufficient"])

    def test_v_to_v_same_worker_cannot_prove_peer_delivery(self):
        self.events[:] = [
            event("peer_dmb_published", 1, 0, 20, target_worker=0, token=44),
            event("peer_dmb_mov_changed", 2, 0, 30, token=44),
            event("peer_dmb_observed", 2, 0, 40, token=44, ready_inputs=1),
        ]
        report = audit_trace(Path("raw.json"), case="six-stage", raw=self.raw)
        edge = report["edges"][1]
        self.assertEqual(report["status"], "inconclusive_peer_events")
        self.assertEqual(edge["matched_publications"], 0)
        self.assertEqual(edge["limitations"]["same_worker"], 1)

    def test_receive_before_write_begin_cannot_match_a_peer_publication(self):
        with patch.dict(self.events[5], cycles=37):
            edge = audit_trace(Path("raw.json"), raw=self.raw)["edges"][0]
        self.assertEqual(edge["same_target_rechecks"], 0)
        self.assertEqual(edge["limitations"]["inconsistent_write_begin"], 1)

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
