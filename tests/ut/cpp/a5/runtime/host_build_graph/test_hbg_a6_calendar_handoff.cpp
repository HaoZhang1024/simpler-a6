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
#include "host/calendar_plan.h"

namespace simpler::percounter {
namespace {

#if defined(SIMPLER_A6_HSCB_COUNTERS)
template <size_t N>
struct HostTables {
    PercounterControl control{};
    std::array<PercounterCounter, N> counters{};

    bool bind(RangeCalendarImage &image, const std::vector<bool> &synchronous) {
        const auto header = image.load<CalendarRangeHeader>(0);
        std::vector<uint64_t> addresses(header.notify_slots_count);
        for (size_t slot = 0; slot < addresses.size(); ++slot)
            addresses[slot] = 0x10000 + slot * sizeof(CalendarGmCounter);
        PercounterLayout layout{};
        layout.task_count = N;
        layout.control_offset = offsetof(HostTables, control);
        layout.counters_offset = offsetof(HostTables, counters);
        return bind_range_calendar(image, layout, this, addresses, synchronous);
    }
};
#endif

TEST(A6CalendarTopology, SixStageChainAssignsOneTerminalWait) {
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
    ASSERT_TRUE(build_range_calendar({{&phases.front(), plan, false}}, {}, tasks.size(), clusters, &image));
    const auto header = image.load<CalendarRangeHeader>(0);
    ASSERT_EQ(header.worker_count, 108U);
    ASSERT_EQ(header.boundary_count, 0U);
    EXPECT_EQ(image.completion.tasks.back().target, 434U);
#if defined(SIMPLER_A6_HSCB_COUNTERS)
    HostTables<masks.size()> tables;
    ASSERT_TRUE(tables.bind(image, std::vector<bool>(tasks.size(), true)));
    ASSERT_EQ(tables.control.hscb_group_count, 1U);
    for (const auto &counter : tables.counters)
        EXPECT_EQ(counter.hscb_group_plus_one, 1U);
    uint32_t hscb_wait_rows = 0;
#endif

    uint32_t exits = 0, members = 0;
    for (uint32_t worker = 0; worker < header.worker_count; ++worker) {
        const auto lane = image.load<CalendarLane>(header.lanes_offset + worker * sizeof(CalendarLane));
        ASSERT_GT(lane.row_count, 0U);
        members += lane.row_count;
#if defined(SIMPLER_A6_HSCB_COUNTERS)
        for (uint32_t j = 0; j < lane.row_count; ++j) {
            const auto row = image.load<CalendarExecutionRow>(lane.rows_offset + j * sizeof(CalendarExecutionRow));
            const auto dispatch = image.load<CalendarDispatch>(calendar_dispatch_offset(row.dispatch_and_barriers));
            EXPECT_EQ(dispatch.done_add_cmd, 1U);
            for (uint32_t k = 0; k < row.wait_count; ++k) {
                const auto wait = image.load<CalendarWait>(dispatch.waits_offset + k * sizeof(CalendarWait));
                EXPECT_EQ(wait.read_cmd, tables.counters.back().completion_notify_address | CALENDAR_WAIT_NOTIFY);
                EXPECT_EQ(wait.target >> 32, 1U);
                EXPECT_EQ(row.flags & CALENDAR_EXEC_PACED_WAIT, 0U);
            }
            hscb_wait_rows += row.wait_count != 0;
        }
#endif
        if (worker == 0) {
            const auto row = image.load<CalendarExecutionRow>(lane.rows_offset);
            const auto dispatch = image.load<CalendarDispatch>(calendar_dispatch_offset(row.dispatch_and_barriers));
            EXPECT_FALSE(calendar_row_is_sync_all(row.flags));
            EXPECT_EQ(image.load<CalendarExecutionExtra>(dispatch.extra_offset).task_id, 0U);
            EXPECT_EQ(row.wait_count, 0U);
        }
        if (lane.exit_wait_count == 0) continue;
        EXPECT_EQ(worker, 0U);
        ASSERT_EQ(lane.exit_wait_count, 1U);
        const auto patch = std::find_if(image.waits.begin(), image.waits.end(), [&](const auto &wait) {
            return wait.offset == lane.exit_wait_offset;
        });
        ASSERT_NE(patch, image.waits.end());
        EXPECT_EQ(patch->kind, RangeCalendarImage::WaitKind::COMPLETION);
        EXPECT_EQ(patch->index, 5U);
#if defined(SIMPLER_A6_HSCB_COUNTERS)
        const auto wait = image.load<CalendarWait>(lane.exit_wait_offset);
        EXPECT_EQ(wait.read_cmd, tables.counters.back().completion_notify_address | CALENDAR_WAIT_NOTIFY);
        EXPECT_EQ(wait.target, (uint64_t{1} << 32) | 434U);
#endif
        ++exits;
    }
    EXPECT_EQ(members, 434U);
    EXPECT_EQ(exits, 1U);
#if defined(SIMPLER_A6_HSCB_COUNTERS)
    EXPECT_GT(hscb_wait_rows, 0U);
#endif
}

TEST(A6CalendarTopology, KeepsCubeWorkerZeroForVectorOnlyHscbGroupInitialization) {
    constexpr uint32_t clusters = 2;
    TaskInput task{};
    task.active_mask = 2;
    task.core_type_index = 1;
    task.block_num = 2;

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases({task}, {}, &phases));
    ASSERT_EQ(phases.size(), 1U);
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases.front().tasks, clusters, {}, plan.get()));
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases.front(), plan, false}}, {}, 1, clusters, &image));

    EXPECT_EQ(image.bootstrap_worker_limits(clusters, 0), 0x00040000U);
