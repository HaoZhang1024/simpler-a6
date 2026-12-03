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

#include <gtest/gtest.h>

#include <algorithm>
#include <array>

#include "host/calendar_image.h"

namespace simpler::percounter {
namespace {

TEST(A6CalendarTopology, SixStageChainAssignsOneTerminalWaitWhenPeerHintsAreOff) {
    constexpr uint32_t clusters = 54;
    constexpr std::array<uint8_t, 6> masks{1, 3, 2, 3, 3, 3};
    const std::array<int32_t, 5> parents{0, 1, 2, 3, 4};
    std::vector<TaskInput> tasks(masks.size());
    for (size_t i = 0; i < tasks.size(); ++i) {
        auto &task = tasks[i];
        task.active_mask = masks[i];
        task.is_mix = masks[i] == 3;
        task.core_type_index = masks[i] == 2 ? 1 : 0;
        task.block_num = i == 4 ? 1 : clusters;
        task.subtask_count = task.is_mix ? 2 : 1;
        task.sync_start = task.block_num > 1;
        if (i > 0) {
            task.fanin_count = 1;
            task.fanin_ids = &parents[i - 1];
        }
    }

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    ASSERT_EQ(phases.size(), 1U);
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases.front().tasks, clusters, {}, plan.get()));
    RangeCalendarImage image;
    ASSERT_TRUE(
        build_range_calendar({{&phases.front(), plan, false}}, {}, tasks.size(), clusters, &image, nullptr, false)
    );
    const auto header = image.load<CalendarRangeHeader>(0);
    ASSERT_EQ(header.worker_count, 108U);
    EXPECT_EQ(header.peer_endpoints_offset, 0U);
    EXPECT_EQ(image.completion.tasks.back().target, 434U);

    uint32_t exits = 0, members = 0;
    for (uint32_t worker = 0; worker < header.worker_count; ++worker) {
        const auto offset = header.worker_index_offset + worker * sizeof(uint32_t);
        const auto first = image.load<uint32_t>(offset);
        const auto end = image.load<uint32_t>(offset + sizeof(uint32_t));
        ASSERT_LT(first, end);
        for (uint32_t i = first; i < end; ++i) {
            const auto range = image.load<CalendarRange>(header.range_offset + i * sizeof(CalendarRange));
            members += range.row_count;
            if (worker == 0 && i == first) {
                EXPECT_EQ(range.entry_wait_count, 0U);
                ASSERT_GT(range.row_count, 0U);
                const auto row = image.load<CalendarExecutionRow>(range.rows_offset);
                const auto dispatch = image.load<CalendarDispatch>(range.binding_offset + row.dispatch_offset);
                EXPECT_EQ(image.load<CalendarExecutionExtra>(range.binding_offset + dispatch.extra_offset).task_id, 0U);
                EXPECT_EQ(row.wait_count, 0U);
            }
            if (range.exit_wait_count == 0) continue;
            EXPECT_EQ(worker, 0U);
            ASSERT_EQ(range.exit_wait_count, 1U);
            const auto patch = std::find_if(image.waits.begin(), image.waits.end(), [&](const auto &wait) {
                return wait.offset == range.exit_wait_offset;
            });
            ASSERT_NE(patch, image.waits.end());
            EXPECT_EQ(patch->kind, RangeCalendarImage::WaitKind::COMPLETION);
            EXPECT_EQ(patch->index, 5U);
            ++exits;
        }
    }
    EXPECT_EQ(members, 434U);
    EXPECT_EQ(exits, 1U);
}

}  // namespace
}  // namespace simpler::percounter
