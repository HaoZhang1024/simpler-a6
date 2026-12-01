#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the archived GM baseline or collect provenance and results from a 007 rerun."""

import argparse
import hashlib
import importlib.util
import json
import math
import platform
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run_full_wave import EXECUTIONS, STAGES, initial_and_expected  # noqa: E402

PINS = {
    "atomic": "ae323a75b09a452646ab74ce4aa9c1d7178341c7",
    "lddev": "2f3053ca09bbaa46bd92ca1ffd00f6af5c676293",
}
REPORT_COMMIT = "cadf847c38c5874d540935b8f4315f72ec8cdeec"
REPORT_PATH = "tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md"
TRACE_BLOB = "00bd018fe6221b8f9f9319126bdc798cc3738ecb"
PREPARED_NAME = "prepared.json"
LEGACY_ISA = "45435c0624c1d0d056bf38aa60d4f56dc0ef3b6b"
WARMUP = 1
ROUNDS = 10
REPRESENTATIVE_ROUND = 9


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
        file.write("\n")


def stage_windows(rows):
    counts = Counter((stage, role) for stage, role, _, _, _, _ in rows)
    expected = Counter({(i, role): blocks for i, (blocks, roles) in enumerate(STAGES) for role in roles})
    require(counts == expected, f"six-stage worker role counts disagree: {counts}")
    stage_bounds = []
    for i, (blocks, roles) in enumerate(STAGES):
        stage = [row for row in rows if row[0] == i]
        require(len({row[3] for row in stage}) == len(stage), f"t{i} repeats a physical worker")
        if all(row[2] is not None for row in stage):
            actual = Counter((row[2], row[1]) for row in stage)
            expected_blocks = Counter((block, role) for block in range(blocks) for role in roles)
            require(actual == expected_blocks, f"t{i} repeats or skips a logical block")
        require(
            all(math.isfinite(row[4]) and math.isfinite(row[5]) and 0 <= row[4] <= row[5] for row in stage),
            f"t{i} has invalid timestamps",
        )
        stage_bounds.append((min(row[4] for row in stage), max(row[5] for row in stage)))
    gaps = {
        f"t{i}->t{i + 1}": round(next_begin - end, 3)
        for i, ((_, end), (next_begin, _)) in enumerate(zip(stage_bounds, stage_bounds[1:]))
    }
    require(min(gaps.values()) >= 0, f"successor started before the previous stage ended: {gaps}")
    return {
        "executions": len(rows),
        "worker_wall_us": round(stage_bounds[-1][1] - stage_bounds[0][0], 3),
        "handoff_us": gaps,
    }


def archived_trace():
    payload = (HERE / "run9-worker-view.json").read_bytes()
    # Verify the exact Git blob referenced by the report, without needing repository access.
    header = f"blob {len(payload)}\0".encode()
    require(hashlib.sha1(header + payload, usedforsecurity=False).hexdigest() == TRACE_BLOB, "007 run9 trace differs")
    rows = []
    for event in json.loads(payload)["traceEvents"]:
        if event["ph"] != "X":
            continue
        args = event["args"]
        role = re.search(r"chain_member_([CV])\b|chain_member_([CV])_spmd", event["name"])
        require(role is not None, f"unknown worker slice {event['name']}")
        role = "aic" if (role.group(1) or role.group(2)) == "C" else "aiv"
        worker = int(args["worker"])
        require(0 <= worker < 108, f"invalid worker {worker}")
        rows.append((int(args["task"]), role, int(args["block"]), worker, event["ts"], event["ts"] + event["dur"]))
    require(len(rows) == EXECUTIONS and len({row[3] for row in rows}) == 108, "007 run9 has incomplete worker coverage")
    return stage_windows(rows)


