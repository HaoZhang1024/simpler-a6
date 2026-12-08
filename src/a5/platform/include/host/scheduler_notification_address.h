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
#pragma once

#include "common/soc_sram_addresses.h"

// Calendar bindings must use an aligned SoC SRAM SET/read mapping.
inline constexpr uint64_t a5_soc_sram_add_address(uint64_t set_address) {
    if (set_address == 0 || set_address % SOC_SRAM_SET_ALIGNMENT != 0 ||
        set_address > UINT64_MAX - SOC_SRAM_ADD_OFFSET)
        return 0;
    return set_address + SOC_SRAM_ADD_OFFSET;
}
