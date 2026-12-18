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

#include "host/calendar_image.h"
#include "host/calendar_plan.h"

#include <gtest/gtest.h>

#include <array>
#include <vector>

namespace simpler::percounter {
namespace {
struct StrictBinding : testing::Test {
    static constexpr uint32_t clusters = 54;
    struct Tables {
        PercounterControl control{};
        std::array<PercounterCounter, CALENDAR_HSCB_GROUP_LIMIT + 8> counters{};
    } tables;
    RangeCalendarImage image;
    std::vector<bool> synchronous;

    void make(const std::vector<TaskInput> &tasks) {
        std::vector<CalendarPhase> phases;
        ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
        ASSERT_EQ(phases.size(), 1U);
        for (auto &task : phases[0].tasks)
            task.barrier_resources_available = CALENDAR_FULL_HWTS;
        auto plan = std::make_shared<CalendarPlan>();
        ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get()));
        ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));
        synchronous.assign(tasks.size(), true);
    }

    bool bind() {
        PercounterLayout layout{};
        layout.control_offset = offsetof(Tables, control);
        layout.counters_offset = offsetof(Tables, counters);
        layout.task_count = synchronous.size();
        const auto header = image.load<CalendarRangeHeader>(0);
        std::vector<uint64_t> slots;
        for (uint32_t i = 0; i < header.notify_slots_count; ++i)
            slots.push_back(0x10000 + i * sizeof(CalendarGmCounter));
        return bind_range_calendar(image, layout, &tables, slots, synchronous);
    }
};

TEST_F(StrictBinding, BindsDiamondWithoutFallback) {
    const int32_t root = 0;
    const int32_t parents[] = {1, 2};
    std::vector<TaskInput> tasks(4);
    tasks[0].active_mask = tasks[3].active_mask = 1;
    for (int i : {1, 2}) {
        tasks[i].active_mask = 2;
        tasks[i].core_type_index = 1;
        tasks[i].fanin_count = 1;
        tasks[i].fanin_ids = &root;
    }
    tasks[3].fanin_count = 2;
    tasks[3].fanin_ids = parents;
    ASSERT_NO_FATAL_FAILURE(make(tasks));
    ASSERT_TRUE(bind());
    EXPECT_EQ(tables.control.hscb_group_count, 2U);
    for (const auto &patch : image.waits) {
        const auto wait = image.load<CalendarWait>(patch.offset);
        EXPECT_EQ(patch.kind, RangeCalendarImage::WaitKind::COMPLETION);
        EXPECT_NE(wait.target >> 32, 0U);
    }
    for (const auto &patch : image.dispatches) {
        for (uint32_t i = 0; i < CALENDAR_DISPATCH_REPLICAS; ++i) {
            auto dispatch = image.load<CalendarDispatch>(patch.offset + i * patch.replica_stride);
            EXPECT_NE(dispatch.done_add_cmd & CALENDAR_HSCB_RECORD_BIT, 0U);
        }
    }
}

TEST_F(StrictBinding, DirectWaitPerPredecessorEvenForWideConsumer) {
    const int32_t parents[] = {0, 1, 2};
    std::vector<TaskInput> tasks(4);
    for (int i : parents)
        tasks[i].active_mask = 1;
    tasks[3].active_mask = 2;
    tasks[3].core_type_index = 1;
    tasks[3].block_num = 4;
    tasks[3].fanin_count = 3;
    tasks[3].fanin_ids = parents;
    ASSERT_NO_FATAL_FAILURE(make(tasks));
    ASSERT_TRUE(bind());
    EXPECT_EQ(image.fanin_slot_count, 0U);
    EXPECT_TRUE(image.fused_fanins.empty());
    EXPECT_EQ(tables.control.hscb_group_count, 3U);
    for (const auto &patch : image.waits)
        EXPECT_EQ(patch.kind, RangeCalendarImage::WaitKind::COMPLETION);
}

TEST_F(StrictBinding, RejectsAnUnreachableHardwareThreshold) {
    TaskInput task{};
    task.active_mask = 1;
    ASSERT_NO_FATAL_FAILURE(make({task}));
    ++image.completion.tasks[0].target;
    EXPECT_FALSE(bind());
}

TEST_F(StrictBinding, RejectsUncertifiedKernelBeforeLaunch) {
    TaskInput task{};
    task.active_mask = 1;
    ASSERT_NO_FATAL_FAILURE(make({task}));
    synchronous[0] = false;
    EXPECT_FALSE(bind());
}

TEST_F(StrictBinding, BindsEveryIndependentChainWithinBudget) {
    std::vector<TaskInput> tasks(CALENDAR_HSCB_GROUP_LIMIT);
    for (auto &t : tasks)
        t.active_mask = 1;
    ASSERT_NO_FATAL_FAILURE(make(tasks));
    ASSERT_TRUE(bind());
    EXPECT_EQ(tables.control.hscb_group_count, CALENDAR_HSCB_GROUP_LIMIT);
    EXPECT_EQ(tables.counters.back().hscb_group_plus_one, 0U);
    EXPECT_EQ(tables.counters[tasks.size() - 1].hscb_group_plus_one, tasks.size());
}

TEST_F(StrictBinding, RejectsMoreIndependentChainsThanHardwareBudget) {
    std::vector<TaskInput> tasks(CALENDAR_HSCB_GROUP_LIMIT + 1);
    for (auto &t : tasks)
        t.active_mask = 1;
    ASSERT_NO_FATAL_FAILURE(make(tasks));
    EXPECT_FALSE(bind());
}

TEST_F(StrictBinding, ValidatesFullWaveCreditsAndFinalWatermark) {
    const int32_t parents[] = {0, 1, 2, 3, 4};
    const int masks[] = {1, 3, 2, 3, 3, 3};
    std::vector<TaskInput> tasks(6);
    for (int i = 0; i < 6; ++i) {
        auto &t = tasks[i];
        t.active_mask = masks[i];
        t.is_mix = masks[i] == 3;
        t.core_type_index = masks[i] == 2;
        t.subtask_count = t.is_mix ? 2 : 1;
        t.block_num = i == 4 ? 1 : clusters;
        t.sync_start = t.block_num > 1;
        if (i) {
            t.fanin_count = 1;
            t.fanin_ids = &parents[i - 1];
        }
    }
    ASSERT_NO_FATAL_FAILURE(make(tasks));
    ASSERT_TRUE(bind());
    EXPECT_EQ(tables.control.hscb_group_count, 1U);
    EXPECT_EQ(image.barrier_count, CALENDAR_FULL_HWTS ? 5U : 0U);
    if constexpr (CALENDAR_FULL_HWTS) {
        EXPECT_EQ(image.waits.size(), 1U);
        for (int i = 0; i < 5; ++i)
            EXPECT_EQ(tables.counters[i].hscb_group_plus_one, 0U);
        EXPECT_EQ(tables.counters[5].completion_notify_target, 108U);
    } else {
        EXPECT_EQ(tables.counters[5].completion_notify_target, 434U);
    }
    for (const auto &p : image.waits)
        EXPECT_EQ(image.load<CalendarWait>(p.offset).target >> 32, 1U);
}
}  // namespace
}  // namespace simpler::percounter
