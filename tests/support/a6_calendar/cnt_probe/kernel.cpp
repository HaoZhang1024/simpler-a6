/*
 * Copyright (c) PyPTO Contributors.
 * This program is free software, you can redistribute it and/or modify it under the terms and conditions of
 * CANN Open Software License Agreement Version 2.0 (the "License").
 * Please refer to the License for details. You may not use this file except in compliance with the License.
 * THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
 * INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
 * See LICENSE in the root of the software repository for the full text of the License.
 * -----------------------------------------------------------------------------------------------------------
 */
#include <cstdint>

#include <pto/pto-inst.hpp>

extern "C" __global__ AICORE void cntnotify_probe(
    __gm__ uint32_t *set_address, __gm__ uint32_t *inc_address, __gm__ uint32_t *readings
) {
    __builtin_cce_st_dev(uint32_t{0}, set_address, 0);
    dsb(DSB_DDR);
    uint32_t value = __builtin_cce_ld_dev(set_address, 0);
    __builtin_cce_st_dev(value, readings, 0);
    dsb(DSB_DDR);

    for (uint32_t step = 1; step <= 2; ++step) {
        __builtin_cce_st_dev(uint32_t{1}, inc_address, 0);
        dsb(DSB_DDR);
        value = __builtin_cce_ld_dev(set_address, 0);
        __builtin_cce_st_dev(value, readings + step, 0);
        dsb(DSB_DDR);
    }
}

extern "C" void launch_cntnotify_probe(
    uint32_t *set_address, uint32_t *inc_address, uint32_t *readings, void *stream
) {
    cntnotify_probe<<<1, nullptr, stream>>>(set_address, inc_address, readings);
}