#if defined(SIMPLER_A6_HSCB_COUNTERS)
    HostTables<1> tables;
    ASSERT_TRUE(tables.bind(image, {true}));
    ASSERT_EQ(tables.control.hscb_group_count, 1U);
    EXPECT_EQ(image.bootstrap_worker_limits(clusters, tables.control.hscb_group_count), 0x00040001U);
#endif

    RangeCalendarImage empty;
    EXPECT_EQ(empty.bootstrap_worker_limits(clusters, 0), 0U);
}

#if defined(SIMPLER_A6_HSCB_COUNTERS)
TEST(A6CalendarHscb, MixedBindingSelectsBusinessWaitIndependently) {
    EXPECT_TRUE(CALENDAR_USE_HSCB);
    EXPECT_FALSE(CALENDAR_STRICT_HSCB);
    EXPECT_EQ(CALENDAR_USE_WAITSPR, SIMPLER_A6_HSCB_COUNTERS >= 3);
    EXPECT_EQ(CALENDAR_HWTS_MIX, SIMPLER_A6_HSCB_COUNTERS >= 4);
    EXPECT_EQ(CALENDAR_PIPE_MIX, SIMPLER_A6_HSCB_COUNTERS >= 5);
    EXPECT_EQ(CALENDAR_PREISSUE_MIX, SIMPLER_A6_HSCB_COUNTERS == 6);
    EXPECT_EQ(CALENDAR_COUNTER_MODE, 2U + SIMPLER_A6_HSCB_COUNTERS);
}

