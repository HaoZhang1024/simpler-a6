# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Check the native inputs of a source checkout against its compiled binding."""

import re
import subprocess
from pathlib import Path


class BindingNeedsBuild(ImportError):
    """The local extension is absent or its tracked build inputs changed."""


def check_binding_revision(module, root: Path, *, required=False):
    if not required and not (root / ".git").exists():
        return
    stamp = getattr(module, "__build_commit__", None)
    if stamp is None or (not stamp and required):
        raise BindingNeedsBuild(f"_task_interface in {module.__file__} has no build revision; rebuild it in {root}")
    if not stamp:  # Release tarball build.
        return

    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=10, check=False)

    try:
        rev = git("rev-parse", "--verify", "HEAD")
    except (OSError, subprocess.SubprocessError) as exc:
        if required:
            raise ImportError(f"Cannot verify the binding checkout {root}") from exc
        return
    if rev.returncode:
        if required:
            raise ImportError(f"Cannot resolve HEAD in {root}")
        return
    head = rev.stdout.decode("ascii").strip()
    if head == stamp:
        return

    # python/bindings/CMakeLists.txt compiles the bindings and shared C++ sources.
    # Compare their tracked working-tree content (including staged edits) with
    # the build revision. A new, untracked native input has no comparable blob.
    inputs = ("CMakeLists.txt", "pyproject.toml", "cmake", "python/bindings", "src/common", ":(exclude,glob)**/*.md")
    if isinstance(stamp, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", stamp):
        try:
            diff = git("diff", "--quiet", "--no-ext-diff", "--no-textconv", stamp, "--", *inputs)
            if diff.returncode == 1:
                raise BindingNeedsBuild(
                    f"_task_interface was built from {stamp[:12]}; native inputs changed. "
                    "Reconfigure the existing binding build directory and rebuild the _task_interface target."
                )
            if diff.returncode == 0:
                untracked = git("ls-files", "--others", "--exclude-standard", "-z", "--", *inputs)
                if untracked.returncode == 0 and not untracked.stdout:
                    return
        except (OSError, subprocess.SubprocessError):
            pass
    raise ImportError(f"Cannot verify _task_interface build {stamp!r} against the native sources in {root} at {head}")
