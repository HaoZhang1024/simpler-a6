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

TEST(A6CalendarHandoff, OnlyUseProvenWholeCohortCuts) {
    // All workers execute the first MIX and have a descendant after it.
    // The last MIX has a Cube consumer but no subsequent Vector work.
    constexpr int32_t clusters = 2;
    const std::array<int32_t, 3> parents{0, 1, 2};
    std::vector<TaskInput> tasks(4);
    for (int i = 0; i < 4; ++i) {
        auto &t = tasks[i];
        t.is_mix = i % 2 == 0;
        t.active_mask = t.is_mix ? 3 : 1;
        t.core_type_index = 0;
        t.block_num = clusters;
        t.subtask_count = t.is_mix ? 2 : 1;
        if (i != 0) {
            t.fanin_ids = &parents[i - 1];
            t.fanin_count = 1;
        }
    }
    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    ASSERT_EQ(phases.size(), 1U);
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get(), {.stable_mix_blocks = true}));
    for (auto mode : {MixHandoff::Counter, MixHandoff::Barrier, MixHandoff::Combined}) {
        RangeCalendarImage image;
        ASSERT_TRUE(build_range_calendar({{&phases[0], plan, false, mode}}, {}, tasks.size(), clusters, &image));
        HostTables<4> tables;
        ASSERT_TRUE(tables.bind(image, {true, true, true, true}));
        const auto header = image.load<CalendarRangeHeader>(0);
        const bool with_barrier = mode != MixHandoff::Counter;
        EXPECT_EQ(header.barrier_count, with_barrier ? 1U : 0U);
        if (with_barrier) {
            EXPECT_EQ(tables.counters[0].completion_notify_address, 0U);
        } else {
            EXPECT_EQ(tables.counters[0].hscb_group_plus_one, tables.counters[2].hscb_group_plus_one);
            EXPECT_EQ(tables.counters[0].completion_notify_target, 4U);
        }
        if (mode != MixHandoff::Barrier) {
            EXPECT_NE(tables.counters[2].hscb_group_plus_one, 0U);
            EXPECT_EQ(tables.counters[2].completion_notify_target, with_barrier ? 4U : 8U);
        }
        for (unsigned w = 0; w < header.worker_count; ++w) {
            auto lane = image.load<CalendarLane>(header.lanes_offset + w * sizeof(CalendarLane));
            unsigned seen = 0;
            for (unsigned i = 0; i < lane.row_count; ++i) {
                auto row = image.load<CalendarExecutionRow>(lane.rows_offset + i * sizeof(CalendarExecutionRow));
                auto dispatch = image.load<CalendarDispatch>(calendar_dispatch_offset(row.dispatch_and_barriers));
                if (row.flags & CALENDAR_EXEC_BARRIER_RECEIVE) ++seen;
                if (dispatch.profile_task_id == 1 && with_barrier) EXPECT_EQ(row.wait_count, 0);
            }
            EXPECT_EQ(seen, header.barrier_count);
        }
        EXPECT_FALSE(tables.bind(image, {false, true, true, true}));
    }
    // Removing the dependency between the two pairs makes their credits unordered.
    tasks[2].fanin_ids = nullptr;
    tasks[2].fanin_count = 0;
    phases.clear();
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    ASSERT_EQ(phases.size(), 1U);
    plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases[0].tasks, clusters, {}, plan.get()));
    RangeCalendarImage image;
    EXPECT_FALSE(
        build_range_calendar({{&phases[0], plan, false, MixHandoff::Counter}}, {}, tasks.size(), clusters, &image)
    );
    EXPECT_TRUE(build_range_calendar({{&phases[0], plan, false}}, {}, tasks.size(), clusters, &image));
    EXPECT_EQ(image.barrier_count, 0U);
    EXPECT_EQ(image.dedicated_mix_slot, UINT32_MAX);
}
#endif

}  // namespace
}  // namespace simpler::percounter
