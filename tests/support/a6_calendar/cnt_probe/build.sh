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

if [[ $# -ne 2 ]]; then
    printf 'Usage: %s PTO_ISA_ROOT OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

src="$(cd -- "$(dirname -- "$0")" && pwd)"
repo="$(cd -- "$src/../../../.." && pwd)"
sdk="${ASCEND_HOME_PATH:?source the A6 CANN environment}"
isa="$(realpath -- "$1")"
mkdir -p -- "$2"
out="$(cd -- "$2" && pwd)"
compiler="$sdk/bin/ccec"
platform_include="$repo/src/a5/platform/include"

"$compiler" -xcce -O2 -std=c++17 -fPIC -DREGISTER_BASE --cce-aicore-arch=dav-920r1-cube \
    -mllvm -cce-aicore-dcci-insert-for-scalar=false -mllvm -cce-aicore-addr-transform \
    -I"$isa/include" -I"$sdk/include" -I"$sdk/pkg_inc" -I"$sdk/pkg_inc/runtime/runtime" \
    -c "$src/kernel.cpp" -o "$out/kernel.o"
"$compiler" --cce-fatobj-link -shared "$out/kernel.o" -o "$out/libcntnotify_probe.so" -L"$sdk/lib64" -lruntime
"${CXX:-c++}" -O2 -std=c++17 -DSIMPLER_PLATFORM_A6=1 \
    -I"$platform_include" -I"$sdk/include" -I"$sdk/pkg_inc" -I"$sdk/pkg_inc/runtime" \
    "$src/host.cpp" -L"$out" -lcntnotify_probe -Wl,-rpath,'$ORIGIN' -L"$sdk/lib64" -lascendcl -lruntime \
    -o "$out/cntnotify_probe"
