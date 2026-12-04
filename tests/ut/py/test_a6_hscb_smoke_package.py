# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Exercise the A6 HSCB package's architecture checks without executing native code."""

import hashlib
import json
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

support = Path(__file__).resolve().parents[2] / "support/a6_calendar"
sys.path.insert(0, str(support))
try:
    import hscb_smoke as smoke
    import make_hscb_smoke as maker
finally:
    sys.path.pop(0)


RUNNER = "bin/native-runner"
HOST_RUNTIME = "lib/a6/onboard/host_build_graph/libhost_runtime.so"
HOST_FILES = (RUNNER, HOST_RUNTIME, "bin/cntnotify_probe", "bin/libcntnotify_probe.so", "bundle/orchestration.so")
DEVICE_FILES = {
    "lib/a6/onboard/host_build_graph/libaicpu_kernel.so": 183,
    "lib/a6/onboard/host_build_graph/aicore_kernel.o": 4137,
    "lib/a6/dispatcher/libsimpler_aicpu_dispatcher.so": 183,
}


def elf_header(machine):
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    header[16:18] = (3).to_bytes(2, "little")
    header[18:20] = machine.to_bytes(2, "little")
    header[20:24] = (1).to_bytes(4, "little")
    header[52:54] = (64).to_bytes(2, "little")
    return bytes(header)


def package(path, *, machine=62, target=None, overrides=None):
    machines = dict.fromkeys(HOST_FILES, machine) | DEVICE_FILES | (overrides or {})
    files = {name: elf_header(arch) for name, arch in machines.items()}
    files["bundle/callable.bin"] = b"callable"
    hashes = {name: hashlib.sha256(contents).hexdigest() for name, contents in files.items()}
    receipt = {
        "backend": "hscb",
        "runtime_sha256": {name.removeprefix("lib/"): hashes[name] for name in [HOST_RUNTIME, *DEVICE_FILES]},
    }
    manifest = {"build": receipt, "files": hashes}
    if target is not None:
        manifest["host_arch"] = target
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr("package.json", json.dumps(manifest))
    return receipt


def test_legacy_x86_package_infers_architecture_from_runner(tmp_path):
    archive = tmp_path / "legacy-x86.pyz"
    expected_receipt = package(archive)
    with patch("platform.machine", return_value="x86_64"):
        assert smoke.unpack(archive, tmp_path / "unpacked") == expected_receipt


def test_legacy_arm_package_reports_host_mismatch(tmp_path):
    archive = tmp_path / "legacy-arm.pyz"
    package(archive, machine=183)
    with patch("platform.machine", return_value="x86_64"), pytest.raises(ValueError, match="aarch64.*x86_64"):
        smoke.unpack(archive, tmp_path / "unpacked")


@pytest.mark.parametrize("artifact", [*HOST_FILES, "bundle/libextra_probe.so"])
def test_mixed_package_rejects_each_arm_host_elf(tmp_path, artifact):
    archive = tmp_path / "mixed.pyz"
    package(archive, target="x86_64", overrides={artifact: 183})
    with patch("platform.machine", return_value="x86_64"), pytest.raises(ValueError, match=Path(artifact).name):
        smoke.unpack(archive, tmp_path / "unpacked")


def test_verify_extracted_arm_package_refuses_to_start_runner_on_x86(tmp_path):
    archive = tmp_path / "arm.pyz"
    dest = tmp_path / "unpacked"
    package(archive, machine=183, target="aarch64")
    with patch("platform.machine", return_value="aarch64"):
        smoke.unpack(archive, dest)
    with patch("platform.machine", return_value="x86_64"), patch.object(smoke.subprocess, "check_output") as runner:
        with pytest.raises(ValueError, match="aarch64.*x86_64"):
            smoke.verify_bundle(dest)
        runner.assert_not_called()


def test_default_field_build_refuses_arm_host_before_starting_build(tmp_path):
    output = tmp_path / "new" / "field.pyz"
    with (
        patch("platform.machine", return_value="aarch64"),
        patch("platform.system", return_value="Linux"),
        patch.object(maker, "build_calendar_runtime") as build_runtime,
        pytest.raises(ValueError, match="x86_64.*aarch64"),
    ):
        maker.build(output)
    build_runtime.assert_not_called()
    assert not output.parent.exists()


def test_linux_runner_is_not_executed_on_a_matching_windows_cpu(tmp_path):
    archive = tmp_path / "field.pyz"
    dest = tmp_path / "unpacked"
    package(archive, target="x86_64")
    with (
        patch("platform.machine", return_value="AMD64"),
        patch("platform.system", return_value="Windows"),
        patch.object(smoke.subprocess, "check_output") as runner,
    ):
        smoke.unpack(archive, dest)
        with pytest.raises(ValueError, match="requires Linux"):
            smoke.verify_bundle(dest)
        runner.assert_not_called()
