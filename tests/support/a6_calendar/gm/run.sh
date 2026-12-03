#!/usr/bin/env bash
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------

set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
repo=$(cd -- "$here/../../.." && pwd -P)
python_source=("${VIRTUAL_ENV:-$repo/.venv}/bin/python" -s "$here/source_python.py")

usage() {
    printf 'Usage: %s prepare {gm-lddev|gm-atomic} or %s collect {gm-lddev|gm-atomic} DEVICE NEW_RESULT\n' "$0" "$0" >&2
    exit 2
}

backend=${2:-}
case "$backend" in
    gm-lddev|gm-atomic) ;;
    *) usage ;;
esac
action=${1:-}
[[ -x "${python_source[0]}" ]] || { printf 'Activate the Simpler environment used for A6.\n' >&2; exit 2; }
: "${ASCEND_HOME_PATH:?Load the A6 CANN environment}"
build_root="$repo/build/a6-comparison/$backend"
for directory in "$repo/build" "$repo/build/a6-comparison" "$build_root"; do
    if [[ -L "$directory" ]]; then
        printf 'A6 comparison requires a local directory: %s\n' "$directory" >&2
        exit 2
    fi
done

case "$action" in
    prepare)
        [[ $# == 2 ]] || usage
        mkdir -p -- "$build_root"
        exec 9>>"$build_root/.lock"
        flock --exclusive 9
        "${python_source[@]}" --provision-pto
        "${python_source[@]}" --require-binding --script "$here/run_full_wave.py" prepare-comparison "$backend"
        ;;
    collect)
        [[ $# == 4 ]] || usage
        if [[ ! "$3" =~ ^[0-9]+$ || "$3" != "${TASK_DEVICE:-$3}" ]]; then
            printf 'Use the allocated logical A6 device.\n' >&2
            exit 2
        fi
        exec 9>>"$build_root/.lock"
        flock --shared 9
        bash "$here/run_full_wave.sh" "$3" "$4" "$backend"
        ;;
    *) usage ;;
esac