TEST(A6CalendarHscb, MixCutRequiresEveryLaneAndKeepsUncoveredInputs) {
    constexpr int32_t clusters = 2;
    std::array<int32_t, 3> parents{0, 1, 2};
    std::vector<TaskInput> tasks(4);
    for (int i = 0; i < 4; ++i) {
        auto &task = tasks[i];
        task.is_mix = i % 2 == 0;
        task.active_mask = task.is_mix ? 3 : 1;
        task.block_num = clusters;
        task.subtask_count = task.is_mix ? 2 : 1;
        if (i) {
            task.fanin_ids = &parents[i - 1];
            task.fanin_count = 1;
        }
    }
    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get(), {.stable_mix_blocks = true}));
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));
    EXPECT_EQ(image.barrier_count, CALENDAR_HWTS_MIX ? 1U : 0U);
    HostTables<4> tables;
    ASSERT_TRUE(tables.bind(image, {true, true, true, true}));
    EXPECT_NE(tables.counters[2].hscb_group_plus_one, 0U);
    EXPECT_EQ(tables.counters[0].completion_notify_address == 0, CALENDAR_HWTS_MIX);
    const auto header = image.load<CalendarRangeHeader>(0);
    for (uint32_t worker = 0; worker < header.worker_count; ++worker) {
        const auto lane = image.load<CalendarLane>(header.lanes_offset + worker * sizeof(CalendarLane));
        uint32_t seen = 0;
        for (uint32_t i = 0; i < lane.row_count; ++i) {
            const auto offset = lane.rows_offset + i * sizeof(CalendarExecutionRow);
            const auto row = image.load<CalendarExecutionRow>(offset);
            if (!(row.flags & CALENDAR_EXEC_BARRIER_RECEIVE)) continue;
            ++seen;
            ASSERT_GT(i, 0U);
            EXPECT_FALSE(percounter_window_row(row));
            const auto sender = image.load<CalendarExecutionRow>(offset - sizeof(row));
            EXPECT_EQ(percounter_window_row(sender), calendar_can_bind(sender));
            if (worker >= clusters) EXPECT_TRUE(percounter_window_row(sender));
            if (percounter_window_row(sender)) EXPECT_EQ(calendar_window_length(sender), 1U);
            for (uint32_t j = 0; j < i; ++j) {
                const auto before = image.load<CalendarExecutionRow>(lane.rows_offset + j * sizeof(row));
                EXPECT_LE(j + calendar_window_length(before), i);
            }
            EXPECT_EQ(row.dispatch_and_barriers & CALENDAR_BARRIER_TAG_MASK, 1U);
            if (worker < clusters) EXPECT_EQ(row.wait_count, 0U);
        }
        EXPECT_EQ(seen, header.barrier_count);
    }
    if constexpr (CALENDAR_HWTS_MIX) EXPECT_FALSE(tables.bind(image, {false, true, true, true}));
}

TEST(A6CalendarHscb, BindingIdentityIgnoresRelocationButDetectsGroupsAndThresholds) {
    RangeCalendarImage image;
    image.bytes.resize(sizeof(CalendarRangeHeader));
    image.completion.tasks.push_back({0, 4, 0});
    PercounterCounter counter{};
    counter.hscb_group_plus_one = 2;
    counter.completion_notify_address = 0x10000;
    counter.completion_notify_target = 4;
    const auto offset = image.allocate<CalendarWait>(1);
    image.waits.push_back({offset, RangeCalendarImage::WaitKind::COMPLETION, 0, 4});
    const auto bound_id = [&]() {
        image.store(offset, range_completion_wait(counter, 0));
        return calendar_binding_id(image, &counter);
    };
    const auto initial = bound_id();
    counter.completion_notify_address += sizeof(CalendarGmCounter);
    EXPECT_EQ(bound_id(), initial);
    counter.completion_notify_target = 5;
    EXPECT_NE(bound_id(), initial);
    counter.completion_notify_target = 4;
    counter.hscb_group_plus_one = 1;
    EXPECT_NE(bound_id(), initial);
    counter.hscb_group_plus_one = 0;
    EXPECT_NE(bound_id(), initial);
}

TEST(A6CalendarHscb, KeepsMixedCertificationAndPredicateSlotsOnGm) {
    constexpr uint32_t clusters = 2;
    const int32_t parent = 0;
    std::vector<TaskInput> tasks(4);
    tasks[0].active_mask = 1;
    tasks[1].active_mask = 2;
    tasks[1].core_type_index = 1;
    tasks[1].fanin_count = 1;
    tasks[1].fanin_ids = &parent;
    tasks[2].active_mask = 1;
    tasks[3].active_mask = 1;
    tasks[3].has_predicate = true;

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get()));
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));

    HostTables<4> tables;
    ASSERT_TRUE(tables.bind(image, {true, false, true, true}));
    EXPECT_EQ(tables.control.hscb_group_count, 1U);
    const auto &counters = tables.counters;
    ASSERT_EQ(counters[0].completion_notify_address, counters[1].completion_notify_address);
    EXPECT_EQ(counters[0].hscb_group_plus_one, 0U);
    EXPECT_EQ(counters[1].hscb_group_plus_one, 0U);
    EXPECT_EQ(counters[2].hscb_group_plus_one, 1U);
    EXPECT_EQ(counters[3].hscb_group_plus_one, 0U);
    for (const auto &patch : image.dispatches) {
        const auto dispatch = image.load<CalendarDispatch>(patch.offset);
        EXPECT_EQ(
            dispatch.done_add_cmd, patch.global_task == 2 ? 1U : counters[patch.global_task].completion_notify_address
        );
    }
}