def reported():
    return {
        "evidence": "historical_reported_averages",
        "report_commit": REPORT_COMMIT,
        "report_path": REPORT_PATH,
        "workload": "full_wave_mix_chain",
        "platform": "a6",
        "warmup": WARMUP,
        "rounds": ROUNDS,
        "averages_us": {
            "atomic": {"runtime_commit": PINS["atomic"], "L0_AICore": 366.129, "L0_Device": 486.618,
                       "L2_AICore": 372.006, "L2_Device": 604.538},
            "lddev": {"runtime_commit": PINS["lddev"], "L0_AICore": 26.044, "L0_Device": 187.595,
                      "L2_AICore": 29.383, "L2_Device": 245.809},
        },
        "raw_L0_available": False,
        "representative_trace": {
            "kind": "reconstructed_worker_view",
            "variant": "lddev",
            "level": 2,
            "round": REPRESENTATIVE_ROUND,
            "source_blob": TRACE_BLOB,
            "full_scheduler_events_available": False,
            **archived_trace(),
        },
    }


def fixture(bundle):
    manifest = load_json(bundle / "case.json")
    shape = [
        {
            "task_id": task,
            "block_num": blocks,
            "kernel_ids": [0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1],
            "sync_start": blocks > 1,
        }
        for task, (blocks, roles) in enumerate(STAGES)
    ]
    require(
        manifest["case"] == "full_wave_mix_chain" and manifest["runtime"] == "percounter"
        and manifest["platform"] == "a6" and manifest["source"]["executions"] == EXECUTIONS
        and manifest["source"]["stages"] == shape,
        "007 bundle plan does not match the A6 six-stage chain",
    )
    inputs, references = initial_and_expected()
    expected = [(f"input{i}.bin", values) for i, values in enumerate(inputs)]
    expected.extend((f"reference/{i}.bin", values) for i, values in enumerate(references, start=1))
    checksums = {}
    for name, values in expected:
        payload = (bundle / name).read_bytes()
        require(payload == values.tobytes(), f"007 bundle {name} differs from the current six-stage fixture")
        checksums[name] = hashlib.sha256(payload).hexdigest()
    return {"executions": EXECUTIONS, "workload": "full_wave_mix_chain", "stages": shape, "data_sha256": checksums}


