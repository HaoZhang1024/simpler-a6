#!/usr/bin/env bash
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

set -eo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$root"
: "${ASCEND_HOME_PATH:?Load the A6 CANN environment before running this script}"
: "${VIRTUAL_ENV:?Activate the project Python virtual environment first}"
export PYTHONPATH="$root/python:$root${PYTHONPATH:+:$PYTHONPATH}"
cmake -S . -B build/a6-native -G Ninja -DPython_EXECUTABLE="$VIRTUAL_ENV/bin/python" -DCMAKE_BUILD_TYPE=Release
cmake --build build/a6-native --target _task_interface --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-8}"
python -m simpler_setup.build_runtimes --platforms a6 --runtime host_build_graph --profiling-dfx 1
python -c 'import sys; sys.path.insert(0, "tests/support/a6_calendar"); from run_full_wave import _build_callable; _build_callable()'
echo "A6 calendar runtime and six-stage callable built."
