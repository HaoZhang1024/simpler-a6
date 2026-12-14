#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Build the native A6 six-stage HSCB replay and its offline field executable."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hscb_smoke import HOST_ELF_MACHINES, HOST_RUNTIME, native_host_arch, verify_host_elf
from peer_ipc0 import fingerprint
from run_full_wave import HERE, REPO, RUNTIME, build_calendar_runtime, initial_and_expected

DEFAULT_HOST_ARCH = "x86_64"


def prepare_case(bundle, runner, host_arch):
    from simpler_setup import KernelCompiler, extract_text_section  # noqa: PLC0415

    compiler = KernelCompiler("a6")
    includes = compiler.get_orchestration_include_dirs(RUNTIME)

    def build_member(core):
        elf = compiler.compile_incore(
            str(HERE / "full_wave_mix_member.cpp"),
            core_type=core,
            pto_isa_root=str(REPO / "build/pto-isa"),
            extra_include_dirs=includes,
        )
        text = extract_text_section(elf)
        (bundle / f"{core}.bin").write_bytes(text)
        return text.alignment

    bundle.mkdir()
    with ThreadPoolExecutor(max_workers=3) as pool:
        host = pool.submit(compiler.compile_orchestration, RUNTIME, str(HERE / "full_wave_mix_chain.cpp"))
        members = [pool.submit(build_member, core) for core in ("aic", "aiv")]
        orchestration = bundle / "orchestration.so"
        orchestration.write_bytes(host.result())
        verify_host_elf(orchestration, host_arch)
        aic_alignment, aiv_alignment = (member.result() for member in members)
    # Both children execute a single synchronous store followed by dsb(DSB_DDR).
    (bundle / "kernels.txt").write_text(
        f'7 1 3 3 3 3 3 3\n2\n0 2 1 3 "aic.bin" align {aic_alignment} on_return\n'
        f'1 2 1 3 "aiv.bin" align {aiv_alignment} on_return\n'
    )
    subprocess.run(
        [runner, "--assemble-orchestration", "kernels.txt", "orchestration.so", "callable.bin"], cwd=bundle, check=True
    )
    initial, expected = initial_and_expected()
    inputs = ["DSV41_NATIVE_V1", "1 0", str(len(initial))]
    for i, words in enumerate(initial):
        name = f"input{i}.bin"
        (bundle / name).write_bytes(words.tobytes())
        inputs.append(f"DEVICE 7 {len(words) * words.itemsize} 1 {len(words)} RAW {name}")
    (bundle / "rank0.txt").write_text("\n".join([*inputs, "0", "VALIDATE_ZERO 0", ""]))
    (bundle / "reference").mkdir()
    for i, words in enumerate(expected, start=1):
        (bundle / "reference" / f"{i}.bin").write_bytes(words.tobytes())
    (bundle / "slice.txt").write_text("0 5\n")
    (bundle / "snapshot.txt").write_text("analytical\n")


def build_tools(host_arch):
    if host_arch not in HOST_ELF_MACHINES:
        raise ValueError(f"Unsupported package host architecture {host_arch!r}")
    actual = native_host_arch()
    system = platform.system()
    if actual != host_arch or system != "Linux":
        raise ValueError(
            f"Building a {host_arch} smoke package requires a native Linux {host_arch} host, got {system} {actual}"
        )

    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    root = build_calendar_runtime("hscb")
    receipt = verified_build(REPO, root, "hscb")
    files = {f"lib/{path}": root / "lib" / path for path in receipt["runtime_sha256"]}
    verify_host_elf(files[HOST_RUNTIME], host_arch)
    tools = REPO / "build/hscb-tools"
    subprocess.run(["cmake", "-S", HERE / "swa", "-B", tools, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"], check=True)
    subprocess.run(["cmake", "--build", tools, "--parallel", "4", "--target", "native-runner"], check=True)
    runner = tools / "native-runner"
    verify_host_elf(runner, host_arch)
    files["bin/native-runner"] = runner
    subprocess.run(["ctest", "--test-dir", tools, "-R", "^swa_callable_assembly$", "--output-on-failure"], check=True)
    identify = tools / "identify"
    subprocess.run(["bash", HERE / "cnt_probe/build.sh", REPO / "build/pto-isa", identify], check=True)
    for path in (identify / "cntnotify_probe", identify / "libcntnotify_probe.so"):
        verify_host_elf(path, host_arch)
        files[f"bin/{path.name}"] = path
    return root, receipt, files


def build(output, host_arch=DEFAULT_HOST_ARCH):
    if output.exists():
        raise FileExistsError(output)
    root, receipt, files = build_tools(host_arch)
    output.parent.mkdir(parents=True, exist_ok=True)
    runner = files["bin/native-runner"]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        prepare_case(stage / "bundle", runner, host_arch)
        files.update({p.relative_to(stage).as_posix(): p for p in (stage / "bundle").rglob("*") if p.is_file()})
        manifest = {
            "build": receipt,
            "host_arch": host_arch,
            "files": {k: fingerprint(v) for k, v in sorted(files.items())},
        }
        candidate = stage / "a6-hscb-smoke.pyz"
        module = "tests/support/a6_calendar"
        with zipfile.ZipFile(
            candidate, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, strict_timestamps=False
        ) as archive:
            for name, path in sorted(files.items()):
                archive.write(path, name)
            for name in ("hscb_smoke.py", "peer_ipc0.py", "run_full_wave.py"):
                archive.write(HERE / name, f"{module}/{name}")
            archive.writestr("package.json", json.dumps(manifest))
            archive.writestr(
                "__main__.py",
                "import sys\nfrom pathlib import Path\n"
                f"sys.path.insert(0, str(Path(sys.argv[0]).resolve() / '{module}'))\n"
                "from hscb_smoke import main\nraise SystemExit(main())\n",
            )
        subprocess.run([sys.executable, candidate, "--check"], cwd=stage, check=True)
        shutil.copyfile(candidate, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--host-arch",
        choices=HOST_ELF_MACHINES,
        default=DEFAULT_HOST_ARCH,
        help="native Linux host architecture for the package (default: %(default)s)",
    )
    args = parser.parse_args()
    build(args.output.resolve(), args.host_arch)
