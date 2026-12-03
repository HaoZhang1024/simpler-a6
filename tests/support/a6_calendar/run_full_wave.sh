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

if [[ $# -lt 2 || $# -gt 3 ]]; then
    printf 'Usage: %s DEVICE NEW_OUTPUT_DIRECTORY [cntnotify|gm-lddev|gm-atomic]\n' "$0" >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/../../.." && pwd)"
python_source=("${VIRTUAL_ENV:-$repo_root/.venv}/bin/python" -s "$script_dir/source_python.py")
backend=${3:-cntnotify}
case "$backend" in cntnotify|gm-lddev|gm-atomic) ;; *) echo "Unknown counter backend: $backend" >&2; exit 2 ;; esac
mkdir -- "$2"
output="$(cd -- "$2" && pwd)"
git -C "$repo_root" rev-parse HEAD > "$output/simpler-commit.txt"

run_level() {
    local level="$1"
    local rounds="$2"
    local dest="$output/L$level"
    mkdir -p -- "$dest/ascend"
    ASCEND_PROCESS_LOG_PATH="$dest/ascend" SIMPLER_DEVICE_STRACE_ENABLE=1 "${python_source[@]}" \
        --require-binding --script "$script_dir/run_full_wave.py" \
        run "$3" "$dest" --level "$level" --warmup 2 --rounds "$rounds" --backend "$backend" 2>&1 | tee "$dest/console.log"
}

run_level 0 10 "$1"
run_level 2 1 "$1"
"${python_source[@]}" --script "$script_dir/run_full_wave.py" inspect "$output" --backend "$backend" | tee "$output/summary.json"
