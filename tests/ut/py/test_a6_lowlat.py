# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the one-card workload and its L2 evidence without an accelerator."""

import json
import sys
import tempfile
import unittest
from array import array
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "support/a6_calendar"))
try:
    import lowlat
finally:
    sys.path.pop(0)


class LowlatTest(unittest.TestCase):
    def test_field_summary_distinguishes_graph_and_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, (_, rounds) in lowlat.PASSES.items():
                folder = root / name
                folder.mkdir()
                data = dict(
                    passed=True,
                    pgo=False,
                    board={"device": 0, "soc": "Ascend960"},
                    revision="rev",
                    package="package",
                    warmup=lowlat.WARMUP[name],
                    l0_us={"aicore_us": 500, "device_us": 700},
                    action=name,
                    rounds=rounds,
                    checks=[
                        dict(
                            cleanup_stamp=1030170,
                            mesh_source_1=87 if name == "drop" else 88,
                            missing_stamps=5240 if name == "drop" else 0,
                            first_mesh_timeouts=2 if name == "drop" else 0,
                            packets_checked=646,
                            stamps_checked=30171,
                        )
                    ]
                    * rounds,
                )
                if name == "l2":
                    data.update(
                        executions=30171,
                        dependencies=2233,
                        projection_pairs=129,
                        kernel_window_us=600,
                        projection_hscb_members=0,
                        projection_members=2580,
                        wait_sources={"none": 2580},
                        projection_hscb_pairs=0,
                        projection_first_start_mean_us=0.75,
                        projection_first_start_p50_us=0.7,
                        projection_first_start_p95_us=0.95,
                        hscb_groups=7,
                        hscb_waits=22,
                        projection_wait_sources={"none": 860},
                    )
                (folder / "feedback.json").write_text(json.dumps(data))
            result = lowlat.summary(root)
            self.assertIn("0/129", result)
            self.assertIn("0.750 / 0.700 / 0.950", result)
            self.assertIn("87/88", result)
            data["board"]["device"] = 1
            (root / "drop/feedback.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "device"):
                lowlat.summary(root)

    def test_report_uses_three_distinct_executions_and_counts_waiting_members(self):
        rows, edges, _ = lowlat.schedule()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = capture(rows)
            sample = json.dumps(payload)
            graph = json.dumps({"edges": [{"pred": str(i), "succ": str(j)} for i, j in sorted(edges)]})
            for run in range(3):
                folder = root / "rank0" / f"run{run}"
                execution = folder / "recording_0" / f"execution_{run + 1}"
                execution.mkdir(parents=True)
                (execution / "chip_swimlane_records.json").write_text(sample)
                (folder / "deps.json").write_text(graph)
            stats = lowlat.report_l2(root)
            self.assertEqual((stats["projection_hscb_pairs"], stats["projection_pairs"]), (3, 129))
            self.assertEqual((stats["projection_hscb_members"], stats["projection_members"]), (3, 2580))
            self.assertEqual(stats["projection_first_start_p95_us"], 0.75)
            self.assertEqual(stats["targets"], [stats["targets"][0]] * 3)
            self.assertEqual(stats["placement"], [stats["placement"][0]] * 3)
            self.assertEqual(len(json.loads((root / "handoffs.json").read_text())), 3)
            another = execution.with_name("execution_4")
            another.mkdir()
            (another / "chip_swimlane_records.json").write_text(sample)
            with self.assertRaisesRegex(ValueError, "exactly one"):
                lowlat.report_l2(root)

    def test_single_vector_schedule(self):
        rows, edges, links = lowlat.schedule()
        self.assertEqual((len(rows), len(edges), len(links)), (1159, 2233, 43))
        self.assertEqual(links[0], (21, 22))
        self.assertEqual(Counter(row.blocks for row in rows if row.sync), {32: 52, 20: 43})
        self.assertEqual(Counter(row.blocks for row in rows if row.blocks > 54), {60: 87, 64: 58})
        self.assertEqual(sum(row.early for row in rows), 1005)
        self.assertEqual(sum(row.blocks for row in rows if row.kind == 2), 7239)
        self.assertEqual(sum(row.v1 > row.v0 for row in rows), 85)
        self.assertEqual(sum(row.v1 > max(row.cube, row.v0) for row in rows), 82)
        self.assertEqual(rows[-1].base + 1, 30171)
        self.assertEqual(len(lowlat.pack(rows)), 1159 * 19 * 4)
        for pred, succ in links:
            self.assertEqual((rows[pred].members, rows[succ].members), (32, 20))
            self.assertEqual(rows[succ].deps, (pred,))

    def test_loopback_and_missing_notification(self):
        rows, _, _ = lowlat.schedule()
        for drop in (False, True):
            window, stamps, expected = lowlat.buffers(rows, 1, drop)
            self.assertEqual(window[1:3].tolist(), [0, int(drop)])
            self.assertEqual(stamps[-1], 2030170)
            self.assertEqual(stamps.count(0), 5240 if drop else 0)
            self.assertEqual(sum(1 for i in range(352, len(expected), 64) if expected[i]), 646)
            self.assertEqual(expected[288:296].tolist(), [0, 88 - int(drop)] + [88] * 6)
            self.assertEqual(expected[296:304].tolist(), [0] + [2] * 7)
            self.assertEqual(expected[304:320].tolist(), [1] * 16)
            self.assertEqual(expected[384:416], window[384:416])
            self.assertEqual(expected[416:448], array("i", range(2000032, 2000064)))
            self.assertEqual(expected[352:384], array("i", [0] * 32))
            self.assertEqual(expected[320 + 90 * 512 + 32], 2000000 + 90 * 256)
            self.assertTrue(all(value == 0 for i, value in enumerate(expected[:288]) if i != 2))
            expected[1] = 3 if drop else 0
            result = lowlat.observe(stamps, expected, 1, drop)
            self.assertEqual(result["packets_checked"], 646)
            self.assertEqual(result["first_mesh_timeouts"], 3 if drop else 0)
            stamps[-1] = 0
            with self.assertRaises(ValueError):
                lowlat.observe(stamps, expected, 1, drop)

    def test_handoffs(self):
        rows, edges, links = lowlat.schedule()
        raw = capture(rows)
        stats = lowlat.audit(raw, edges)
        self.assertEqual(stats["executions"], 30171)
        self.assertEqual(len(stats["projection_links"]), 43)
        self.assertEqual(stats["projection_first_start_mean_us"], 0.75)
        self.assertEqual(stats["projection_hscb_pairs"], 1)
        self.assertEqual(stats["projection_wait_sources"], {"none": 860})
        self.assertEqual(stats["projection_links"][0]["producer"], links[0][0])
        with self.assertRaisesRegex(ValueError, "dependenc"):
            lowlat.audit(raw, set(sorted(edges)[1:]))
        events = raw["calendar_task_events"]["records"]
        wait = events.pop()
        with self.assertRaisesRegex(ValueError, "HSCB"):
            lowlat.audit(raw, edges)
        wait.update(task_id=events[0]["task_id"], worker_id=events[0]["worker_id"])
        events.append(wait)
        self.assertEqual(lowlat.audit(raw, edges)["projection_hscb_pairs"], 0)
        events[0]["kernel_start_cycles"] = 0
        with self.assertRaises(ValueError):
            lowlat.audit(raw, edges)

    def test_backend_evidence_and_identity_digests(self):
        rows, edges, _ = lowlat.schedule()
        raw = capture(rows)
        soft = lowlat.audit(raw, edges, "hscb")
        events = raw["calendar_task_events"]
        wait = events["records"].pop()
        events["hscb_group_count"] = 0
        normal = lowlat.audit(raw, edges, "cntnotify")
        self.assertEqual(normal["hscb_waits"], 0)
        self.assertEqual(normal["placement"], soft["placement"])
        self.assertNotEqual(normal["targets"], soft["targets"])
        self.assertEqual(normal["projection_first_start_mean_us"], soft["projection_first_start_mean_us"])
        with self.assertRaisesRegex(ValueError, "HSCB"):
            lowlat.audit(raw, edges, "hscb-mixed-waitspr")
        events["records"].append(wait)
        with self.assertRaisesRegex(ValueError, "CntNotify"):
            lowlat.audit(raw, edges, "cntnotify")
        events["hscb_group_count"] = 1
        events["records"].reverse()
        raw["aicore_tasks"].reverse()
        mixed = lowlat.audit(raw, edges, "hscb-mixed-waitspr")
        self.assertEqual(mixed["targets"], soft["targets"])
        self.assertEqual(mixed["placement"], soft["placement"])
        wait["threshold"] += 1
        self.assertNotEqual(lowlat.audit(raw, edges, "hscb")["targets"], soft["targets"])


def capture(rows):
    members, events = [], []
    for task, row in enumerate(rows):
        for block in range(row.blocks):
            for lane in range(2 if row.kind == 2 else 1):
                worker = block % 54 + (54 if row.kind == 1 or lane else 0)
                start = (task + 1) * 1000 + lane
                end = start + 249
                members.append([worker, task, 0, start, end, end, block, row.blocks])
                events.append(
                    dict(
                        kind="kernel_end",
                        task_id=task,
                        worker_id=worker,
                        block_index=block,
                        block_count=row.blocks,
                        kernel_start_cycles=start,
                        cycles=end,
                        finish_cycles=end,
                        wait_source="none",
                    )
                )
    events.append(dict(kind="hscb_wait_satisfied", task_id=22, worker_id=0, block_index=0, group=0, threshold=32))
    return {
        "chip_swimlane_level": 2,
        "metadata": dict(
            platform="a6",
            runtime="host_build_graph",
            scheduler_model="calendar",
            core_types=["aic"] * 54 + ["aiv"] * 54,
            clock_freq_hz=1000000000,
        ),
        "aicore_tasks": members,
        "aicpu_lifecycle_records": [{"sinks_observed_cycles": 1}],
        "calendar_task_events": dict(
            records=events, dropped=0, unmatched_deferred_updates=0, hscb_group_count=1, hscb_terminal=[]
        ),
    }


if __name__ == "__main__":
    unittest.main()
