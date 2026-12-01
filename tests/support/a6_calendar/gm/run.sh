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
export PYTHONDONTWRITEBYTECODE=1

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
python_cmd=${PYTHON:-python3}

usage() {
    printf 'Usage:\n  %s reported OUTPUT\n  %s prepare {lddev|atomic} NEW_PREPARED CHECKOUT\n' "$0" "$0" >&2
    printf '  %s collect DEVICE PREPARED NEW_RESULT\n  %s repeat {lddev|atomic} DEVICE NEW_RESULT CHECKOUT\n' "$0" "$0" >&2
    exit 2
}

new_directory() {
    mkdir -p -- "$(dirname -- "$1")" || return
    mkdir -- "$1" || return
    cd -- "$1" && pwd -P
}

checkout_pin() {
    git init -q "$2"
    git -C "$2" fetch -q --no-tags --depth=1 --update-shallow "$1" "$3"
    git -C "$2" checkout -q --detach FETCH_HEAD
}

prepare() (
    local variant=$1 target=$2 source_checkout pin isa_pin output build_parent scratch legacy suite assets
    source_checkout=$(cd -- "$3" && pwd -P)
    pin=$("$python_cmd" "$script_dir/analyze.py" pin "$variant")
    : "${ASCEND_HOME_PATH:?Load the A6 CANN environment before preparing}"
    : "${VIRTUAL_ENV:?Activate the project-local Python virtual environment}"
    [[ $(uname -s) == Linux ]]
    git -C "$source_checkout" cat-file -e "$pin^{commit}"
    isa_pin=$(git -C "$source_checkout" show "$pin:pto_isa.pin")
    output=$(new_directory "$target")
    build_parent=$(dirname -- "$output")
    scratch=$(mktemp -d "$build_parent/.a6-gm-prepare.XXXXXXXX")
    printf 'Legacy build workspace %s\n' "$scratch"
    legacy="$scratch/source-007"
    assets="$output/assets"
    suite=tests/fdwic/dsv41_scheduler/production
    {
        checkout_pin "$source_checkout" "$legacy" "$pin"
        cd -- "$legacy"
        if [[ -e "$source_checkout/build/pto-isa/.git" ]] &&
            git -C "$source_checkout/build/pto-isa" cat-file -e "$isa_pin^{commit}" 2>/dev/null; then
            mkdir -p build
            checkout_pin "$source_checkout/build/pto-isa" build/pto-isa "$isa_pin"
        fi
        export PYTHONPATH="$legacy/python:$legacy"
        "$python_cmd" -m simpler_setup.build_runtimes --platforms a6 --runtime percounter --profiling-dfx 1
        cmake -S "$suite" -B build/native-runner -DSIMPLER_ROOT="$legacy" -DSIMPLER_PLATFORM_A6=1 -DCMAKE_BUILD_TYPE=Release
        cmake --build build/native-runner --target native-runner --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-8}"
        mkdir -p -- "$assets/lib"
        "$python_cmd" "$suite/full_wave_mix_chain.py" "$assets/bundle" --platform a6 --runtime percounter \
            --runner "$legacy/build/native-runner/native-runner"
        cp -aL -- build/lib/a6 "$assets/lib/a6"
        cp -p -- build/native-runner/native-runner "$suite/timing.py" "$assets/"
        "$python_cmd" "$script_dir/analyze.py" seal "$output" "$legacy" "$variant"
    } 2>&1 | tee "$output/build.log"
    cd -- "$build_parent"
    if [[ "$scratch" == "$build_parent"/.a6-gm-prepare.* ]]; then
        rm -rf -- "$scratch"
    fi
    printf '%s\n' "$output/prepared.json"
)

collect() (
    local device=$1 prepared target=$3 output assets level rank
    prepared=$(cd -- "$2" && pwd -P)
    : "${ASCEND_HOME_PATH:?Load the A6 CANN environment before collecting on the reserved card}"
    [[ "$device" =~ ^[0-9]+$ ]] || usage
    if [[ -n "${TASK_DEVICE:-}" && "$device" != "$TASK_DEVICE" ]]; then
        printf 'Requested device %s differs from allocated TASK_DEVICE %s\n' "$device" "$TASK_DEVICE" >&2
        exit 2
    fi
    "$python_cmd" "$script_dir/analyze.py" verify "$prepared" "$target"
    output=$(new_directory "$target")
    assets="$prepared/assets"
    export SIMPLER_DEVICE_STRACE_ENABLE=1
    for level in 0 2; do
        rank="$output/L$level/rank0"
        mkdir -p -- "$rank/ascend"
        ASCEND_PROCESS_LOG_PATH="$rank/ascend" "$assets/native-runner" "$assets/bundle" \
            "$assets/lib/a6/onboard" "$device" 0 "$output/L$level/rootinfo" "$rank" \
            "$level" 1 10 --runtime=percounter 2>&1 | tee "$rank/console.log"
    done
    "$python_cmd" "$script_dir/analyze.py" collect "$output" "$prepared" "$device"
)

case "${1:-}" in
    reported)
        [[ $# == 2 ]] || usage
        if [[ -e "$2/summary.json" ]]; then
            printf '%s already exists\n' "$2/summary.json" >&2
            exit 2
        fi
        mkdir -p -- "$2"
        "$python_cmd" "$script_dir/analyze.py" reported "$2"
        ;;
    prepare)
        [[ $# == 4 ]] || usage
        prepare "$2" "$3" "$4"
        ;;
    collect)
        [[ $# == 4 ]] || usage
        collect "$2" "$3" "$4"
        ;;
    repeat)
        [[ $# == 5 && $3 =~ ^[0-9]+$ ]] || usage
        if [[ -e "$4" ]]; then
            printf '%s already exists\n' "$4" >&2
            exit 2
        fi
        prepare "$2" "$4-prepared" "$5"
        collect "$3" "$4-prepared" "$4"
        ;;
    *)
        usage
        ;;
esac
