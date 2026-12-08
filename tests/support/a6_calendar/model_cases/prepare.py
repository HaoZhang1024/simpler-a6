#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Prepare a single-card A6 model or balanced diamond replay without opening a device."""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from swa import prepare as swa  # noqa: E402

RUNTIME = "host_build_graph"
DIAMOND = "mpmd_diamond"
CASES = ("swa", "c2a_full", "c1a_reindex", "c1a_reuse", "engram", DIAMOND)
EXPECTED_COUNTS = {
    "swa": (15, 645, 25),
    "c2a_full": (26, 654, 39),
    "c1a_reindex": (19, 615, 33),
    "c1a_reuse": (15, 466, 26),
    "engram": (3, 160, 17),
    DIAMOND: (4, 4, 4),
}
TOPK_TASKS = {"c2a_full": 165, "c1a_reindex": 1594}
TOPK_KERNELS = {"c2a_full": [36, 37, 37], "c1a_reindex": [77, 78, 78]}
EXPORTED = "dsv41_scheduler/kernels/pypto_lib_latest"
SYNTHETIC = "dsv41_scheduler/kernels/synthetic"
DIAMOND_STAGES = (
    ("aic", "fork", [1, 3]),
    ("aiv", "branch<true>", [1, 3]),
    ("aiv", "branch<false>", [1, 3]),
    ("aic", "join", [1, 1, 3]),
)


def checked_asset(lock, name):
    asset = lock["files"][name]
    path = HERE / asset["stored"]
    if swa.sha256(path) != asset["sha256"]:
        raise ValueError(f"Pinned source changed: {path}")
    return path


