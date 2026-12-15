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

#include "inner_kernel.h"
#include "runtime_types.h"

#include "lane_loop.h"
#include "calendar_image.h"
#include "calendar_plan.h"

#include <gtest/gtest.h>

#include <array>
#include <atomic>
#include <thread>

namespace {
using namespace simpler::percounter;

alignas(64) std::array<uint8_t, PLATFORM_SSBUF_SIZE> ssbuf;
thread_local void *invocation_context = nullptr;

TEST(A6CalendarTopology, PlansHostStateForEveryClusterInTheFullWaveChain) {
    constexpr uint32_t clusters = 54;
    constexpr uint32_t workers = 108;
    // Five full waves and one single-block stage, four of them MIX.
    constexpr uint64_t blocks = 5 * clusters + 1;
    PercounterLayout layout{};
    ASSERT_TRUE(plan_layout(6, blocks, &layout, clusters, 4));
    EXPECT_TRUE(layout.requires_mix_init);
    EXPECT_TRUE(plan_layout(6, blocks, &layout, clusters, 4, {}, 0, 2, false, workers));
    EXPECT_FALSE(plan_layout(6, blocks, &layout, clusters + 1, 4));
    EXPECT_FALSE(plan_layout(6, blocks, &layout, clusters, 4, {}, 0, 2, false, workers + 1));
}

TEST(A6CalendarTopology, UsesOneVectorPerCubeAndRejectsUnavailableRoles) {
    constexpr uint32_t clusters = 54;
    static_assert(PLATFORM_CORES_PER_BLOCKDIM == 2);

    TaskInput mix{};
    mix.active_mask = 3;
    mix.is_mix = true;
    mix.sync_start = true;
    mix.block_num = clusters;
    mix.subtask_count = 2;
    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases({mix}, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    const auto &tasks = phases.front().tasks;
    ASSERT_TRUE(build_static_calendar(tasks, clusters, {}, plan.get()));

    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases.front(), plan, false}}, {}, 1, clusters, &image));
    const auto header = image.load<CalendarRangeHeader>(0);
    ASSERT_EQ(header.worker_count, 2 * clusters);
    ASSERT_EQ(header.boundary_count, 0U);
    for (uint32_t worker = 0; worker < header.worker_count; ++worker) {
        const auto lane = image.load<CalendarLane>(header.lanes_offset + worker * sizeof(CalendarLane));
        ASSERT_EQ(lane.row_count, 1U);
        const auto row = image.load<CalendarExecutionRow>(lane.rows_offset);
        EXPECT_EQ(row.flags & CALENDAR_EXEC_ROLE_MASK, worker >= clusters ? 1 : 0);
        EXPECT_EQ(row.block_index, worker % clusters);
        ASSERT_EQ(row.flags & CALENDAR_EXEC_ZERO_MIX_DELTA, 0U);
        // The first C and V both carry ordinal 1. C is the leader, so the
        // packed join names C in the tag and the other lane in the payload.
        EXPECT_EQ(row.mix_delta & CALENDAR_JOIN_TAG, 1U);
        EXPECT_EQ(row.mix_delta & CALENDAR_JOIN_RELEASE, 0U);
        EXPECT_EQ((row.mix_delta & UINT16_MAX) >> CALENDAR_JOIN_PAYLOAD_SHIFT, 1U);
    }

    TaskInput vec{};
    vec.active_mask = 2;
    vec.core_type_index = 1;
    vec.sync_start = true;
    vec.block_num = clusters + 1;
    CalendarPlan invalid;
    EXPECT_FALSE(build_static_calendar({vec}, clusters, {}, &invalid));
    for (uint8_t mask : {4, 5, 6, 7}) {
        uint8_t type = 0;
        EXPECT_EQ(task_placement_from_active_mask(mask, &type), TaskPlacement::UNSUPPORTED);
    }
}

struct Results {
    int64_t input{11};
    std::atomic<int64_t> ordinary{0};
    std::atomic<int64_t> cube{0};
    std::atomic<int64_t> vector{0};
    std::atomic<int64_t> output{0};
    std::array<std::atomic<int>, 4> calls{};
};

template <int stage>
void kernel(int64_t *args) {
    auto &data = *reinterpret_cast<Results *>(args[0]);
    ++data.calls[stage];
    if (get_block_idx(args) != 0 || get_block_num(args) != 1 || get_sub_block_id(args) != 0) return;
    if constexpr (stage == 0) data.ordinary = data.input + 1;
    if constexpr (stage == 1) data.cube = data.ordinary.load() * 2;
    if constexpr (stage == 2) data.vector = data.ordinary.load() * 3;
    if constexpr (stage == 3) data.output = data.cube.load() + data.vector.load();
}

