#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Rebuild the frozen 007 SWA callable for A6 HBG without accessing a device."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
FIXTURES = HERE / "fixtures"
KERNELS = HERE / "kernels"
EXPECTED_EXECUTIONS = 645
EXPECTED_REFERENCES = 25
PARTITIONS = {8: 5, 12: 54, 22: 48, 30: 54, 33: 54, 34: 54}


def select_simpler_source():
    sys.path.insert(0, str(HERE.parent))
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_head(directory):
    return subprocess.check_output(["git", "-C", directory, "rev-parse", "HEAD"], text=True).strip()


def verify_fixture(destination=None):
    fixture = read_json(FIXTURES / "fixture.json")
    archive = FIXTURES / "swa.tar.xz"
    if sha256(archive) != fixture["archive_sha256"]:
        raise ValueError("The frozen SWA archive differs from its manifest")
    if sha256(FIXTURES / "tasks.tsv") != fixture["source"]["task_table_sha256"]:
        raise ValueError("The frozen SWA task table differs from its manifest")
    hashes = fixture["files"]
    if sum(name.startswith("reference/") for name in hashes) != EXPECTED_REFERENCES:
        raise ValueError("The frozen SWA reference set is incomplete")
    with tarfile.open(archive, "r:xz") as tar:
        members = tar.getmembers()
        if sorted(member.name for member in members) != sorted(hashes):
            raise ValueError("The frozen SWA member list differs from its manifest")
        for member in members:
            name = PurePosixPath(member.name)
            if not member.isfile() or name.is_absolute() or ".." in name.parts or "\\" in member.name:
                raise ValueError(f"Invalid SWA archive member {member.name!r}")
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError(f"Missing SWA archive payload {member.name!r}")
            payload = stream.read()
            if hashlib.sha256(payload).hexdigest() != hashes[member.name]:
                raise ValueError(f"Invalid SWA payload checksum for {member.name!r}")
            if destination is not None:
                target = destination.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
    return fixture


def describe(command):
    return json.loads(subprocess.check_output(command, text=True))


def selected_tasks(manifest):
    names = {item["name"]: item["func_id"] for item in manifest["kernels"]}
    tasks = {}
    for row in (FIXTURES / "tasks.tsv").read_text(encoding="utf-8").splitlines():
        if row.startswith("#"):
            continue
        task, functions, mask, blocks, deferred = row.split()
        if int(deferred):
            raise ValueError(f"Unexpected deferred task {task}")
        ids = iter(names[kernel] for kernel in functions.split("+"))
        slots = [next(ids) if int(mask) & (1 << lane) else -1 for lane in range(3)]
        if next(ids, None) is not None:
            raise ValueError(f"Unexpected MIX slots for task {task}")
        tasks[int(task)] = (int(blocks), slots)
    return tasks


def adapt_plan(tools, bundle, source_tasks):
    plan = bundle / "plan-rank0.bin"
    tool = tools / "record-tool"
    before = describe([tool, "--records-json", plan])
    selected = {
        record["id"]: (record["blocks"], record["kernels"])
        for record in before
        if record["op"] == 2 and min(source_tasks) <= record["id"] <= max(source_tasks)
    }
    if selected != source_tasks:
        raise ValueError("The captured SWA plan differs from its task table")
    converted = plan.with_suffix(".a6")
    subprocess.run([tools / "adapt-plan", plan, converted, "--five-block-t0"], check=True)
    expected = [
        {**record, "blocks": PARTITIONS[record["id"]], "kernels": [*record["kernels"][:2], -1]}
        if record["op"] == 2 and record["id"] in PARTITIONS
        else record
        for record in before
    ]
    if describe([tool, "--records-json", converted]) != expected:
        raise ValueError("The A6 plan changed fields outside the frozen partition changes")
    converted.replace(plan)
    tasks = {
        str(task): {"blocks": PARTITIONS.get(task, blocks), "kernels": [*slots[:2], -1]}
        for task, (blocks, slots) in source_tasks.items()
    }
    executions = sum(task["blocks"] * sum(kernel >= 0 for kernel in task["kernels"]) for task in tasks.values())
    if executions != EXPECTED_EXECUTIONS:
        raise ValueError(f"Expected {EXPECTED_EXECUTIONS} A6 worker executions, got {executions}")
    return tasks


def compile_kernels(manifest, pto, location, jobs):
    from simpler_setup.elf_parser import extract_text_section  # noqa: PLC0415
    from simpler_setup.kernel_compiler import KernelCompiler  # noqa: PLC0415

    compiler = KernelCompiler("a6")
    includes = compiler.get_orchestration_include_dirs("host_build_graph")
    location.mkdir()

    def compile_one(kernel):
        binary = extract_text_section(
            compiler.compile_incore(
                str(KERNELS / kernel["source"]),
                core_type=kernel["core_type"],
                pto_isa_root=str(pto),
                extra_include_dirs=[*includes, *(str(KERNELS / item) for item in kernel["include_dirs"])],
            )
        )
        target = location / f"kernel-{kernel['func_id']}.bin"
        target.write_bytes(binary)
        print(f"Compiled {kernel['func_id']} {kernel['name']} ({len(binary)} bytes)", flush=True)
        return target

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(compile_one, manifest["kernels"]))