def verify_model_fixture(lock, name, bundle):
    if name == "swa":
        return swa.verify_fixture(bundle), swa.FIXTURES / "tasks.tsv"

    sources = lock["cases"][name]
    table = checked_asset(lock, sources["table"])
    fixture = swa.read_json(checked_asset(lock, sources["fixture"]))
    archive = checked_asset(lock, sources["archive"])
    if (
        fixture["case"] != f"pypto_lib_latest/{name}"
        or fixture["archive"] != archive.name
        or fixture["archive_sha256"] != swa.sha256(archive)
        or fixture["source"]["task_table_sha256"] != swa.sha256(table)
    ):
        raise ValueError(f"Fixture or task-table identity differs for {name}")
    hashes = fixture["files"]
    with tarfile.open(archive, "r:xz") as data:
        members = data.getmembers()
        if sorted(member.name for member in members) != sorted(hashes):
            raise ValueError(f"Unexpected files in the {name} fixture")
        for member in members:
            path = PurePosixPath(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts or "\\" in member.name:
                raise ValueError(f"Invalid frozen fixture member {member.name!r}")
            stream = data.extractfile(member)
            if stream is None:
                raise ValueError(f"Missing frozen fixture member {member.name!r}")
            payload = stream.read()
            if hashlib.sha256(payload).hexdigest() != hashes[member.name]:
                raise ValueError(f"Frozen fixture data changed: {member.name}")
            target = bundle.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
    return fixture, table


def verify_reference_coverage(bundle, signature, reference_count):
    lines = (bundle / "rank0.txt").read_text(encoding="utf-8").splitlines()
    if lines[:2] != ["DSV41_NATIVE_V1", "1 0"] or int(lines[2]) != len(signature):
        raise ValueError("Expected a single-rank native snapshot with a tensor for every argument")
    direction = {1, 2, 3}
    references = []
    for index, argument in enumerate(signature):
        kind, dtype, size, dimensions, *shape, mode, initializer = shlex.split(lines[index + 3])
        payload = Path(initializer)
        if (
            argument not in direction
            or kind not in ("DEVICE", "HOST")
            or mode not in ("REPEAT", "RAW")
            or payload.name != initializer
            or int(dtype) < 0
            or int(size) <= 0
            or len(shape) != int(dimensions)
            or not shape
            or any(int(axis) <= 0 for axis in shape)
        ):
            raise ValueError(f"Invalid initializer for native argument {index}")
        count = (bundle / payload).stat().st_size
        if not count or (int(size) % count if mode == "REPEAT" else int(size) != count):
            raise ValueError(f"Frozen initializer does not cover native argument {index}")
        if argument in (2, 3) and kind == "DEVICE":
            reference = f"reference/{index}.bin"
            if (bundle / reference).stat().st_size not in (1, int(size)):
                raise ValueError(f"Frozen reference does not cover writable buffer {index}")
            references.append(reference)
    present = {item.relative_to(bundle).as_posix() for item in (bundle / "reference").iterdir()}
    if len(references) != reference_count or set(references) != present:
        raise ValueError("Frozen reference set differs from the set of writable device buffers")
    return references


def read_tasks(table, kernels):
    tasks = {}
    for line in table.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        task, names, mask, blocks, deferred = line.split()
        if int(deferred):
            raise ValueError(f"Task {task} declares deferred completion and is ineligible for this replay")
        if int(mask) == 0 and names == "control":
            slots = [-1, -1, -1]
        else:
            declared = iter(names.split("+"))
            slots = []
            for lane in range(3):
                if int(mask) & (1 << lane):
                    kernel = kernels[next(declared)]
                    if kernel["core_type"] != ("aiv" if lane else "aic"):
                        raise ValueError(f"Kernel role differs for task {task}, lane {lane}")
                    slots.append(kernel["func_id"])
                else:
                    slots.append(-1)
            if next(declared, None) is not None:
                raise ValueError(f"Unexpected kernel slots in task {task}")
        if int(task) in tasks or int(blocks) <= 0:
            raise ValueError(f"Invalid task {task}")
        tasks[int(task)] = (int(blocks), slots)
    return tasks


def converted_tasks(name, tasks):
    if name == "swa":
        return {task: (swa.PARTITIONS.get(task, blocks), [*slots[:2], -1]) for task, (blocks, slots) in tasks.items()}
    converted = {}
    for task, (blocks, slots) in tasks.items():
        if slots[2] >= 0 and (slots[0] < 0 or slots[1] != slots[2]):
            raise ValueError(f"Cannot fold vector roles in task {task}")
        if task == TOPK_TASKS.get(name):
            if blocks != 32 or slots != TOPK_KERNELS[name]:
                raise ValueError(f"Unexpected captured top-k task {task}")
            # SYNCALL spans every physical vector. Only the original 32 shards write scratch.
            blocks = 54
        if task == min(tasks) and name != "engram":
            if (blocks, slots) != (20, [-1, 6, -1]):
                raise ValueError(f"Unexpected initial HC-collapse task {task}")
            blocks = 5
        converted[task] = (blocks, [*slots[:2], -1])
    return converted


def plan_records(tools, plan):
    return swa.describe([tools / "record-tool", "--records-json", plan])


def adapt_model_plan(name, tools, bundle, tasks, converted):
    plan = bundle / "plan-rank0.bin"
    before = plan_records(tools, plan)
    picked = [row for row in before if row["op"] in (2, 3) and min(tasks) <= row["id"] <= max(tasks)]
    if [(row["id"], (row["blocks"], row["kernels"])) for row in picked] != list(tasks.items()):
        raise ValueError(f"The frozen {name} plan differs from its task table")
    topk_id = TOPK_TASKS.get(name)
    if topk_id is not None:
        row = next(row for row in picked if row["id"] == topk_id)
        if not row["sync"] or len(row["scalars"]) <= 6 or row["scalars"][6] != 32:
            raise ValueError(f"Unexpected top-k synchronization or scratch shard count on {name}")
        if name == "c1a_reindex" and (len(row["tensors"]) != 15 or row["scalars"][4] < 1 << 63):
            raise ValueError("C1A reindex did not select the frozen pool-mode calculation")
    if name == "swa":
        swa.adapt_plan(tools, bundle, tasks)
    else:
        output = plan.with_suffix(".a6")
        changes = "".join(f"{task} {new[0]}\n" for task, new in converted.items() if new != tasks[task])
        subprocess.run(
            [tools / "adapt-plan", plan, output, "--single-vector", str(min(tasks)), str(max(tasks))],
            input=changes,
            text=True,
            check=True,
        )
        output.replace(plan)
    expected = []
    for row in before:
        if row["op"] == 2 and row["id"] in converted:
            blocks, slots = converted[row["id"]]
            row = {**row, "blocks": blocks, "kernels": slots}
        expected.append(row)
    if plan_records(tools, plan) != expected:
        raise ValueError("A6 partitioning changed fields outside the reviewed task shape")
    return [
        {
            "task_id": index,
            "source_task_id": row["id"],
            "block_num": converted[row["id"]][0],
            "kernel_ids": converted[row["id"]][1],
            "sync_start": bool(row["sync"]),
        }
        for index, row in enumerate(picked)
        if row["op"] == 2 and any(kernel >= 0 for kernel in row["kernels"])
    ]


def assemble(tools, orchestration, bundle, signature, kernels, binaries):
    runner = tools / "native-runner"
    manifest = bundle.parent / "assembly.txt"
    manifest.write_text(
        "\n".join(
            [f"{len(signature)} " + " ".join(map(str, signature)), str(len(kernels))]
            + [
                f"{kernel['func_id']} {len(kernel['signature'])} {' '.join(map(str, kernel['signature']))} "
                f"{json.dumps(str(path), ensure_ascii=False)} on_return"
                for kernel, path in zip(kernels, binaries)
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    target = bundle / "callable.bin"
    subprocess.run([runner, "--assemble-orchestration", manifest, orchestration, target], check=True)
    layout = swa.describe([runner, "--describe-layout", target])
    packed = target.read_bytes()
    if layout["signature"] != signature or len(layout["kernels"]) != len(kernels):
        raise ValueError("Assembled callable has a mismatched signature or child count")
    for child, kernel, path in zip(layout["kernels"], kernels, binaries):
        offset, size = child["binary_offset"], child["binary_size"]
        if (
            child["id"] != kernel["func_id"]
            or child["signature"] != kernel["signature"]
            or child["completes_on_return"] is not True
            or packed[offset : offset + size] != path.read_bytes()
        ):
            raise ValueError(f"Callable child {kernel['func_id']} does not match its reviewed A6 kernel")


def expected_case(name, lock, bundle):
    if name == DIAMOND:
        signature = [1, 3, 3, 3, 3]
        write_diamond_snapshot(bundle)
        return signature, None, None, None, verify_reference_coverage(bundle, signature, 4)
    fixture, table = verify_model_fixture(lock, name, bundle)
    case = swa.read_json(bundle / "case.json")
    if (
        (case["flavor"], case["case"], case["device_count"], case["source"])
        != ("pypto_lib_latest", name, 1, fixture["source"])
        or (bundle / "snapshot.txt").read_text(encoding="utf-8").split() != ["rank0"]
        or (bundle / "slice.txt").read_text(encoding="utf-8").split()
        != [fixture["source"]["first_source_task"], fixture["source"]["last_source_task"]]
    ):
        raise ValueError(f"The {name} fixture is not the pinned materialized single-device slice")
    tasks = read_tasks(table, lock["kernels"])
    converted = converted_tasks(name, tasks)
    signature = lock["exported_entry_signature"] + [3] * len(case["ranks"][0]["boundary_buffers"])
    references = verify_reference_coverage(bundle, signature, fixture["reference_count"])
    if (len(tasks), member_count(converted), len(references)) != EXPECTED_COUNTS[name]:
        raise ValueError(f"Unexpected task, worker execution or reference count for {name}")
    return signature, tasks, converted, fixture, references


def member_count(tasks):
    return sum(blocks * sum(kernel >= 0 for kernel in slots) for blocks, slots in tasks.values())


def write_diamond_snapshot(bundle):
    # Same balanced input and oracle as the fixed upstream diamond. Each poisoned
    # cache line is checked in full, including padding after the two output words.
    poison = (1 << 64) - 1
    seed, steps = 11, 0
    first, branch_a, branch_b = seed + 1, seed + 4, 2 * (seed + 1) + 1
    values = (
        (seed, steps),
        (first, steps),
        (branch_a, branch_a),
        (branch_b, branch_b),
        (branch_a + 2 * branch_b, branch_a ^ branch_b),
    )
    bundle.mkdir()
    (bundle / "reference").mkdir()
    lines = ["DSV41_NATIVE_V1", "1 0", "5"]
    for index, pair in enumerate(values):
        expected = struct.pack("<16Q", *pair, *([poison] * 14))
        initial = expected if index == 0 else struct.pack("<16Q", *([poison] * 16))
        (bundle / f"input{index}.bin").write_bytes(initial)
        lines.append(f"DEVICE 7 128 1 16 RAW input{index}.bin")
        if index:
            (bundle / "reference" / f"{index}.bin").write_bytes(expected)
    (bundle / "rank0.txt").write_text("\n".join([*lines, "0", "VALIDATE_ZERO 0", ""]), encoding="utf-8")
    (bundle / "slice.txt").write_text("0 3\n", encoding="utf-8")
    (bundle / "snapshot.txt").write_text("analytical\n", encoding="utf-8")


def build_case(name, lock, pto, tools, work, jobs, compiled):
    from simpler_setup import KernelCompiler, extract_text_section  # noqa: PLC0415
    from simpler_setup.compile_pool import compile_slot, compile_worker_budget  # noqa: PLC0415

    bundle, sources = work / "bundle", work / "sources"
    expected_signature, tasks, converted, fixture, references = expected_case(name, lock, bundle)
    for logical in lock["files"]:
        if logical.endswith((".cpp", ".h", ".hpp")):
            target = sources / logical
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(checked_asset(lock, logical).read_bytes())
    compiler = KernelCompiler("a6")
    includes = compiler.get_orchestration_include_dirs(RUNTIME)
    if name == DIAMOND:
        orchestration = work / "diamond.so"
        orchestration.write_bytes(compiler.compile_orchestration(RUNTIME, str(HERE / "diamond.cpp")))
        kernels = []
        stages = []
        for index, (core, function, signature) in enumerate(DIAMOND_STAGES):
            entry = sources / SYNTHETIC / f"entry_{index}.cpp"
            entry.write_text(
                '#include "mpmd_diamond_kernels.h"\n'
                f'extern "C" __aicore__ void kernel_entry(__gm__ int64_t *args) {{ diamond::{function}(args); }}\n',
                encoding="utf-8",
            )
            kernels.append(
                {"func_id": index, "signature": signature, "core_type": core, "source": entry.relative_to(sources)}
            )
            stages.append(
                {
                    "task_id": index,
                    "source_task_id": index,
                    "block_num": 1,
                    "kernel_ids": [index, -1, -1] if core == "aic" else [-1, index, -1],
                    "sync_start": False,
                }
            )
    else:
        orchestration = tools / "libreplay.so"
        stages = adapt_model_plan(name, tools, bundle, tasks, converted)
        selected = {k for _, slots in converted.values() for k in slots if k >= 0}
        kernels = [k for k in lock["kernels"].values() if k["func_id"] in selected]
        captured = swa.describe([tools / "native-runner", "--describe-callable", bundle / "callable.bin"])
        signatures = {kernel["id"]: kernel["signature"] for kernel in captured["kernels"]}
        if (
            len(kernels) != len(selected)
            or captured["signature"] != expected_signature
            or any(signatures.get(kernel["func_id"]) != kernel["signature"] for kernel in kernels)
        ):
            raise ValueError("The frozen callable has unexpected entry or kernel signatures")
        includes = [*includes, str(sources / EXPORTED / "vendor/external")]

    def compile_kernel(key):
        source, core = key
        with compile_slot():
            elf = compiler.compile_incore(
                str(sources / source),
                core_type=core,
                pto_isa_root=str(pto),
                extra_include_dirs=includes,
            )
        binary = (work.parent / "compiled" / core / source).with_suffix(".bin")
        binary.parent.mkdir(exist_ok=True, parents=True)
        binary.write_bytes(extract_text_section(elf))
        return binary

    keys = [(Path(kernel["source"]), kernel["core_type"]) for kernel in kernels]
    pending = [key for key in dict.fromkeys(keys) if key not in compiled]
    with compile_worker_budget(jobs), ThreadPoolExecutor(max_workers=jobs) as pool:
        compiled.update(zip(pending, list(pool.map(compile_kernel, pending))))
    binaries = [compiled[key] for key in keys]
    assemble(tools, orchestration, bundle, expected_signature, kernels, binaries)
    tasks_count, executions, _ = EXPECTED_COUNTS[name]
    emitted = sum(row["block_num"] * sum(k >= 0 for k in row["kernel_ids"]) for row in stages)
    if emitted != executions:
        raise ValueError("Prepared task stages do not account for every expected execution")
    case = {
        "case": name,
        "device_count": 1,
        "runtime": RUNTIME,
        "kernel_count": len(kernels),
        "source": {
            "tasks": tasks_count,
            "task_ids": list(range(tasks_count)) if name == DIAMOND else sorted(tasks),
            "executions": executions,
            "stages": stages,
        },
        "validation": {
            "kind": "analytical" if name == DIAMOND else "frozen_forward",
            "reference_count": len(references),
            "reference_files": references,
        },
    }
    if name == DIAMOND:
        case["source"]["edges"] = [[0, 1], [0, 2], [1, 3], [2, 3]]
    swa.save_json(bundle / "case.json", case)
    return bundle, case, fixture, kernels


def build(names, output, pto, jobs, lock):
    swa.select_simpler_source()
    pto = pto.resolve(strict=True)
    expected_pto = (swa.REPO / "pto_isa.pin").read_text(encoding="utf-8").strip()
    if (
        swa.git_head(pto) != expected_pto
        or subprocess.check_output(["git", "-C", pto, "status", "--porcelain"], text=True).strip()
    ):
        raise ValueError("PTO-ISA must be clean and match the selected Simpler checkout pin")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir()
    tools = output / "host"
    subprocess.run(
        ["cmake", "-S", HERE.parent / "swa", "-B", tools, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
    )
    subprocess.run(
        [
            "cmake",
            "--build",
            tools,
            "--target",
            "native-runner",
            "replay",
            "record-tool",
            "adapt-plan",
            "--parallel",
            str(jobs),
        ],
        check=True,
    )
    build_identity = {
        "platform": "a6",
        "backend": "hscb",
        "route_verified": False,
        "simpler_commit": swa.git_head(swa.REPO),
        "pto_isa_commit": expected_pto,
        "source_lock_sha256": swa.sha256(HERE / "sources.json"),
        "source_revisions": lock["revisions"],
        "runner_sha256": swa.sha256(tools / "native-runner"),
    }
    failures = []
    with tempfile.TemporaryDirectory(prefix="preparing-", dir=output) as directory:
        compiled = {}
        for name in names:
            try:
                work = Path(directory) / name
                work.mkdir()
                bundle, case, fixture, kernels = build_case(name, lock, pto, tools, work, jobs, compiled)
                target = output
                if len(names) > 1:
                    target /= name
                    (target / "host").mkdir(parents=True)
                    shutil.copy2(tools / "native-runner", target / "host/native-runner")
                receipt = {
                    **case,
                    **build_identity,
                    "input_source": {"revision": fixture["source_revision"], "sha256": fixture["archive_sha256"]}
                    if fixture is not None
                    else {"seed": 11, "branch_steps": 0},
                    "synchronous_kernel_ids": [kernel["func_id"] for kernel in kernels],
                    "bundle_sha256": {
                        path.relative_to(bundle).as_posix(): swa.sha256(path)
                        for path in sorted(bundle.rglob("*"))
                        if path.is_file()
                    },
                }
                bundle.rename(target / "bundle")
                swa.save_json(target / "build.json", receipt)
                print(
                    f"Prepared {name}: {case['source']['executions']} members, "
                    f"{case['validation']['reference_count']} references",
                    flush=True,
                )
            except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
                if len(names) == 1:
                    raise
                failures.append(name)
                print(f"Preparation failed for {name}: {error}", file=sys.stderr, flush=True)
    if failures:
        raise RuntimeError("Could not prepare: " + ", ".join(failures))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=(*CASES, "all"))
    parser.add_argument("--output", type=Path, help="New directory for the host tools and prepared bundle")
    parser.add_argument("--pto-isa", type=Path, default=swa.REPO / "build/pto-isa")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--verify-only", action="store_true", help="Check frozen assets and references without CANN")
    args = parser.parse_args(argv)
    lock = swa.read_json(HERE / "sources.json")
    names = CASES if args.case == "all" else (args.case,)
    if args.verify_only:
        for name in lock["files"]:
            checked_asset(lock, name)
        with tempfile.TemporaryDirectory() as temp:
            for name in names:
                expected_case(name, lock, Path(temp) / name)
                print(f"{name}: verified fixture and reference coverage {EXPECTED_COUNTS[name]}")
        return
    if args.output is None or args.jobs < 1 or not os.environ.get("ASCEND_HOME_PATH"):
        parser.error("Build requires --output, positive --jobs and a loaded CANN SDK")
    build(names, args.output.resolve(), args.pto_isa, args.jobs, lock)


if __name__ == "__main__":
    main()