TEST(A6CalendarHscb, SplitsOnlyTheHeavierIndependentChainFromPollableFanins) {
    // Two independent V -> C paths feed the same multi-input V. Only one
    // path may use the extra group. Both C producers stay pollable in GM.
    constexpr uint32_t clusters = 8;
    const int32_t left = 0, right = 1;
    const std::array<int32_t, 3> parents{2, 3, 4};
    std::vector<TaskInput> tasks(6);
    for (uint32_t i = 0; i < tasks.size(); ++i) {
        const bool vector = i < 2 || i == 5;
        tasks[i].active_mask = vector ? 2 : 1;
        tasks[i].core_type_index = vector ? 1 : 0;
    }
    tasks[2].fanin_ids = &left;
    tasks[3].fanin_ids = &right;
    tasks[2].fanin_count = tasks[3].fanin_count = 1;
    tasks[2].block_num = 2;
    tasks[3].block_num = 3;
    tasks[5].fanin_count = parents.size();
    tasks[5].fanin_ids = parents.data();
    tasks[5].block_num = 2;

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get()));
    ASSERT_TRUE(plan->waits.summarized_fanins.back());
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));
    HostTables<6> tables;
    ASSERT_TRUE(tables.bind(image, std::vector<bool>(tasks.size(), true)));
    const auto &counters = tables.counters;
    EXPECT_EQ(counters[0].hscb_group_plus_one, 0U);
    EXPECT_NE(counters[1].hscb_group_plus_one, 0U);
    EXPECT_EQ(counters[1].completion_notify_target, 1U);
    EXPECT_EQ(counters[2].completion_notify_target, 3U);
    EXPECT_EQ(counters[3].completion_notify_target, 3U);
    for (const auto producer : parents)
        EXPECT_EQ(counters[producer].hscb_group_plus_one, 0U);
}

TEST(A6CalendarHscb, KeepsDistributedFaninProducersPollable) {
    constexpr uint32_t clusters = 3;
    const std::array<int32_t, 3> parents{0, 1, 2};
    std::vector<TaskInput> tasks(4);
    for (uint32_t producer = 0; producer < parents.size(); ++producer)
        tasks[producer].active_mask = 1;
    auto &consumer = tasks.back();
    consumer.active_mask = 2;
    consumer.core_type_index = 1;
    consumer.block_num = 2;
    consumer.fanin_count = parents.size();
    consumer.fanin_ids = parents.data();

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get()));
    ASSERT_TRUE(plan->waits.summarized_fanins.back());
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));
    ASSERT_TRUE(image.fused_fanins.empty());

    HostTables<4> tables;
    ASSERT_TRUE(tables.bind(image, {true, true, true, true}));
    for (uint32_t producer = 0; producer < parents.size(); ++producer)
        EXPECT_EQ(tables.counters[producer].hscb_group_plus_one, 0U);
    uint32_t helper_waits = 0;
    for (const auto &patch : image.waits) {
        if (patch.kind != RangeCalendarImage::WaitKind::FANIN_PRODUCER) continue;
        const auto wait = image.load<CalendarWait>(patch.offset);
        EXPECT_EQ(wait.read_cmd & CALENDAR_WAIT_TAG_MASK, CALENDAR_WAIT_NOTIFY);
        EXPECT_EQ(wait.read_cmd & ~CALENDAR_WAIT_TAG_MASK, tables.counters[patch.index].completion_notify_address);
        EXPECT_EQ(wait.target, tables.counters[patch.index].completion_notify_target);
        ++helper_waits;
    }
    EXPECT_EQ(helper_waits, parents.size());
}
#endif

}  // namespace
}  // namespace simpler::percounter