def assemble_callable(tools, bundle, manifest, files):
    runner = tools / "native-runner"
    callable_path = bundle / "callable.bin"
    captured = describe([runner, "--describe-callable", callable_path])
    source_kernels = {item["id"]: item["signature"] for item in captured["kernels"]}
    kernels = manifest["kernels"]
    signature = captured["signature"]
    extras = len(read_json(bundle / "case.json")["ranks"][0]["boundary_buffers"])
    if signature != manifest["entry_signature"] + [3] * extras or any(
        source_kernels[kernel["func_id"]] != kernel["signature"] for kernel in kernels
    ):
        raise ValueError("The captured SWA callable signatures changed")

    def row(values):
        return f"{len(values)} " + " ".join(map(str, values))

    assembly = bundle.parent / "assembly.txt"
    assembly.write_text(
        "\n".join(
            [row(signature), str(len(kernels))]
            + [
                f"{kernel['func_id']} {row(kernel['signature'])} {json.dumps(str(path), ensure_ascii=False)}"
                for kernel, path in zip(kernels, files)
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    subprocess.run([runner, "--assemble-orchestration", assembly, tools / "libreplay.so", callable_path], check=True)
    layout = describe([runner, "--describe-layout", callable_path])
    snapshot = callable_path.read_bytes()
    for entry, path in zip(layout["kernels"], files):
        offset, size = entry.pop("binary_offset"), entry.pop("binary_size")
        if snapshot[offset : offset + size] != path.read_bytes():
            raise ValueError("The assembled SWA callable differs from compiled A6 instructions")
    if layout != {
        "signature": signature,
        "kernels": [{"id": k["func_id"], "signature": k["signature"], "completes_on_return": False} for k in kernels],
    }:
        raise ValueError("The assembled SWA callable has incorrect signatures or completion declarations")


def build(args):
    select_simpler_source()
    pto = args.pto_isa.resolve()
    pto_commit = git_head(pto)
    if pto_commit != (REPO / "pto_isa.pin").read_text(encoding="utf-8").strip():
        raise ValueError("PTO-ISA must match the current Simpler pin")
    if subprocess.check_output(["git", "-C", pto, "status", "--porcelain"], text=True).strip():
        raise ValueError("PTO-ISA checkout has local changes")
    build_dir = args.build_dir.resolve()
    build_dir.parent.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir()
    tools = build_dir / "host"
    subprocess.run(
        ["cmake", "-S", HERE, "-B", tools, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
    )
    subprocess.run(["cmake", "--build", tools, "--parallel", str(args.jobs)], check=True)

    with tempfile.TemporaryDirectory(prefix="bundle-", dir=build_dir) as directory:
        bundle = Path(directory) / "replay"
        fixture = verify_fixture(bundle)
        manifest = read_json(KERNELS / "manifest.json")
        tasks = adapt_plan(tools, bundle, selected_tasks(manifest))
        files = compile_kernels(manifest, pto, build_dir / "kernels", args.jobs)
        assemble_callable(tools, bundle, manifest, files)
        case_path = bundle / "case.json"
        case = read_json(case_path)
        case["source"]["executions"] = EXPECTED_EXECUTIONS
        save_json(case_path, case)
        bundle.rename(build_dir / "bundle")
    bundle = build_dir / "bundle"
    save_json(
        build_dir / "build.json",
        {
            "platform": "a6",
            "runtime": "host_build_graph",
            "case": "swa",
            "simpler_commit": git_head(REPO),
            "fixture_source": manifest["source_commit"],
            "fixture_sha256": fixture["archive_sha256"],
            "pto_isa_commit": pto_commit,
            "references": EXPECTED_REFERENCES,
            "executions": EXPECTED_EXECUTIONS,
            "source_tasks": tasks,
            "runner_sha256": sha256(tools / "native-runner"),
            "callable_sha256": sha256(bundle / "callable.bin"),
            "plan_sha256": sha256(bundle / "plan-rank0.bin"),
        },
    )
    print(f"Prepared A6 SWA with {EXPECTED_EXECUTIONS} worker executions at {build_dir}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-fixture", action="store_true", help="Check frozen inputs without CANN")
    parser.add_argument("--pto-isa", type=Path)
    parser.add_argument("--build-dir", type=Path, help="New output directory for the built replay")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.verify_fixture:
        verify_fixture()
        print(f"SWA fixture, task table, and {EXPECTED_REFERENCES} reference buffers verified")
        return
    if args.pto_isa is None or args.build_dir is None or args.jobs < 1:
        parser.error("Preparing SWA requires --pto-isa, --build-dir, and positive --jobs")
    if not os.environ.get("ASCEND_HOME_PATH"):
        parser.error("Load the CANN SDK before preparing SWA")
    build(args)


if __name__ == "__main__":
    main()
