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

#include "orchestration_api.h"  // NOLINT(build/include_subdir)

namespace {

constexpr int32_t kClusters = 54;

struct Stage {
    int32_t blocks;
    MixedKernels kernels;
    int32_t members;
};

constexpr MixedKernels kCube{0, INVALID_KERNEL_ID, INVALID_KERNEL_ID};
constexpr MixedKernels kVector{INVALID_KERNEL_ID, 1, INVALID_KERNEL_ID};
constexpr MixedKernels kMix{0, 1, INVALID_KERNEL_ID};
constexpr Stage kStages[] = {
    {kClusters, kCube, 1}, {kClusters, kMix, 2}, {kClusters, kVector, 1},
    {kClusters, kMix, 2},  {1, kMix, 2},         {kClusters, kMix, 2},
};

}  // namespace

extern "C" __attribute__((visibility("default"))) OrchestrationConfig aicpu_orchestration_config(const ChipTaskArgs &) {
    return OrchestrationConfig{.expected_arg_count = 8};
}

extern "C" __attribute__((visibility("default"))) void aicpu_orchestration_entry(const ChipTaskArgs &args) {
    const int32_t clusters = rt_available_cluster_count();
    const int32_t vectors = rt_available_aiv_count();
    if (clusters != kClusters || vectors != kClusters) {
        rt_report_fatal(
            SIMPLER_ERROR_INVALID_ARGS, "A6 full-wave MIX chain needs 54 C/V pairs, got %d clusters and %d vectors",
            clusters, vectors
        );
        return;
    }

    int32_t previous_members = kClusters;
    for (int32_t i = 0; i < 6; ++i) {
        const auto &stage = kStages[i];
        CoreTaskArgs task;
        task.add_input(args.tensor(i).ref());
        task.add_inout(args.tensor(i + 1).ref());
        task.add_scalar(stage.members);
        task.add_scalar(previous_members);
        task.add_scalar((i + 1) * args.scalar<int64_t>(0));
        task.launch_spec.set_block_num(stage.blocks);
        task.launch_spec.set_require_sync_start(stage.blocks > 1);
        rt_submit_task(stage.kernels, task);
        previous_members = stage.blocks * stage.members;
    }
}
