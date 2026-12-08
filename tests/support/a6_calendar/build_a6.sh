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
export VIRTUAL_ENV="${VIRTUAL_ENV:-$root/.venv}"
if [[ ! -x "$VIRTUAL_ENV/bin/python" ]]; then
    echo "Activate the Simpler environment used for this A6 checkout." >&2
    exit 2
fi
export PATH="$VIRTUAL_ENV/bin:$PATH"
entry="$root/tests/support/a6_calendar/source_python.py"
python_source=("$VIRTUAL_ENV/bin/python" -s "$entry")
if "${python_source[@]}" --require-binding --check; then
    echo "Reusing the existing _task_interface binding."
else
    rc=$?
    [[ $rc -eq 3 ]] || exit "$rc"
    binding_build=build/a6-native
    if [[ -f build/pybind/CMakeCache.txt ]]; then binding_build=build/pybind; fi
    cmake_args=(-DPython_EXECUTABLE="$VIRTUAL_ENV/bin/python")
    if [[ ! -f "$binding_build/CMakeCache.txt" ]]; then cmake_args+=(-G Ninja -DCMAKE_BUILD_TYPE=Release); fi
    cmake -S . -B "$binding_build" "${cmake_args[@]}"
    cmake --build "$binding_build" --target _task_interface --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-8}"
fi
"${python_source[@]}" --provision-pto
"${python_source[@]}" --require-binding --module simpler_setup.build_runtimes -- \
    --platforms a6 --runtime host_build_graph --profiling-dfx 1
"${python_source[@]}" --require-binding --script tests/support/a6_calendar/run_full_wave.py build
echo "A6 calendar runtime and six-stage callable built."