TEST(A6CalendarExecution, MixLeaderWaitsForPeerOrdinalInInlineAndTableRows) {
    // One ordinal late must still block. EXIT makes an unsatisfied wait
    // return false on the simulator without relying on a timeout.
    alignas(64) uint32_t lifecycle = AICORE_LIFECYCLE_EXIT_BIT;
    constexpr uint32_t base = 17, own = 3;
    LaneConfig cfg{};
    cfg.lifecycle_notify = &lifecycle;
    const auto check = [&](uint32_t leader, uint32_t peer_ordinal) {
        percounter_clear_mix_signal();
        cfg.cluster_lane = leader;
        cfg.bind_ssbuf(percounter_ssbuf_region(platform_ssbuf_hardware_base_address()));
        const uint32_t peer = 1 - leader;
        CalendarLocalJoin join{};
        join.leader_lane = leader;
        join.arrive[leader] = own;
        join.arrive[peer] = peer_ordinal;
        const uint32_t word = calendar_inline_join(join, leader);
        ASSERT_EQ(word != 0, peer_ordinal < CALENDAR_JOIN_LOW_LIMIT);
        const auto *table = word ? nullptr : &join;
        auto *signal = &cfg.ssbuf->mix;
        bool ordered = false;
        percounter_ssbuf_store_release(&signal->arrive[peer], base + peer_ordinal - 1);
        EXPECT_FALSE(
            percounter_calendar_enter<false>(
                cfg, table, nullptr, 0, base, own, leader, word, 1, false, 0, 0, false, ordered
            )
        );
        EXPECT_EQ(percounter_ssbuf_load_field(&signal->release[leader]), 0U);
        percounter_ssbuf_store_release(&signal->arrive[peer], base + peer_ordinal);
        EXPECT_TRUE(
            percounter_calendar_enter<true>(
                cfg, table, nullptr, 0, base, own, leader, word, 1, false, 0, 0, false, ordered
            )
        );
        EXPECT_TRUE(ordered);
        EXPECT_EQ(percounter_ssbuf_load_field(&signal->release[leader]), base + own);
    };
    for (uint32_t leader : {0U, 1U}) {
        check(leader, 1);
        check(leader, CALENDAR_JOIN_LOW_LIMIT - 1);
        check(leader, CALENDAR_JOIN_LOW_LIMIT);
    }
}

