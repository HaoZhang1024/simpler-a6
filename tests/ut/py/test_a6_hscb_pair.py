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
finally:
    sys.path.pop(0)


def trace():
    cores = ["aic"] * 54 + ["aiv"] * 54
    rows = []
    for t, (blocks, roles) in enumerate(pair.STAGES):
        for b in range(blocks):
            for role in roles:
                c = b + (54 if role == "aiv" else 0)
                start = 1000 * (t + 1) + b
                rows.append([c, t, 0, start, start + 100, 0, 7, b, blocks])
    return {"chip_swimlane_level": 2, "metadata": {"platform": "a6", "runtime": "percounter",
            "scheduler_model": "calendar", "clock_freq_hz": 100000000, "core_types": cores}, "aicore_tasks": rows}


class HscbPairTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.args = SimpleNamespace(output=root / "out", bundle=root / "bundle", runner=root / "runner",
                                    identify=root / "identify", sram=root / "sram", hscb=root / "hscb")
        self.args.runner.touch()
        for name in ("sram", "hscb"):
            (getattr(self.args, name) / "percounter").mkdir(parents=True)
            for image in ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o"):
                (getattr(self.args, name) / "percounter" / image).write_bytes(name.encode())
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

    def batch(self, missing=False):
        def execute(runner, bundle, libraries, runtime, device, output, *, level, warmup, rounds):
            rank = output / "rank0"
            (rank / "host").mkdir(parents=True)
            if level == 2:
                for n in range(rounds):
                    if missing and n == 1:
                        continue
                    dest = rank / f"run{n}"
                    dest.mkdir()
                    (dest / "chip_swimlane_records.json").write_text(json.dumps(trace()))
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
                self.assertEqual(c["t3_t4_hscb_events"], {})

    def test_missing_capture_retains_independent_l0(self):
        report = self.batch(missing=True)
        self.assertEqual(report["status"], "missing_l2")
        self.assertIsNone(report["same_observed_l2_layout"])
        self.assertEqual(report["runs"][0]["missing_l2"], [{"round": 1, "capture_files": 0}])
        self.assertEqual(len(report["runs"][-1]["samples"]), 5)

    def test_same_image_rejected(self):
        self.args.hscb = self.args.sram
        with self.assertRaisesRegex(ValueError, "same AICore image"):
            self.batch()

    def test_corrupt_member_is_rejected(self):
        raw = trace()
        raw["aicore_tasks"][-1] = raw["aicore_tasks"][-2]
        path = self.args.bundle / "bad.json"
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "missing, duplicate or misplaced"):
            pair.capture_round(path, "percounter")


if __name__ == "__main__":
    unittest.main()
