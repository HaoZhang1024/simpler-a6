#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compile and disassemble local IPC intrinsics for A6. All operations are offline."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

OPERATIONS = {
    "read_ipc0": "long long read_ipc0() { return get_ipc_reg_0(); }",
    "write_ipc0": "void write_ipc0(long long value) { set_ipc_reg_0(value); }",
    "write_ipc4": "void write_ipc4(long long value) { set_ipc_reg_4(value); }",
}


def compile_operation(compiler, objdump, target, name, output):
    source = output / f"{name}.cpp"
    source.write_text(f'extern "C" __aicore__ __attribute__((noinline, used)) {OPERATIONS[name]}\n', encoding="utf-8")
    obj = output / f"{name}.o"
    result = subprocess.run(
        [
            compiler,
            "-xcce",
            "-O2",
            "-std=c++17",
            "--cce-aicore-only",
            f"--cce-aicore-arch={target}",
            "-c",
            source,
            "-o",
            obj,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode:
        (output / f"{name}.log").write_text(result.stderr, encoding="utf-8")
        errors = [line for line in result.stderr.splitlines() if "error:" in line.lower()]
        return {"status": "compile_error", "diagnostic": (errors or result.stderr.splitlines())[:2]}
    assembly = subprocess.check_output([objdump, "-d", obj], text=True, timeout=30)
    (output / f"{name}.asm").write_text(assembly, encoding="utf-8")
    symbol = re.search(rf"<{name}(?:\$local)?>:", assembly)
    body = assembly[symbol.end() :].split("\n\n", 1)[0] if symbol else ""
    instructions = [" ".join(m.group().split()) for m in re.finditer(r"\bMOV[ \t]+[^\r\n]*IPC[^\r\n]*", body)]
    expected = {
        "read_ipc0": r"MOV X\d+, IPC_REG_0",
        "write_ipc0": r"MOV IPC_REG_0, X\d+",
        "write_ipc4": r"MOV IPC_REG_4, X\d+",
    }[name]
    local_mov = len(instructions) == 1 and re.fullmatch(expected, instructions[0]) is not None
    return {"status": "local_register_mov" if local_mov else "inspect_assembly", "ipc_instructions": instructions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, default=os.environ.get("ASCEND_HOME_PATH"), help="CANN installation root")
    parser.add_argument("--output", type=Path, required=True, help="New directory for disassembly and feedback.json")
    args = parser.parse_args()
    if args.sdk is None:
        parser.error("Use --sdk or source the installed CANN environment")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"status": "incomplete", "hardware_executed": False, "targets": {}}
    try:
        sdk = args.sdk.resolve(strict=True)
        compiler = (sdk / "bin/ccec").resolve(strict=True)
        objdump = next(
            (
                p
                for p in (
                    compiler.with_name("llvm-objdump"),
                    sdk / "ccec_compiler/bin/llvm-objdump",
                    sdk / "aarch64-linux/ccec_compiler/bin/llvm-objdump",
                    sdk / "x86_64-linux/ccec_compiler/bin/llvm-objdump",
                )
                if p.is_file()
            ),
            None,
        )
        if objdump is None:
            raise FileNotFoundError("Cannot find the CANN llvm-objdump in the selected SDK")
        report["compiler"] = subprocess.check_output([compiler, "--version"], text=True, timeout=30).splitlines()[0]
        for target in ("dav-920r1-vec", "dav-920r1-cube"):
            directory = output / target
            directory.mkdir()
            report["targets"][target] = {
                name: compile_operation(compiler, objdump, target, name, directory) for name in OPERATIONS
            }
        if all(
            record["status"] == "local_register_mov"
            for results in report["targets"].values()
            for record in results.values()
        ):
            report["status"] = "local_instructions_checked"
    except (OSError, subprocess.SubprocessError) as exc:
        report["error"] = str(exc)
    receipt = output / "feedback.json"
    receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{report['status']}: {receipt}")
    return int(report["status"] == "incomplete")


if __name__ == "__main__":
    raise SystemExit(main())
