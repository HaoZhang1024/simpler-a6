# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""CTest check for native callable assembly without a device or compiled kernels."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from prepare import assemble_callable, describe


def check_assembly(runner, work):
    orchestration = work / "libreplay.so"
    orchestration.write_bytes(b"orchestration")
    files = [work / "kernel one.bin", work / "kernel two.bin"]
    code = [b"first kernel", b"second kernel"]
    for path, binary in zip(files, code):
        path.write_bytes(binary)
    manifest = work / "input.txt"
    bundle = work / "bundle"
    bundle.mkdir()
    (bundle / "case.json").write_text('{"ranks":[{"boundary_buffers":[]}]}', encoding="utf-8")
    unmarked = bundle / "callable.bin"
    marked = work / "marked.bin"
    rejected = work / "rejected.bin"
    paths = [f"5 1 1 {json.dumps(str(files[0]))}", f"9 1 2 {json.dumps(str(files[1]))}"]
    rows = [f"{path} align 16" for path in paths]
    manifest.write_text(f"1 3\n2\n{paths[0]}\n{rows[1]}\n", encoding="utf-8")
    result = subprocess.run(
        [runner, "--assemble-orchestration", manifest, orchestration, rejected], capture_output=True, check=False
    )
    assert result.returncode != 0 and b"Missing kernel text alignment" in result.stderr
    assert not rejected.exists()
    manifest.write_text(f"1 3\n2\n{rows[0]}\n{rows[1]}\n", encoding="utf-8")
    subprocess.run([runner, "--assemble-orchestration", manifest, orchestration, unmarked], check=True)

    assemble_callable(
        work,
        bundle,
        {
            "entry_signature": [3],
            "kernels": [
                {"func_id": 5, "signature": [1]},
                {"func_id": 9, "signature": [2]},
            ],
        },
        [(path, 16) for path in files],
    )

    manifest.write_text(f"1 3\n2\n{rows[0]} on_return\n{rows[1]}", encoding="utf-8")
    subprocess.run([runner, "--assemble-orchestration", manifest, orchestration, marked], check=True)
    original_layout = describe([runner, "--describe-layout", unmarked])
    marked_layout = describe([runner, "--describe-layout", marked])
    assert [item["completes_on_return"] for item in original_layout["kernels"]] == [False, False]
    assert [item["completes_on_return"] for item in marked_layout["kernels"]] == [True, False]
    original_bytes = unmarked.read_bytes()
    marked_bytes = marked.read_bytes()
    assert len(original_bytes) == len(marked_bytes)
    for original, declared, binary in zip(original_layout["kernels"], marked_layout["kernels"], code):
        offset, size = declared["binary_offset"], declared["binary_size"]
        assert (offset, size) == (original["binary_offset"], original["binary_size"])
        assert marked_bytes[offset : offset + size] == original_bytes[offset : offset + size] == binary

    repacked = work / "repacked.bin"
    subprocess.run([runner, "--repack-orchestration", marked, orchestration, repacked], check=True)
    assert repacked.read_bytes() == marked_bytes

    aligned = work / "aligned.bin"
    manifest.write_text(f"1 3\n2\n{paths[0]} align 256 on_return\n{paths[1]} align 512\n", encoding="utf-8")
    subprocess.run([runner, "--assemble-orchestration", manifest, orchestration, aligned], check=True)
    children = describe([runner, "--describe-layout", aligned])["kernels"]
    for child, alignment in zip(children, (256, 512)):
        assert child["binary_offset"] % alignment == 0
    assert children[0]["completes_on_return"] is True
    changed = bytearray(aligned.read_bytes())
    changed[children[0]["binary_offset"]] ^= 1
    aligned.write_bytes(changed)
    assert describe([runner, "--describe-layout", aligned])["kernels"][0]["completes_on_return"] is False

    for suffix in (" on_returns", " on_return on_return", " on_return extra", "\nextra", "\n0"):
        manifest.write_text(f"1 3\n2\n{rows[0]}\n{rows[1]}{suffix}\n", encoding="utf-8")
        result = subprocess.run(
            [runner, "--assemble-orchestration", manifest, orchestration, rejected],
            check=False,
            capture_output=True,
        )
        assert result.returncode != 0, suffix
        assert not rejected.exists(), suffix


if __name__ == "__main__":
    runner = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        (work / "native-runner").symlink_to(runner)
        check_assembly(work / "native-runner", work)
