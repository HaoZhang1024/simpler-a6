# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""A6 tooling updates can reuse a compatible binding and a verified runtime build."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from simpler._binding_revision import BindingNeedsBuild, check_binding_revision

from simpler_setup import pto_isa
from simpler_setup.a6_calendar_manifest import record_build, verified_build
from simpler_setup.runtime_builder import RuntimeBuilder, RuntimeCompiler, _runtime_source_stamp


@pytest.mark.parametrize("target", ["aicore", "aicpu"])
def test_a6_hbg_device_targets_include_pinned_pto_isa(tmp_path, monkeypatch, target):
    config_dir = tmp_path / "host_build_graph"
    pto = tmp_path / "pto-isa"
    monkeypatch.setattr(pto_isa, "ensure_pto_isa_root", lambda: str(pto))
    monkeypatch.setattr(RuntimeCompiler, "get_instance", lambda platform: object())
    layout = {target: {"include_dirs": ["runtime"], "source_dirs": [target]}}
    includes, sources = RuntimeBuilder("a6")._resolve_target_dirs(config_dir, layout, target)
    assert includes == [str(config_dir / "runtime"), str(pto / "include")]
    assert sources == [str(config_dir / target)]


def commit(root):
    subprocess.run(["git", "-C", str(root), "add", "CMakeLists.txt", "src", "docs"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@localhost",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "test inputs",
        ],
        check=True,
    )
    return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


