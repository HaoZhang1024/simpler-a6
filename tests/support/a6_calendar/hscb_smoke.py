#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run the packaged HSCB calendar on the allocated A6 with the installed CANN."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from contextlib import contextmanager
from itertools import accumulate
from pathlib import Path, PurePosixPath

from peer_ipc0 import fingerprint, identify_board, read_json, run_native
from run_full_wave import EXECUTIONS, RUNTIME, STAGES, initial_and_expected, measure_swimlane

HOST_ELF_MACHINES = {"x86_64": 62, "aarch64": 183}
NATIVE_RUNNER = "bin/native-runner"
HOST_RUNTIME = "lib/a6/onboard/host_build_graph/libhost_runtime.so"
HOST_ARTIFACTS = (
    NATIVE_RUNNER,
    HOST_RUNTIME,
    "bin/cntnotify_probe",
    "bin/libcntnotify_probe.so",
    "bundle/orchestration.so",
)
DEVICE_ARTIFACTS = {
    "lib/a6/dispatcher/libsimpler_aicpu_dispatcher.so",
    "lib/a6/onboard/host_build_graph/libaicpu_kernel.so",
    "lib/a6/onboard/host_build_graph/aicore_kernel.o",
}


def native_host_arch():
    machine = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)


def _host_elf_arch(path):
    with path.open("rb") as stream:
        header = stream.read(64)
    if len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError(f"Expected a 64-bit little-endian host ELF: {path}")
    machine = int.from_bytes(header[18:20], "little")
    for arch, elf_machine in HOST_ELF_MACHINES.items():
        if machine == elf_machine:
            return arch
    raise ValueError(f"Unsupported host ELF e_machine={machine}: {path}")


def verify_host_elf(path, host_arch):
    actual = _host_elf_arch(path)
    if actual != host_arch:
        raise ValueError(f"Host ELF {path} is {actual}, expected {host_arch}")


def _verify_package_host(files, host_arch=None):
    for name in HOST_ARTIFACTS:
        if name not in files:
            raise ValueError(f"Missing host artifact {name}")
    if host_arch is None:
        host_arch = _host_elf_arch(files[NATIVE_RUNNER])
    for name, path in files.items():
        library = path.name.endswith(".so") or ".so." in path.name
        if name not in DEVICE_ARTIFACTS and (name.startswith("bin/") or library):
            verify_host_elf(path, host_arch)
    actual = native_host_arch()
    if host_arch != actual:
        raise ValueError(f"HSCB smoke package targets {host_arch}, but this host is {actual}. Use a {actual} package.")


def unpack(archive, dest):
    with zipfile.ZipFile(archive) as packed:
        manifest = json.loads(packed.read("package.json"))
        receipt = manifest["build"]
        if receipt["backend"] != "hscb" or len(receipt["runtime_sha256"]) != 4:
            raise ValueError("Expected four A6 HSCB runtime artifacts")
        host_arch = manifest.get("host_arch")
        if "host_arch" in manifest and (not isinstance(host_arch, str) or host_arch not in HOST_ELF_MACHINES):
            raise ValueError(f"Invalid package host_arch {host_arch!r}")
        files = {}
        for name, digest in manifest["files"].items():
            rel = PurePosixPath(name)
            if len(rel.parts) < 2 or rel.parts[0] not in ("bin", "bundle", "lib") or ".." in rel.parts or "\\" in name:
                raise ValueError(f"Invalid artifact path {name}")
            path = dest / rel
            path.parent.mkdir(exist_ok=True, parents=True)
            with packed.open(name) as source, path.open("xb") as output:
                shutil.copyfileobj(source, output)
            if fingerprint(path) != digest:
                raise ValueError(f"Damaged artifact {name}")
            if rel.parts[0] == "bin":
                path.chmod(0o700)
            files[name] = path
        for name, digest in receipt["runtime_sha256"].items():
            if manifest["files"].get(f"lib/{name}") != digest:
                raise ValueError(f"Runtime differs from its build receipt: {name}")
        _verify_package_host(files, host_arch)
    return receipt


def verify_bundle(dest):
    files = {
        path.relative_to(dest).as_posix(): path
        for folder in ("bin", "bundle", "lib")
        for path in (dest / folder).rglob("*")
        if path.is_file()
    }
    _verify_package_host(files)
    if platform.system() != "Linux":
        raise ValueError(f"The native A6 runner requires Linux, got {platform.system()}")
    bundle = dest / "bundle"
    data = (bundle / "callable.bin").read_bytes()
    runner = dest / NATIVE_RUNNER
    layout = json.loads(subprocess.check_output([runner, "--describe-layout", bundle / "callable.bin"]))
    if layout["signature"] != [1] + [3] * 6 or len(layout["kernels"]) != 2:
        raise ValueError("Expected one input, six writable outputs and two registered kernels")
    for i, (child, core) in enumerate(zip(layout["kernels"], ("aic", "aiv"))):
        offset, size = child["binary_offset"], child["binary_size"]
        binary = (bundle / f"{core}.bin").read_bytes()
        if (
            child["id"] != i
            or child["signature"] != [1, 3]
            or child["completes_on_return"] is not True
            or size != len(binary)
            or not size
            or data[offset : offset + size] != binary
        ):
            raise ValueError(f"Wrong completion declaration or executable for {core}")
    initial, expected = initial_and_expected()
    for i, value in enumerate(initial):
        if (bundle / f"input{i}.bin").read_bytes() != value.tobytes():
            raise ValueError(f"Wrong input {i}")
    for i, value in enumerate(expected, 1):
        if (bundle / f"reference/{i}.bin").read_bytes() != value.tobytes():
            raise ValueError(f"Wrong reference or padding for t{i - 1}")


