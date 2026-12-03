# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

"""Build receipts for the A6 calendar runtimes used by the six-stage replay."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

from .runtime_builder import _runtime_source_stamp


def _runtime_files(root):
    directory = root / "lib/a6/onboard/host_build_graph"
    return (
        directory / "libhost_runtime.so",
        directory / "libaicpu_kernel.so",
        directory / "aicore_kernel.o",
        root / "lib/a6/dispatcher/libsimpler_aicpu_dispatcher.so",
    )


def _identity(repo, root, backend):
    hashes = {}
    for path in _runtime_files(root):
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Missing or nonlocal A6 runtime artifact: {path}")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[path.relative_to(root / "lib").as_posix()] = digest.hexdigest()
    return {
        "backend": backend,
        "pto_isa_pin": (repo / "pto_isa.pin").read_text().strip(),
        "runtime_source_sha256": _runtime_source_stamp(repo),
        "runtime_sha256": hashes,
    }


def record_build(repo: Path, root: Path, backend: str, binaries, cache_dir: Path):
    """Record only the four outputs returned by a successful build of this variant."""
    actual = (binaries.host_path, binaries.aicpu_path, binaries.aicore_path, binaries.dispatcher_path)
    if any(p is None or Path(p).absolute() != expected for p, expected in zip(actual, _runtime_files(root))):
        raise ValueError(f"Build outputs do not match the {backend} A6 calendar in {root}")
    manifest = _identity(repo, root, backend)
    # RuntimeBuilder stamps each target with its source and ISA inputs before compilation.
    # A concurrent source edit must not certify the previous binaries as a build of that edit.
    build_stamp = f"{manifest['runtime_source_sha256']}:pto-isa={manifest['pto_isa_pin']}"
    cache = cache_dir / "a6/onboard/host_build_graph"
    for target in ("host", "aicpu", "aicore"):
        if (cache / target / ".git_commit").read_text().strip() != build_stamp:
            raise ValueError(f"{target} build inputs differ from the A6 source or PTO pin; manifest preserved")
    manifest["revision"] = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    f = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix="a6-runtime-", delete=False)
    temporary = Path(f.name)
    try:
        with f:
            f.write(json.dumps(manifest, indent=2) + "\n")
        temporary.replace(root / "a6-runtime.json")
    finally:
        temporary.unlink(missing_ok=True)


def verified_build(repo: Path, root: Path, backend: str):
    path = root / "a6-runtime.json"
    if not path.is_file():
        raise ValueError(f"Missing build manifest for {backend}: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    revision = manifest.get("revision") if isinstance(manifest, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise ValueError(f"Missing build revision in {path}")
    expected = _identity(repo, root, backend)
    changed = [key for key, value in expected.items() if manifest.get(key) != value]
    if changed:
        raise ValueError(f"{backend} A6 runtime differs from {path}: {', '.join(changed)}")
    # Keep the revision that produced these files, including across documentation-only commits.
    return manifest