@pytest.fixture
def checkout(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    header = tmp_path / "src/common/example.h"
    header.parent.mkdir(parents=True)
    header.write_text("struct Example { int field; };\n")
    (tmp_path / "CMakeLists.txt").write_text("project(example)\n")
    (tmp_path / "pto_isa.pin").write_text("pinned\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/handoff.md").write_text("before")
    return tmp_path, commit(tmp_path)


def test_binding_reuses_build_after_handoff_or_device_only_change(checkout):
    root, stamped = checkout
    binding = SimpleNamespace(__build_commit__=stamped, __file__="local native extension")
    (root / "docs/handoff.md").write_text("new result")
    device = root / "src/a5/runtime/kernel.cpp"
    device.parent.mkdir(parents=True)
    device.write_text("// device-only change\n")
    assert commit(root) != stamped
    check_binding_revision(binding, root, required=True)
    check_binding_revision(binding, root)
    (root / "src/common/example.h").write_text("struct Example { long field; };\n")
    with pytest.raises(BindingNeedsBuild, match="native inputs"):
        check_binding_revision(binding, root, required=True)


def test_binding_keeps_unknown_revision_and_untracked_native_inputs_unverified(checkout):
    root, stamped = checkout
    (root / "docs/handoff.md").write_text("new result")
    commit(root)
    binding = SimpleNamespace(__build_commit__="", __file__="local binding")
    with pytest.raises(BindingNeedsBuild):
        check_binding_revision(binding, root, required=True)
    binding.__build_commit__ = "f" * 40
    with pytest.raises(ImportError, match="Cannot verify") as unknown:
        check_binding_revision(binding, root, required=True)
    assert not isinstance(unknown.value, BindingNeedsBuild)
    (root / "src/common/new.h").write_text("struct Another {};\n")
    with pytest.raises(ImportError):
        check_binding_revision(SimpleNamespace(__build_commit__=stamped), root)


@pytest.fixture
def binaries(checkout):
    root, _ = checkout
    lib = root / "build/lib/a6"
    folder = lib / "onboard/host_build_graph"
    folder.mkdir(parents=True)
    paths = [
        folder / "libhost_runtime.so",
        folder / "libaicpu_kernel.so",
        folder / "aicore_kernel.o",
        lib / "dispatcher/libsimpler_aicpu_dispatcher.so",
    ]
    paths[-1].parent.mkdir()
    for path in paths:
        path.write_bytes(path.name.encode())
    stamp = _runtime_source_stamp(root) + ":pto-isa=pinned"
    for target in ("host", "aicpu", "aicore"):
        target_dir = root / "build/cache/a6/onboard/host_build_graph" / target
        target_dir.mkdir(parents=True)
        (target_dir / ".git_commit").write_text(stamp)
    return SimpleNamespace(host_path=paths[0], aicpu_path=paths[1], aicore_path=paths[2], dispatcher_path=paths[3])


def test_runtime_preserves_original_receipt_across_handoff_commit(checkout, binaries):
    root, original = checkout
    build = root / "build"
    record_build(root, build, "cntnotify", binaries, build / "cache")
    receipt = build / "a6-runtime.json"
    old = receipt.read_bytes()
    (root / "docs/handoff.md").write_text("new result")
    assert commit(root) != original
    assert verified_build(root, build, "cntnotify")["revision"] == original
    assert receipt.read_bytes() == old
    with pytest.raises(ValueError, match="backend"):
        verified_build(root, build, "gm-atomic")
    binaries.aicore_path.write_bytes(b"replaced image")
    with pytest.raises(ValueError, match="runtime_sha256"):
        verified_build(root, build, "cntnotify")
    assert receipt.read_bytes() == old


@pytest.mark.parametrize(
    ("path", "reason"), [("src/common/example.h", "runtime_source_sha256"), ("pto_isa.pin", "pto_isa_pin")]
)
def test_runtime_keeps_source_and_isa_checks(checkout, binaries, path, reason):
    root, _ = checkout
    build = root / "build"
    record_build(root, build, "cntnotify", binaries, build / "cache")
    (root / path).write_text("changed")
    with pytest.raises(ValueError, match=reason):
        verified_build(root, build, "cntnotify")


def test_mixed_build_stamps_preserve_previous_manifest(checkout, binaries):
    root, _ = checkout
    build = root / "build"
    record_build(root, build, "cntnotify", binaries, build / "cache")
    manifest = build / "a6-runtime.json"
    before = manifest.read_bytes()
    (build / "cache/a6/onboard/host_build_graph/aicore/.git_commit").write_text("other-generation")
    with pytest.raises(ValueError, match="aicore build inputs"):
        record_build(root, build, "cntnotify", binaries, build / "cache")
    assert manifest.read_bytes() == before


def test_standard_build_records_only_completed_cntnotify_outputs(checkout, binaries, monkeypatch):
    from simpler_setup import build_runtimes as br  # noqa: PLC0415 -- build entry configures source paths

    root, original = checkout
    built = binaries
    build = root / "build"
    receipt = build / "a6-runtime.json"

    class Builder:
        def __init__(self, platform):
            assert platform == "a6"

        def get_binaries(self, name, **options):
            assert name == "host_build_graph" and options["build"]
            if built is None:
                raise RuntimeError("compile failed")
            return built

    monkeypatch.setattr(br, "PROJECT_ROOT", root)
    monkeypatch.setattr(br, "RuntimeBuilder", Builder)
    monkeypatch.setattr(br, "discover_runtimes", lambda arch: ["host_build_graph"])
    monkeypatch.setattr(br, "platform_embeds_pto_isa", lambda platform: False)

    def build_one():
        br.build_all(build / "lib", build / "cache", ["a6"], only=["host_build_graph"])

    build_one()
    old = receipt.read_bytes()
    assert json.loads(old)["revision"] == original
    built = None
    with pytest.raises(RuntimeError, match="compile failed"):
        build_one()
    assert receipt.read_bytes() == old
    receipt.unlink()
    sibling = binaries.host_path.parent.with_name("host_build_graph-hscb")
    built = SimpleNamespace(host_path=sibling / "libhost_runtime.so")
    build_one()
    assert not receipt.exists()


def test_record_archive_after_docs_update_keeps_measured_revision(checkout, monkeypatch):
    root, original = checkout
    path = Path(__file__).resolve().parents[2] / "support/a6_calendar/yellow.py"
    spec = importlib.util.spec_from_file_location("yellow", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.REPO = root
    (root / "docs/handoff.md").write_text("updated handoff")
    assert commit(root) != original
    batch = root / "batch"
    batch.mkdir()
    state = {"revision": original, "pto_isa_pin": "pinned", "steps": {"chain": {"status": "ok"}}}
    receipt = batch / "feedback.json"
    receipt.write_text(json.dumps(state))
    monkeypatch.setattr(sys, "argv", ["yellow.py", "hscb", str(batch), "--result", str(root / "docs/handoff.md")])
    monkeypatch.setattr(module, "dispatch", lambda *_: pytest.fail("archived evidence must not run a device job"))
    assert module.main() == 0
    updated = json.loads(receipt.read_text())
    assert {k: updated[k] for k in state} == state
    assert len(updated["hscb"]["evidence"]) == 1