@contextmanager
def device_lock():
    import fcntl  # noqa: PLC0415

    lock = Path("/tmp/a6-device.lock")
    # flock(1) can pass its already-locked open file description to its child.
    for file in Path("/proc/self/fd").iterdir():
        try:
            same = file.samefile(lock)
        except FileNotFoundError:
            continue
        if same:
            fcntl.flock(int(file.name), fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
            return
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def verify_round(path):
    span = measure_swimlane(path, require_completion_events=False)
    raw = read_json(path)
    events = raw["calendar_task_events"]
    rows = events["records"]
    epoch = raw["aicore_tasks"][0][6]
    members = [blocks * len(roles) for blocks, roles in STAGES]
    expected = {(i, 0, target) for i, target in enumerate(accumulate(members[:-1]), 1)}
    waits = {(r["task_id"], r["group"], r["threshold"]) for r in rows if r["kind"] == "hscb_wait_satisfied"}
    ends = Counter(r["task_id"] for r in rows if r["kind"] == "kernel_end")
    terminal = events.get("hscb_terminal")
    if (
        raw["metadata"].get("platform") != "a6"
        or events["dropped"] != 0
        or events.get("unmatched_deferred_updates") != 0
        or any(r["run_epoch"] != epoch for r in rows)
        or ends != dict(enumerate(members))
    ):
        raise ValueError(f"Incomplete A6 L2 {path}: kernel_end={ends}, dropped={events['dropped']}")
    if (
        events.get("hscb_group_count") != 1
        or waits != expected
        or terminal != [{"task_id": 5, "group": 0, "target": EXECUTIONS, "observed": EXECUTIONS}]
    ):
        raise ValueError(f"HSCB route mismatch in {path}: waits={sorted(waits)}, terminal={terminal}")
    lifecycle = raw["aicpu_lifecycle_records"]
    if not any(r.get("sinks_observed_cycles", 0) > 0 for r in lifecycle):
        raise ValueError(f"Missing AICPU sink observation in {path}")
    return {
        "epoch": epoch,
        "members": members,
        "waits": sorted(waits),
        "terminal": terminal,
        "gaps_us": span["handoff_us"],
        "layout": span["placement_sha256"],
        "aicpu_observed_sink": True,
    }


def runs(package, output, feedback, save):
    with device_lock():
        board = identify_board(package / "bin/cntnotify_probe")
        feedback["board"] = board
        save()
        for process, rounds in (("replay", 2), ("fresh", 1)):
            run = {"process": process, "rounds": rounds, "captures": []}
            feedback["runs"].append(run)
            save()
            folder = output / process
            native_error = None
            try:
                run["result"] = run_native(
                    package / "bin/native-runner",
                    package / "bundle",
                    package / "lib/a6/onboard",
                    RUNTIME,
                    board["device"],
                    folder,
                    level=2,
                    warmup=0,
                    rounds=rounds,
                )
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                native_error = exc
                run["native_error"] = str(exc)
                save()
            for i in range(rounds):
                paths = list((folder / f"rank0/run{i}").glob("chip_swimlane_records*.json"))
                if len(paths) == 1:
                    try:
                        run["captures"].append(verify_round(paths[0]))
                    except (ValueError, KeyError) as exc:
                        run["trace_error"] = str(exc)
                        save()
                        raise native_error or exc
                    save()
            if native_error is not None:
                raise native_error
            if len(run["captures"]) != rounds:
                raise ValueError(f"{process} returned {len(run['captures'])}/{rounds} L2 captures")


def failure_log_lines(output):
    logs = {}
    markers = (
        "a6 hscb:",
        "hscb groups=",
        "cntnotify bind",
        "lane reported",
        "no progress",
        "timeout",
        "retirement",
        "ez9999",
    )
    for log in sorted(output.rglob("*.log")):
        try:
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 65536))
                lines = stream.read().decode(errors="replace").splitlines()
        except OSError:
            continue
        if log.name != "console.log":
            lines = [line for line in lines if any(token in line.lower() for token in markers)]
        if lines:
            logs[str(log.relative_to(output))] = [line[-500:] for line in lines[-5:]]
        if len(logs) == 8:
            break
    return logs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify native runner, binaries and data on CPU only")
    parser.add_argument(
        "--output", type=Path, help="New results directory (default: hscb-* under the current directory)"
    )
    args = parser.parse_args()
    archive = Path(sys.argv[0]).resolve()
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
    else:
        output = Path(tempfile.mkdtemp(prefix="hscb-", dir=Path.cwd())).resolve()
    report = {"status": "checking_package", "runs": []}
    result = output / "feedback.json"

    def save():
        tmp = result.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        tmp.replace(result)

    print(f"Results: {result}", flush=True)
    save()
    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            package = Path(tmp)
            receipt = unpack(archive, package)
            report.update(
                revision=receipt["revision"],
                pto_isa=receipt["pto_isa_pin"],
                runtime=receipt["runtime_sha256"],
                host_arch=native_host_arch(),
            )
            verify_bundle(package)
            if args.check:
                report["status"] = "offline_pass"
            else:
                report["status"] = "running"
                save()
                runs(package, output, report, save)
                report["status"] = "a6_pass"
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        report.update(status="failed", error=str(exc))
        report["log_lines"] = failure_log_lines(output)
        print(f"Failed: {exc}", file=sys.stderr)
    save()
    print(f"{report['status']}  {result}", flush=True)
    return int(report["status"] == "failed")
