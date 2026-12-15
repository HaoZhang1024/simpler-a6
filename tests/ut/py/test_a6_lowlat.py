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
    import lowlat_compare
finally:
    sys.path.pop(0)


class LowlatTest(unittest.TestCase):
    def test_handoff_arms_use_the_same_workload_and_check_each_route(self):
        rows, edges, links = lowlat.schedule()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, mode in lowlat.ARMS.items():
                folder = root / name
                folder.mkdir()
                lowlat.write_inputs(folder, rows, 1, False, mode)
                self.assertIn(f"VALUE {mode}\nVALIDATE_ZERO", (folder / "rank0.txt").read_text())
                for file in ("schedule.bin", "run0/window.bin", "run0/1.bin", "run0/2.bin"):
                    self.assertEqual((folder / file).read_bytes(), (root / "B" / file).read_bytes())
        raw = capture(rows)
        events = raw["calendar_task_events"]["records"]
        for name, counts in [("B", (0, 43, 0)), ("C", (39, 0, 4)), ("D", (39, 4, 0))]:
            set_routes(events, name, links)
            result = lowlat.audit(raw, edges)
            report = lowlat_compare.check_routes(name, raw, result)
            self.assertEqual(tuple(report["counts"]), counts)
            self.assertEqual(report["mean_us"], 0.75)
        events[-1]["threshold"] += 1
        with self.assertRaisesRegex(ValueError, "threshold"):
            lowlat_compare.check_routes("D", raw, lowlat.audit(raw, edges))
        events.pop()
        with self.assertRaisesRegex(ValueError, "missing"):
            lowlat_compare.check_routes("D", raw, lowlat.audit(raw, edges))
        set_routes(events, "B", links)
        with self.assertRaisesRegex(ValueError, "barrier"):
            lowlat_compare.check_routes("C", raw, lowlat.audit(raw, edges))
        set_routes(events, "C", links)
        next(e for e in events if e.get("wait_source") == "hardware_barrier")["wait_source"] = "none"
        with self.assertRaisesRegex(ValueError, "barrier"):
            lowlat_compare.check_routes("C", raw, lowlat.audit(raw, edges))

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
                        projection_pairs=43,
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
            self.assertIn("0/43", result)
            self.assertIn("0.750 / 0.700 / 0.950", result)
            self.assertIn("87/88", result)
            data["board"]["device"] = 1
            (root / "drop/feedback.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "device"):
                lowlat.summary(root)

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
        wait["task_id"] = 1
        events.append(wait)
        self.assertEqual(lowlat.audit(raw, edges)["projection_hscb_pairs"], 0)
        events[0]["kernel_start_cycles"] = 0
        with self.assertRaises(ValueError):
            lowlat.audit(raw, edges)


def set_routes(events, name, links):
    events[:] = [e for e in events if e["kind"] == "kernel_end"]
    events.append(dict(kind="hscb_wait_satisfied", task_id=1, worker_id=0, run_epoch=1, group=0, threshold=1))
    if name != "B":
        events.extend(
            dict(kind="handoff_wait_barrier", run_epoch=1, task_id=1, worker_id=w)
            for w in range(108)
            for _ in range(39)
        )
    receivers = {b: i for i, (_, b) in enumerate(links, 1)}
    rest = [1, 2, 21, 40]
    for e in list(events):
        i = receivers.get(e["task_id"])
        if not i:
            continue
        if name != "B" and i not in rest:
            e["wait_source"] = "hardware_barrier"
        elif name != "C":
            e["wait_source"] = "direct_cnt_notify"
            events.append(
                dict(
                    kind="hscb_wait_satisfied",
                    task_id=e["task_id"],
                    worker_id=e["worker_id"],
                    block_index=e["block_index"],
                    run_epoch=1,
                    group=0,
                    threshold=32 * (i if name == "B" else rest.index(i) + 1),
                )
            )
        else:
            e["wait_source"] = "periodic_counter"


def capture(rows):
    members, events = [], []
    for task, row in enumerate(rows):
        for block in range(row.blocks):
            for lane in range(2 if row.kind == 2 else 1):
                worker = block % 54 + (54 if row.kind == 1 or lane else 0)
                start = (task + 1) * 1000 + lane
                end = start + 249
                members.append([worker, task, 0, start, end, end, 1, block, row.blocks])
                events.append(
                    dict(
                        kind="kernel_end",
                        task_id=task,
                        worker_id=worker,
                        run_epoch=1,
                        block_index=block,
                        block_count=row.blocks,
                        kernel_start_cycles=start,
                        cycles=end,
                        finish_cycles=end,
                        wait_source="none",
                    )
                )
    events.append(dict(kind="hscb_wait_satisfied", task_id=22, worker_id=0, run_epoch=1, group=0, threshold=32))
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