TEST(A6CalendarExecution, RunsOrdinaryMixAndDependentOrdinaryOnOneCubeVectorPair) {
    const std::array<int32_t, 2> dependencies{0, 1};
    std::vector<TaskInput> tasks(3);
    tasks[0].active_mask = 1;
    tasks[1].active_mask = 3;
    tasks[1].is_mix = true;
    tasks[1].subtask_count = 2;
    tasks[1].fanin_ids = &dependencies[0];
    tasks[1].fanin_count = 1;
    tasks[2].active_mask = 2;
    tasks[2].core_type_index = 1;
    tasks[2].fanin_ids = &dependencies[1];
    tasks[2].fanin_count = 1;

    std::vector<CalendarPhase> phases;
    ASSERT_TRUE(plan_calendar_phases(tasks, {}, &phases));
    auto plan = std::make_shared<CalendarPlan>();
    ASSERT_TRUE(build_static_calendar(phases.front().tasks, 1, {}, plan.get()));
    RangeCalendarImage image;
    ASSERT_TRUE(build_range_calendar({{&phases.front(), plan, false}}, {}, 3, 1, &image));
    PercounterLayout layout{};
    ASSERT_TRUE(plan_layout(3, 3, &layout, 1, 1));

    struct alignas(128) Sector {
        std::array<uint8_t, 128> bytes{};
    };
    const auto header = image.load<CalendarRangeHeader>(0);
    uint64_t calendar_offset = 0;
    ASSERT_TRUE(scheduler_layout_checked_align(layout.total_size, alignof(Sector), &calendar_offset));
    uint64_t total = calendar_offset + header.execution_bytes;
    uint64_t gm_offset = 0;
    if constexpr (CALENDAR_COMPLETION_IN_GM) {
        ASSERT_TRUE(scheduler_layout_reserve(
            &total, header.notify_slots_count * sizeof(CalendarGmCounter), alignof(CalendarGmCounter), &gm_offset
        ));
    }
    std::vector<Sector> region((total + sizeof(Sector) - 1) / sizeof(Sector));
    void *base = region.data();
    ASSERT_TRUE(build_tables(tasks, layout, base, {0, tasks.size()}, {}));
    auto *control = region_at<PercounterControl>(base, layout.control_offset);
    EXPECT_EQ(control->completion_counter_mode, CALENDAR_COUNTER_MODE);
    control->calendar_offset = calendar_offset - layout.control_offset;
    control->image_bytes = total - layout.control_offset;
    control->cluster_count = 1;
    control->aiv_per_cluster = 1;
    control->scheduler_timeout_cycles = PLATFORM_PROF_SYS_CNT_FREQ;
    Results data;
    DispatchPayload args{};
    args.args[0] = reinterpret_cast<uint64_t>(&data);
    auto *counters = region_at<PercounterCounter>(base, layout.counters_offset);
    counters[0].function_addresses[0] = reinterpret_cast<uint64_t>(&kernel<0>);
    counters[1].function_addresses[0] = reinterpret_cast<uint64_t>(&kernel<1>);
    counters[1].function_addresses[1] = reinterpret_cast<uint64_t>(&kernel<2>);
    counters[2].function_addresses[1] = reinterpret_cast<uint64_t>(&kernel<3>);
    for (size_t i = 0; i < tasks.size(); ++i)
        counters[i].arguments_address = reinterpret_cast<uint64_t>(&args);
    std::vector<Sector> notifications(CALENDAR_COMPLETION_IN_GM ? 0 : header.notify_slots_count);
    std::vector<uint64_t> addresses;
    if constexpr (CALENDAR_COMPLETION_IN_GM) {
        auto *slots = region_at<CalendarGmCounter>(base, gm_offset);
        for (uint32_t i = 0; i < header.notify_slots_count; ++i)
            addresses.push_back(reinterpret_cast<uint64_t>(slots + i));
        auto bad_addresses = addresses;
        ASSERT_FALSE(bad_addresses.empty());
        ++bad_addresses.front();
        EXPECT_FALSE(bind_range_calendar(image, layout, base, bad_addresses));
    } else {
        for (auto &word : notifications)
            addresses.push_back(reinterpret_cast<uint64_t>(word.bytes.data()));
    }
    ASSERT_TRUE(bind_range_calendar(image, layout, base, addresses));
    for (const auto &patch : image.dispatches) {
        const auto dispatch = image.load<CalendarDispatch>(patch.offset);
        const auto set = counters[patch.global_task].completion_notify_address;
        if (set != 0) EXPECT_EQ(dispatch.done_add_cmd, CALENDAR_COMPLETION_IN_GM ? set : set + 0x20U);
    }
    std::memcpy(region_at<uint8_t>(base, calendar_offset), image.bytes.data(), image.bytes.size());
    simpler_sim_install_invocation_context_hooks(
        [](void *value) {
            invocation_context = value;
            return 0;
        },
        [] {
            return invocation_context;
        }
    );
    alignas(64) uint32_t lifecycle = 2;
    const auto cube_binding = percounter_prepare_lane_binding(control, 0, 1);
    const auto vector_binding = percounter_prepare_lane_binding(control, 1, 1);
    percounter_clear_mix_signal();
    LaneConfig cube_cfg{}, vector_cfg{};
    std::thread vector([&] {
        run_percounter_lane<false, false>(control, 1, CoreType::AIV, &lifecycle, vector_binding, vector_cfg);
    });
    run_percounter_lane<false, false>(control, 0, CoreType::AIC, &lifecycle, cube_binding, cube_cfg);
    vector.join();
    simpler_sim_install_invocation_context_hooks(nullptr, nullptr);
    EXPECT_EQ(control->lane_error, 0U);
    EXPECT_EQ(data.output.load(), 60);
    for (const auto &calls : data.calls)
        EXPECT_EQ(calls.load(), 1);
    const auto &sink = counters[2];
    ASSERT_NE(sink.completion_notify_address, 0U);
    EXPECT_EQ(sink.completion_notify_target, 4U);
    EXPECT_EQ(
        percounter_calendar_read(*reinterpret_cast<volatile uint32_t *>(sink.completion_notify_address)),
        sink.completion_notify_target
    );
}
}  // namespace

volatile uint8_t *sim_get_reg_base() {
    static thread_local std::array<uint8_t, SIM_REG_TOTAL_SIZE> registers{};
    return registers.data();
}
uint32_t sim_get_physical_core_id() { return 0; }
uint64_t platform_ssbuf_hardware_base_address() { return reinterpret_cast<uint64_t>(ssbuf.data()); }
uint32_t get_aicore_profiling_flag() { return 0; }
uint64_t get_aicore_pmu_reg_base() { return 0; }
ChipSwimlaneActiveHead *get_chip_swimlane_aicore_head() { return nullptr; }
