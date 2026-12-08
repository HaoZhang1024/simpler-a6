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

#include <cstdlib>
#include <fstream>

#include "orchestration_api.h"

// Preserve the balanced upstream diamond and record the real ID assigned to each task.
extern "C" __attribute__((visibility("default"))) OrchestrationConfig aicpu_orchestration_config(const ChipTaskArgs &) {
    return OrchestrationConfig{.expected_arg_count = 6};
}

extern "C" __attribute__((visibility("default"))) void aicpu_orchestration_entry(const ChipTaskArgs &args) {
    CoreTaskArgs a;
    a.add_input(args.tensor(0).ref());
    a.add_inout(args.tensor(1).ref());
    const auto fork = rt_submit_aic_task(0, a).task_id();

    CoreTaskArgs b;
    b.add_input(args.tensor(1).ref());
    b.add_inout(args.tensor(2).ref());
    const auto left = rt_submit_aiv_task(1, b).task_id();

    CoreTaskArgs c;
    c.add_input(args.tensor(1).ref());
    c.add_inout(args.tensor(3).ref());
    const auto right = rt_submit_aiv_task(2, c).task_id();

    CoreTaskArgs d;
    d.add_input(args.tensor(2).ref());
    d.add_input(args.tensor(3).ref());
    d.add_inout(args.tensor(4).ref());
    const auto join = rt_submit_aic_task(3, d).task_id();

    if (const char *path = std::getenv("DSV41_MAPPING_PATH")) {
        std::ofstream mapping(path);
        mapping << "0 " << TaskId::to_uint64(fork) << '\n'
                << "1 " << TaskId::to_uint64(left) << '\n'
                << "2 " << TaskId::to_uint64(right) << '\n'
                << "3 " << TaskId::to_uint64(join) << '\n';
    }
}
