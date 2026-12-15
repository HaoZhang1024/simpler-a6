# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the one-card HSCB batch with deterministic native-runner outputs."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

support = Path(__file__).resolve().parents[2] / "support/a6_calendar"
sys.path.insert(0, str(support))
try:
    import hscb_pair as pair
    import hscb_smoke as smoke
finally:
    sys.path.pop(0)


def trace(runtime="percounter", *, peer=True, hscb=True):
    cores = ["aic"] * 54 + ["aiv"] * 54
    rows = []
    for t, (blocks, roles) in enumerate(pair.STAGES):
        for b in range(blocks):
            for role in roles:
                c = b + (54 if role == "aiv" else 0)
                start = 1000 * (t + 1) + b
                rows.append([c, t, 0, start, start + 100, 0, b, blocks])
    common = {"run_epoch": 7, "token": 51, "block_index": 0}
    events = []
    if runtime == "percounter" and peer:
        sender = dict(common, task_id=3, worker_id=54, target_worker=0)
        receiver = dict(common, task_id=4, worker_id=0)
        events = [dict(sender, kind="completion_issue", cycles=4110, contribution=1),
                  dict(sender, kind="peer_dmb_write_begin", cycles=4120),
                  dict(sender, kind="peer_dmb_published", cycles=4124),
                  dict(receiver, kind="peer_dmb_mov_changed", cycles=4125),
                  dict(receiver, kind="peer_dmb_observed", cycles=4860, ready_inputs=1)]
    if runtime == "percounter_hscb" and hscb:
        events = [dict(common, task_id=task, worker_id=0, kind="hscb_wait_satisfied",
                       cycles=1000 * (task + 1) - 10, group=0, threshold=threshold)
                  for task, threshold in enumerate((54, 162, 216, 324, 326), 1)]
    return {"chip_swimlane_level": 2, "metadata": {"runtime": runtime, "clock_freq_hz": 100000000, "core_types": cores},
            "aicore_tasks": rows, "percounter_task_events": {"records": events, "dropped": 0}}


class HscbPairTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.args = SimpleNamespace(output=root / "out", bundle=root / "bundle", runner=root / "runner",
                                    identify=root / "identify", sram=root / "sram", hscb=root / "hscb",
                                    hscb_runtime="percounter_hscb")
        self.args.runner.touch()
        for name in ("sram", "hscb"):
            lib = getattr(self.args, name) / ("percounter" if name == "sram" else self.args.hscb_runtime)
            lib.mkdir(parents=True)
            for image in ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o"):
                (lib / image).write_bytes(name.encode())
        (root / "dispatcher").mkdir()
        (root / "dispatcher/libsimpler_aicpu_dispatcher.so").touch()
        bundle = self.args.bundle
        (bundle / "reference").mkdir(parents=True)
        for i, (blocks, roles) in enumerate(pair.STAGES, 1):
            (bundle / "reference" / f"{i}.bin").write_bytes(bytes(blocks * len(roles) * 128))
        (bundle / "snapshot.txt").write_text("analytical")
        (bundle / "callable.bin").touch()
        (bundle / "case.json").write_text(json.dumps({"case": "full_wave_mix_chain", "platform": "a6",
            "runtime": "percounter", "device_count": 1, "source": {"executions": 434}}))

    def batch(self, missing=False, *, peer=True, bind=True, hscb=True):
        def execute(runner, bundle, libraries, runtime, device, output, *, level, warmup, rounds):
            rank = output / "rank0"
            (rank / "host").mkdir(parents=True)
            if level == 2:
                if bind and libraries == self.args.sram:
                    (rank / "host/host.123.log").write_text(
                        "A6 calendar: CntNotify bind add_offset=0x20 slots=2 expected=2"
                    )
                for n in range(rounds):
                    if missing and n == 1:
                        continue
                    dest = rank / f"run{n}"
                    dest = dest / "recording_0/execution_1"
                    dest.mkdir(parents=True)
                    (dest / "chip_swimlane_records.json").write_text(json.dumps(trace(runtime, peer=peer, hscb=hscb)))
            else:
                delta = -1000 if libraries == self.args.hscb else 0
                lines = [f"[STRACE] v=1 pid=123 tid=1 inv={n+1} hid=ab depth=2 name={name} ts=0 dur={dur}"
                         for n in range(warmup + rounds)
                         for name, dur in ((pair.AICORE_WALL, 21000 + delta), (pair.DEVICE_WALL, 99000 + delta))]
                (rank / "host/host.123.log").write_text("\n".join(lines))
            return {"passed": True}

        report = {}
        with patch.object(pair, "run_native", side_effect=execute), patch.object(pair, "identify_board",
                return_value={"device": 0}):
            pair.compare(self.args, report, lambda: None)
        return report

    def test_three_replays_and_abba(self):
        report = self.batch()
        self.assertEqual(report["status"], "completed")
        self.assertTrue(report["same_observed_l2_layout"])
        self.assertEqual(report["hscb_minus_sram_us"], {"aicore_us": -1, "device_us": -1})
        self.assertEqual([b["arm"] for b in report["runs"][2:]], ["sram", "hscb", "hscb", "sram"])
        for b in report["runs"][:2]:
            self.assertEqual(len(b["captures"]), 3)
            for c in b["captures"]:
                self.assertEqual(sum(c["members"]), 434)
                self.assertAlmostEqual(c["gaps_us"]["t3->t4"], 8.47)
                self.assertEqual(c["t4_waits"], [(0, 324)] if b["arm"] == "hscb" else [])

    def test_missing_capture_stops_the_batch(self):
        report = self.batch(missing=True)
        self.assertEqual(report["status"], "missing_l2")
        self.assertEqual(report["runs"][0]["missing_l2"], [{"round": 1, "capture_files": 0}])
        self.assertEqual(len(report["runs"]), 1)

    def test_missing_peer_stops_before_hscb_or_l0(self):
        report = self.batch(peer=False)
        self.assertEqual(report["status"], "routes_unverified")
        self.assertFalse(report["route_checks"]["ordered_peer_receive"])
        self.assertEqual(len(report["runs"]), 1)

    def test_missing_cntnotify_bind_stops_before_hscb(self):
        report = self.batch(bind=False)
        self.assertEqual(report["status"], "routes_unverified")
        self.assertFalse(report["route_checks"]["cntnotify_bind"])
        self.assertEqual(len(report["runs"]), 1)

    def test_missing_hscb_wait_stops_before_l0(self):
        report = self.batch(hscb=False)
        self.assertEqual(report["status"], "routes_unverified")
        self.assertFalse(report["route_checks"]["hscb_t4_wait"])
        self.assertEqual(len(report["runs"]), 2)

    def test_same_image_rejected(self):
        target = self.args.hscb / self.args.hscb_runtime / "aicore_kernel.o"
        target.write_bytes((self.args.sram / "percounter/aicore_kernel.o").read_bytes())
        with self.assertRaisesRegex(ValueError, "same AICore image"):
            self.batch()

    def test_corrupt_member_is_rejected(self):
        raw = trace()
        raw["aicore_tasks"][-1] = raw["aicore_tasks"][-2]
        path = self.args.bundle / "bad.json"
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "missing, duplicate or misplaced"):
            pair.capture_round(path, "percounter")

    def test_individual_108_contributions_are_not_the_cumulative_t4_threshold(self):
        raw = trace("percounter_hscb")
        raw["percounter_task_events"]["records"][3]["threshold"] = 108
        path = self.args.bundle / "wrong-threshold.json"
        path.write_text(json.dumps(raw))
        self.assertFalse(pair.capture_round(path, "percounter_hscb")["field_group0_thresholds_match"])

    def test_own_hscb_requires_both_hardware_waits_and_this_launch_terminal(self):
        raw = trace("percounter_hscb")
        raw["metadata"].update(runtime="host_build_graph", platform="a6", scheduler_model="calendar")
        events = raw["calendar_task_events"] = raw.pop("percounter_task_events")
        sink = {"task_id": 5, "group": 0, "target": 434, "observed": 434}
        events.update(hscb_group_count=1, hscb_terminal=[sink], unmatched_deferred_updates=0)
        raw["aicpu_lifecycle_records"] = [{"sinks_observed_cycles": 8000}]
        events["records"].extend({"run_epoch": 7, "worker_id": row[0], "task_id": row[1],
                                  "kind": "kernel_end", "cycles": row[4]} for row in raw["aicore_tasks"])
        path = self.args.bundle / "own.json"
        path.write_text(json.dumps(raw))
        self.assertEqual(smoke.verify_round(path)["terminal"], [sink])
        for stale in (0, 162, 868):
            sink["observed"] = stale
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "route mismatch"):
                smoke.verify_round(path)
        sink["observed"] = 434
        events["records"] = [r for r in events["records"] if r["kind"] == "kernel_end"]
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "route mismatch"):
            smoke.verify_round(path)


if __name__ == "__main__":
    unittest.main()
