# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Verify the A6 HSCB timing models and evidence checks using CPU-only fixtures."""

import json
import sys
import tempfile
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "support/a6_calendar")]
try:
    import hscb_limits as limits
    from run_full_wave import AICORE_WALL, DEVICE_WALL
    from test_a6_hscb_a0 import trace
finally:
    del sys.path[:2]

BOARD = {"passed": True, "device": 3, "soc": "Ascend960", "aic": 54, "aiv": 54}
BUILD = {"bundle": "bundle", "case": limits.FULL_WAVE_CASE, "callable_sha256": "chain"}


def capture():
    raw = trace("B")
    kernel_ends = [r for r in raw["calendar_task_events"]["records"] if r["kind"] == "kernel_end"]
    for member, event in zip(raw["aicore_tasks"], kernel_ends):
        worker, task, _, start, _, _, block, count = member
        member[4] = start + 191
        event.update(
            task_id=task,
            worker_id=worker,
            block_index=block,
            block_count=count,
            kernel_start_cycles=start,
            cycles=member[4],
            finish_cycles=member[4] + 26,
        )
    return raw


def write_trace(folder, raw):
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / "recording_0/execution_1/chip_swimlane_records.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    edges = [{"pred": str(i), "succ": str(i + 1)} for i in range(5)]
    (folder / "deps.json").write_text(json.dumps({"edges": edges}), encoding="utf-8")
    return path


def write_native_job(folder, level, warmup=1, rounds=10):
    host = folder / "rank0/host"
    host.mkdir(parents=True)
    verdict = {
        "passed": True,
        "numerical_validation": True,
        "pgo_enabled": True,
        "snapshot_inputs": True,
        "isolated_case": True,
        "original_kernels": 2,
        "rank": 0,
        "ranks": 1,
        "device": 3,
        "runtime": "host_build_graph",
        "warmup": warmup,
        "rounds": rounds,
        "execution": "analytical_snapshot",
        "validated_against_fused_prefix": False,
    }
    (folder / "rank0/result.json").write_text(json.dumps(verdict), encoding="utf-8")
    (folder / "console.log").write_text(
        "\n".join(
            f"run={i} scheduler_mode=5 profiling={level} warmup={int(i < warmup)}" for i in range(warmup + rounds)
        ),
        encoding="utf-8",
    )
    (host / "host.123.log").write_text(
        "\n".join(
            f"[STRACE] v=1 pid=123 tid=1 inv={i + 1} hid=ab depth=2 name={name} ts=0 dur={duration}"
            for i in range(warmup + rounds)
            for name, duration in ((AICORE_WALL, 1000 * (i + level + 10)), (DEVICE_WALL, 90000))
        ),
        encoding="utf-8",
    )
    if level == 2:
        for i in range(warmup, warmup + rounds):
            write_trace(folder / f"rank0/run{i}", capture())


def write_pass(root, name, number=1):
    folder = root / name / f"attempt-{number}" / "native"
    write_native_job(folder, limits.LEVELS[name])
    info = {
        "pass": name,
        "status": "completed",
        "board": BOARD,
        "host": "a6",
        "build": BUILD,
        "warmup": 1,
        "rounds": 10,
    }
    if name == "l2":
        info["clock_freq_hz"] = 1_000_000_000
    (folder.parent / "feedback.json").write_text(json.dumps(info), encoding="utf-8")
    return folder


def write_model_trace(root):
    raw = capture()
    raw["calendar_task_events"]["hscb_terminal"] = []
    case = {
        "case": "mock_sliced_case",
        "source": {
            "tasks": 6,
            "task_ids": list(range(100, 106)),
            "executions": 434,
            "stages": [
                {
                    "source_task_id": 100 + task,
                    "block_num": blocks,
                    "kernel_ids": [0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1],
                }
                for task, (blocks, roles) in enumerate(limits.STAGES)
            ],
        },
    }
    path = write_trace(root, raw)
    (root / "source-task-map.txt").write_text("".join(f"{100 + task} {task}\n" for task in range(6)), encoding="utf-8")
    return path, raw, case


class HscbLimitsTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def test_prepare_rejects_stale_source_receipt_before_running_native_binary(self):
        receipt = {"runtime_source_sha256": "stale", "backend": "hscb"}
        checkout = Mock()
        validator = Mock(side_effect=ValueError("runtime_source_sha256 differs"))
        modules = {
            "source_python": SimpleNamespace(select_checkout=checkout),
            "simpler_setup.a6_calendar_manifest": SimpleNamespace(verified_build=validator),
        }
        archive = self.root / "old.pyz"
        with (
            patch("platform.system", return_value="Linux"),
            patch.dict(sys.modules, modules),
            patch.object(limits, "unpack", return_value=receipt),
            patch.object(limits, "verify_bundle") as native_check,
        ):
            with self.assertRaisesRegex(ValueError, "runtime_source_sha256"):
                limits.prepare(archive, self.root)
        self.assertEqual(limits.read_json(self.root / "a6-runtime.json"), receipt)
        checkout.assert_called_once_with()
        validator.assert_called_once_with(limits.REPO, self.root, "hscb")
        native_check.assert_not_called()

    def test_changed_prepared_callable_is_refused_before_board_identification(self):
        package = self.root / "package"
        bundle = package / "bundle"
        bundle.mkdir(parents=True)
        callable_path = bundle / "callable.bin"
        callable_path.write_bytes(b"original")
        receipt = {
            "bundle": "bundle",
            "host_arch": limits.native_host_arch(),
            "runtime_receipt": {"backend": "hscb"},
            "files": {"bundle/callable.bin": limits.fingerprint(callable_path)},
        }
        (package / "prepared.json").write_text(json.dumps(receipt), encoding="utf-8")
        callable_path.write_bytes(b"changed")
        with patch.object(limits, "identify_board") as identify:
            with self.assertRaisesRegex(ValueError, "prepared runtime, runner, callable or case files changed"):
                limits.run_pass(package, self.root / "out", "l0")
        identify.assert_not_called()

    def test_exact_end_clock_and_integer_floor(self):
        result = limits.analyze_trace(write_trace(self.root, capture()))
        self.assertEqual(result["proof"]["members"], [54, 108, 54, 108, 2, 108])
        self.assertEqual(result["kernel_window_cycles"], 5244)
        self.assertEqual(result["stages"][-1]["model_1us_start_us"], 5.5)
        expected = {
            "kernel_window": 5.244,
            "model_0us": 0.6,
            "model_1us": 5.6,
            "quantization_remainder": 0.546,
            "within_stage_skew": 0.265,
            "sum_stage_spans": 1.411,
            "sum_gaps": 3.833,
        }
        for metric, value in expected.items():
            self.assertAlmostEqual(result["timing_us"][metric], value, msg=metric)
        handoff = result["handoffs"]["t0->t1"]
        self.assertEqual(handoff["gap_cycles"], 756)
        self.assertAlmostEqual(handoff["finish_to_start_first_us"], 0.730)
        self.assertAlmostEqual(result["l2_actual_vs_model"]["model_1us"]["signed_percent_of_model"], -6.357142857)

    def test_bad_timing_rejected_even_if_member_counts_match(self):
        for field, value in (("cycles", 900), ("kernel_start_cycles", 1001), ("finish_cycles", 1190), ("worker_id", 1)):
            with self.subTest(field=field):
                raw = capture()
                raw["calendar_task_events"]["records"][0][field] = value
                with self.assertRaisesRegex(ValueError, "inconsistent kernel timing"):
                    limits.analyze_trace(write_trace(self.root, raw))

    def test_overlapping_stages_rejected(self):
        raw = capture()
        raw["aicore_tasks"][0][4] = 2001
        event = raw["calendar_task_events"]["records"][0]
        event.update(cycles=2001, finish_cycles=2027)
        with self.assertRaisesRegex(ValueError, "successor before"):
            limits.analyze_trace(write_trace(self.root, raw))

    def test_missing_l2_hardware_proofs_rejected(self):
        for key in ("hscb_terminal", "hscb_group_count", "unmatched_deferred_updates"):
            with self.subTest(key=key):
                raw = capture()
                del raw["calendar_task_events"][key]
                with self.assertRaisesRegex(ValueError, "HSCB route mismatch|Incomplete A6"):
                    limits.analyze_trace(write_trace(self.root, raw))
        raw = capture()
        raw["calendar_task_events"]["records"].pop()
        with self.assertRaisesRegex(ValueError, "HSCB route mismatch"):
            limits.analyze_trace(write_trace(self.root, raw))
        raw = capture()
        raw["calendar_task_events"]["records"].pop(0)
        with self.assertRaisesRegex(ValueError, "Incomplete A6"):
            limits.analyze_trace(write_trace(self.root, raw))

    def test_missing_chain_edge_rejected(self):
        path = write_trace(self.root, capture())
        (self.root / "deps.json").write_text('{"edges": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "six-stage chain dependencies"):
            limits.analyze_trace(path)

    def test_generic_case_requires_observed_hscb_waits_but_allows_unreported_hscb_sinks(self):
        path, raw, case = write_model_trace(self.root)
        result = limits.analyze_model_trace(path, case)
        self.assertEqual(result["proof"]["members"], 434)
        self.assertEqual(result["proof"]["hscb_terminal"], [])
        self.assertEqual(len(result["proof"]["hscb_waits"]), 5)
        self.assertIn("GM fallback", result["proof"]["route"])
        raw["calendar_task_events"]["records"] = [
            row for row in raw["calendar_task_events"]["records"] if row["kind"] != "hscb_wait_satisfied"
        ]
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "no corroborated HSCB wait route"):
            limits.analyze_model_trace(path, case)

    def test_generic_case_rejects_wrong_source_mapping_even_at_the_right_total_count(self):
        path, _, case = write_model_trace(self.root)
        mapping = self.root / "source-task-map.txt"
        mapping.write_text("100 1\n101 0\n102 2\n103 3\n104 4\n105 5\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "physical members differ from the prepared replay plan"):
            limits.analyze_model_trace(path, case)

    def test_replay_allocate_entries_do_not_count_as_business_tasks(self):
        path, _, case = write_model_trace(self.root)
        with (path.parents[2] / "source-task-map.txt").open("a", encoding="utf-8") as mapping:
            mapping.write("98 7\n106 8\n")
        self.assertEqual(limits.analyze_model_trace(path, case)["proof"]["members"], 434)
        case["source"]["task_ids"][-1] = 107
        with self.assertRaisesRegex(ValueError, "incomplete or ambiguous"):
            limits.read_replay_task_map(path, case["source"])

    def test_offline_uses_formal_samples_from_distinct_levels(self):
        write_pass(self.root, "l0")
        write_pass(self.root, "l2")
        result = limits.analyze(self.root)
        l0, l2 = result["L0_actual"], result["L2_profiled"]
        self.assertEqual([row["run"] for row in l0["samples"]], list(range(1, 11)))
        self.assertEqual([row["run"] for row in l2["samples"]], list(range(1, 11)))
        self.assertEqual(l0["host_timing_us"]["aicore_us"], {"mean": 15.5, "median": 15.5})
        self.assertEqual(l2["kernel_timing_us"]["model_1us"], {"mean": 5.6, "median": 5.6})
        self.assertAlmostEqual(result["L0_actual_vs_011_L2_models"]["mean"]["model_1us"]["actual_minus_model_us"], 9.9)
        self.assertAlmostEqual(
            result["L2_profiled_vs_011_L2_models"]["mean"]["model_1us"]["actual_minus_model_us"], -0.356
        )
        self.assertEqual(result["host_ideal"], {"status": "missing"})

    def test_graph_only_host_model_does_not_claim_whole_case_ratio(self):
        write_pass(self.root, "l0")
        write_pass(self.root, "l2")
        attempt = self.root / "ideal/attempt-1"
        attempt.mkdir(parents=True)
        model = {
            "status": "verified",
            "clock_freq_hz": 1_000_000_000,
            "by_key": {"graph": {"kind": "graph_args"}},
        }
        record = {
            "status": "completed",
            "pass": "ideal",
            "build": BUILD,
            "board": BOARD,
            "host": "a6",
            "clock_freq_hz": model["clock_freq_hz"],
        }
        (attempt / "feedback.json").write_text(json.dumps(record), encoding="utf-8")
        parser = Mock(return_value=model)
        with patch.dict(sys.modules, {"host_ideal": SimpleNamespace(analyze_host_model=parser)}):
            result = limits.analyze(self.root)
        self.assertEqual(result["host_ideal"], model)
        self.assertNotIn("L0_mean_actual_vs_host_ideal", result)

    def test_frozen_snapshot_uses_the_fused_prefix_verdict(self):
        folder = self.root / "rank"
        write_native_job(folder, 0)
        result_path = folder / "rank0/result.json"
        result = limits.read_json(result_path)
        result.update(execution="replay", validated_against_fused_prefix=True)
        result_path.write_text(json.dumps(result), encoding="utf-8")
        case = {**limits.FULL_WAVE_CASE, "validation": {"kind": "frozen_forward", "reference_count": 6}}
        self.assertEqual(limits._verify_numeric(folder, 3, 0, 1, 10, case), result)

    def test_each_pass_runs_one_case_invocation_with_its_own_lock(self):
        calls = []

        @contextmanager
        def allocate():
            calls.append("lock")
            yield
            calls.append("unlock")

        def identify(_):
            calls.append("identify")
            return BOARD

        def execute(runner, bundle, libraries, runtime, device, output, *, level, warmup, rounds, pgo):
            self.assertEqual(pgo, "online")
            self.assertEqual((runtime, device, warmup, rounds), ("host_build_graph", 3, 1, 10))
            self.assertEqual((runner, bundle, libraries), images)
            calls.append(level)
            write_native_job(output, level)

        def host_model(runner, bundle, libraries, device, folder, *, clock_hz):
            self.assertEqual((runner, bundle, libraries), images)
            self.assertEqual((device, clock_hz), (3, 1_000_000_000))
            calls.append("ideal")
            folder.mkdir()
            return {"status": "verified", "clock_freq_hz": clock_hz, "by_key": {"a": {}}, "zero_us": 5, "one_us": 10}

        package = self.root / "package"
        images = (package / "bin/native-runner", package / "bundle", package / "lib/a6/onboard")
        with (
            patch.object(limits, "device_lock", side_effect=allocate),
            patch.object(limits, "identify_board", side_effect=identify),
            patch.object(limits, "run_native", side_effect=execute),
            patch.object(limits, "_read_prepared", return_value=BUILD),
            patch.dict(
                sys.modules,
                {
                    "host_ideal": SimpleNamespace(
                        collect_host_model=host_model,
                        analyze_host_model=lambda folder, *, clock_hz: {
                            "status": "verified",
                            "clock_freq_hz": clock_hz,
                            "by_key": {"a": {}},
                            "zero_us": 5,
                            "one_us": 10,
                        },
                    )
                },
            ),
        ):
            for name, invocation in (("l2", 2), ("l0", 0), ("ideal", "ideal")):
                calls.clear()
                limits.run_pass(package, self.root, name)
                self.assertEqual(calls, ["lock", "identify", invocation, "unlock"])
            comparison = limits.analyze(self.root)["L0_mean_actual_vs_host_ideal"]
        self.assertEqual(comparison["one_us_gap"], {"actual_minus_model_us": 5.5, "signed_percent_of_model": 55.0})

    def test_retry_keeps_prior_success_and_raw_failure(self):
        first = write_pass(self.root, "l0")
        write_pass(self.root, "l2")
        with (
            patch.object(limits, "_read_prepared", return_value=BUILD),
            patch("platform.node", return_value="a6"),
            patch.object(limits, "device_lock", side_effect=nullcontext),
            patch.object(limits, "identify_board", return_value=BOARD),
            patch.object(limits, "run_native", side_effect=ValueError("first attempt failed")),
        ):
            with self.assertRaisesRegex(ValueError, "first attempt failed"):
                limits.run_pass(self.root / "inputs", self.root, "l0")
        attempts = list((self.root / "l0").glob("attempt-*/feedback.json"))
        self.assertEqual(sorted(limits.read_json(path)["status"] for path in attempts), ["completed", "failed"])
        self.assertEqual(limits.analyze(self.root)["passes"]["l0"], first.parent.relative_to(self.root).as_posix())

    def test_offline_rejects_mismatched_package_or_board(self):
        write_pass(self.root, "l0")
        l2 = write_pass(self.root, "l2")
        receipt = l2.parent / "feedback.json"
        info = limits.read_json(receipt)
        info["board"]["device"] += 1
        receipt.write_text(json.dumps(info), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "same prepared package.*allocated device"):
            limits.analyze(self.root)

    def test_truncated_host_timing_pair_rejected(self):
        l0 = write_pass(self.root, "l0")
        write_pass(self.root, "l2")
        log = l0 / "rank0/host/host.123.log"
        log.write_text("\n".join(log.read_text().splitlines()[:-1]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "timing pair"):
            limits.analyze(self.root)

    def test_missing_numeric_proof_rejected(self):
        l0 = write_pass(self.root, "l0")
        write_pass(self.root, "l2")
        path = l0 / "console.log"
        path.write_text("\n".join(path.read_text().splitlines()[:-1]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "per-round numeric validation"):
            limits.analyze(self.root)


if __name__ == "__main__":
    unittest.main()
