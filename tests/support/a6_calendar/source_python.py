#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Load the A6 benchmark's Python packages from its selected Simpler checkout."""

import argparse
import importlib
import importlib.abc
import importlib.machinery
import runpy
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class SourceFinder(importlib.abc.MetaPathFinder):
    """Give the selected Simpler sources precedence over editable finders."""

    def __init__(self, root):
        self.directories = {
            "simpler": root / "python",
            "simpler_setup": root,
            "_task_interface": root / "python",
        }

    def validate_origin(self, name, filename):
        package = name.split(".", 1)[0]
        directory = self.directories.get(package)
        if directory is None:
            return
        if package != "_task_interface":
            directory /= package
        if filename is None or not Path(filename).resolve().is_relative_to(directory):
            raise ImportError(f"{name} must come from {directory}, got {filename!r}")

    def find_spec(self, fullname, path=None, target=None):
        package = fullname.split(".", 1)[0]
        directory = self.directories.get(package)
        if directory is None:
            return None
        paths = [str(directory)] if fullname == package else path
        spec = importlib.machinery.PathFinder.find_spec(fullname, paths, target)
        if spec is None:
            raise ImportError(f"{fullname} not available in {directory}")
        self.validate_origin(fullname, spec.origin)
        return spec


def select_checkout(*, require_binding=False):
    root = REPO
    if not (root / "build").resolve().is_relative_to(root):
        raise ValueError(f"The build directory must belong to {root}")
    finder = SourceFinder(root)
    for name, module in list(sys.modules.items()):
        finder.validate_origin(name, getattr(module, "__file__", None))
    sys.meta_path.insert(0, finder)
    importlib.import_module("simpler")
    importlib.import_module("simpler_setup")
    environment = importlib.import_module("simpler_setup.environment")
    if environment.PROJECT_ROOT.resolve() != root:
        raise ImportError(f"PROJECT_ROOT resolves to {environment.PROJECT_ROOT}, expected {root}")
    if require_binding:
        _require_local_binding(root)


def _require_local_binding(root):
    from simpler._binding_revision import BindingNeedsBuild, check_binding_revision  # noqa: PLC0415

    spec = importlib.machinery.PathFinder.find_spec("_task_interface", [str(root / "python")])
    if spec is None:
        raise BindingNeedsBuild(f"Missing _task_interface for {sys.executable} in {root / 'python'}")
    if not isinstance(spec.loader, importlib.machinery.ExtensionFileLoader):
        raise ImportError(f"Expected a native extension in {root / 'python'}, got {spec.origin}")
    check_binding_revision(importlib.import_module("_task_interface"), root, required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-binding", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--module")
    mode.add_argument("--script", type=Path)
    mode.add_argument("--provision-pto", action="store_true")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    select_checkout()
    if args.require_binding:
        from simpler._binding_revision import BindingNeedsBuild  # noqa: PLC0415 -- selected checkout

        try:
            _require_local_binding(REPO)
        except BindingNeedsBuild as exc:
            if args.check:
                parser.exit(3, f"{exc}\n")
            raise
    arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
    if args.module:
        sys.argv = [args.module, *arguments]
        runpy.run_module(args.module, run_name="__main__", alter_sys=True)
    elif args.script:
        script = args.script.resolve()
        if not script.is_relative_to(REPO):
            parser.error("The script must be in this checkout")
        sys.path.insert(0, str(script.parent))
        sys.argv = [str(script), *arguments]
        runpy.run_path(str(script), run_name="__main__")
    elif args.provision_pto:
        pto_isa = importlib.import_module("simpler_setup.pto_isa")
        print(pto_isa.ensure_pto_isa_root(verbose=True))
    else:
        print(f"Simpler source checkout: {REPO}")


if __name__ == "__main__":
    main()