def _load_timing_tool(path):
    spec = importlib.util.spec_from_file_location("legacy_007_timing", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def measure_legacy_capture(directory):
    paths = sorted(directory.glob("chip_swimlane_records*.json"))
    require(len(paths) == 1, f"{directory} expected one raw chip swimlane: {paths}")
    path = paths[0]
    raw = load_json(path)
    metadata = raw["metadata"]
    core_types = metadata["core_types"]
    frequency = int(metadata["clock_freq_hz"])
    require(
        raw["chip_swimlane_level"] == 2 and metadata["runtime"] == "percounter"
        and frequency > 0 and Counter(core_types) == {"aic": 54, "aiv": 54},
        f"{path} must be a level-2 54C+54V 007 calendar capture",
    )
    rows = []
    epochs = set()
    for record in raw["aicore_tasks"]:
        require(len(record) in (7, 9), f"{path} has unsupported calendar row format")
        core, stage, _, start, end, _, epoch = map(int, record[:7])
        require(0 <= core < len(core_types) and 0 <= stage < len(STAGES) and 0 < start <= end,
                f"{path} has invalid worker record: {record}")
        block = int(record[7]) if len(record) == 9 else None
        if block is not None:
            require(int(record[8]) == STAGES[stage][0], f"{path} has invalid block count: {record}")
        rows.append((stage, core_types[core], block, core, start * 1e6 / frequency, end * 1e6 / frequency))
        epochs.add(epoch)
    require(len(rows) == EXECUTIONS and len(epochs) == 1, f"{path} has incomplete or merged worker records")
    result = stage_windows(rows)
    result["clock_freq_hz"] = frequency
    result["capture"] = path.name
    return result


def _file_hash(path):
    with path.open("rb") as file:
        sha256 = hashlib.sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(block)
        return sha256.hexdigest()


def _asset_hashes(prepared):
    assets = prepared / "assets"
    require(assets.is_dir() and not assets.is_symlink(), f"{assets} must be a directory")
    files = {}
    for path in sorted(assets.rglob("*")):
        require(not path.is_symlink(), f"unexpected symbolic link in prepared artifacts: {path}")
        if path.is_file():
            files[path.relative_to(assets).as_posix()] = _file_hash(path)
        elif not path.is_dir():
            raise ValueError(f"unexpected nonregular artifact: {path}")
    required = {
        "native-runner",
        "timing.py",
        "bundle/callable.bin",
        "bundle/case.json",
        "lib/a6/onboard/percounter/libhost_runtime.so",
        "lib/a6/onboard/percounter/libaicpu_kernel.so",
        "lib/a6/onboard/percounter/aicore_kernel.o",
        "lib/a6/dispatcher/libsimpler_aicpu_dispatcher.so",
    }
    require(required <= files.keys(), f"prepared artifacts are missing: {sorted(required - files.keys())}")
    return files


def _host_elf_machine(path):
    with path.open("rb") as file:
        header = file.read(20)
    require(len(header) == 20 and header[:6] == b"\x7fELF\x02\x01", f"{path} must be a 64-bit little-endian ELF")
    return int.from_bytes(header[18:20], "little")


def _host_abi(prepared):
    assets = prepared / "assets"
    runner = _host_elf_machine(assets / "native-runner")
    runtime = _host_elf_machine(assets / "lib/a6/onboard/percounter/libhost_runtime.so")
    require(runner == runtime, f"runner and host runtime target different ELF machines: {runner}, {runtime}")
    expected = {"x86_64": 62, "aarch64": 183}.get(platform.machine().lower())
    require(platform.system() == "Linux" and runner == expected,
            f"prepared artifacts target ELF machine {runner}; current host is {platform.system()}/{platform.machine()}")
    return {"os": platform.system(), "machine": platform.machine(), "elf_machine": runner}


def seal(prepared, legacy, variant):
    commit = subprocess.check_output(["git", "-C", str(legacy), "rev-parse", "HEAD"], text=True).strip()
    require(commit == PINS[variant], f"unsupported 007 {variant} build {commit}")
    require((legacy / "pto_isa.pin").read_text().strip() == LEGACY_ISA, "007 PTO-ISA pin differs")
    isa = subprocess.check_output(
        ["git", "-C", str(legacy / "build/pto-isa"), "rev-parse", "HEAD"], text=True
    ).strip()
    require(isa == LEGACY_ISA, f"007 actual PTO-ISA checkout differs: {isa}")
    manifest = {
        "format": 1,
        "variant": variant,
        "runtime_commit": commit,
        "pto_isa_commit": isa,
        "host_abi": _host_abi(prepared),
        "fixture": fixture(prepared / "assets/bundle"),
        "files_sha256": _asset_hashes(prepared),
    }
    save_json(prepared / PREPARED_NAME, manifest)


def verify_prepared(prepared, result=None):
    if result is not None:
        require(not result.resolve().is_relative_to(prepared.resolve()), "result directory must be outside prepared")
    manifest = load_json(prepared / PREPARED_NAME)
    variant = manifest["variant"]
    require(
        manifest["format"] == 1 and variant in PINS and manifest["runtime_commit"] == PINS[variant]
        and manifest["pto_isa_commit"] == LEGACY_ISA,
        f"{prepared} has an unsupported 007 build identity",
    )
    require(manifest["host_abi"] == _host_abi(prepared), f"{prepared} did not preserve its host ABI")
    live = _asset_hashes(prepared)
    expected = manifest["files_sha256"]
    diff = sorted(name for name in live.keys() | expected.keys() if live.get(name) != expected.get(name))
    require(not diff, f"prepared artifacts differ from {PREPARED_NAME}: {diff}")
    require(manifest["fixture"] == fixture(prepared / "assets/bundle"), "prepared fixture differs")
    return manifest


def collected(output, prepared, device):
    manifest = verify_prepared(prepared, output)
    timing = _load_timing_tool(prepared / "assets/timing.py")
    summary = {
        "evidence": "new_device_run",
        "variant": manifest["variant"],
        "runtime_commit": manifest["runtime_commit"],
        "pto_isa_commit": manifest["pto_isa_commit"],
        "callable_sha256": manifest["files_sha256"]["bundle/callable.bin"],
        "prepared_manifest_sha256": _file_hash(prepared / PREPARED_NAME),
        "device": device,
        "warmup": WARMUP,
        "rounds": ROUNDS,
        "fixture": manifest["fixture"],
    }
    for level in (0, 2):
        rank = output / f"L{level}/rank0"
        result = load_json(rank / "result.json")
        require(
            result["passed"] is True and result["numerical_validation"] is True and result["isolated_case"] is True
            and result["snapshot_inputs"] is True and result["execution"] == "analytical_snapshot"
            and result["runtime"] == "percounter" and result["device"] == device and result["ranks"] == 1
            and result["rank"] == 0 and result["warmup"] == WARMUP and result["rounds"] == ROUNDS
            and result["original_kernels"] == 2,
            f"{rank} has unexpected runtime, device, sample count or analytical output validation",
        )
        launches = timing.replay_launches(rank, result)
        require(len(launches) == WARMUP + ROUNDS and launches[0][2] == level, f"{rank} has an unexpected profiler")
        log = "\n".join(p.read_text(encoding="utf-8") for p in sorted((rank / "host").glob("host.*.log")))
        kernels, run_walls = timing.paired_spans(log)
        require(set(kernels) == {device} and len(kernels[device]) == WARMUP + ROUNDS,
                f"{rank} has unexpected device spans or missing samples")
        samples = [
            {"round": i, "aicore_us": kern["duration_ns"] / 1e3, "device_us": wall["duration_ns"] / 1e3}
            for i, (kern, wall) in enumerate(zip(kernels[device][WARMUP:], run_walls[device][WARMUP:]), start=1)
        ]
        metrics = {
            "samples": samples,
            "aicore_us_mean": mean(x["aicore_us"] for x in samples),
            "device_us_mean": mean(x["device_us"] for x in samples),
        }
        if level == 2:
            metrics["worker_traces"] = {i: measure_legacy_capture(rank / f"run{i}") for i in range(1, ROUNDS + 1)}
        summary[f"L{level}"] = metrics
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    archived = actions.add_parser("reported")
    archived.add_argument("output", type=Path)
    pin = actions.add_parser("pin")
    pin.add_argument("variant", choices=PINS)
    verified = actions.add_parser("fixture")
    verified.add_argument("bundle", type=Path)
    staged = actions.add_parser("seal")
    staged.add_argument("prepared", type=Path)
    staged.add_argument("legacy", type=Path)
    staged.add_argument("variant", choices=PINS)
    checked = actions.add_parser("verify")
    checked.add_argument("prepared", type=Path)
    checked.add_argument("result", type=Path)
    collect = actions.add_parser("collect")
    collect.add_argument("output", type=Path)
    collect.add_argument("prepared", type=Path)
    collect.add_argument("device", type=int)
    args = parser.parse_args()
    if args.action == "pin":
        print(PINS[args.variant])
    elif args.action == "fixture":
        print(json.dumps(fixture(args.bundle), indent=2))
    elif args.action == "seal":
        seal(args.prepared, args.legacy, args.variant)
    elif args.action == "verify":
        verify_prepared(args.prepared, args.result)
    else:
        if args.action == "reported":
            summary = reported()
        else:
            summary = collected(args.output, args.prepared, args.device)
        save_json(args.output / "summary.json", summary)
        print(args.output / "summary.json")


if __name__ == "__main__":
    main()
