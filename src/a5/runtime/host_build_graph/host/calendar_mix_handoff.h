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

#include <algorithm>
#include <vector>

#include "calendar_image.h"
#include "calendar_template.h"
#include "calendar_phases.h"

namespace simpler::percounter::range_calendar_detail {

// A partial wave still uses the full physical barrier. On each lane find a
// boundary between a producer (or its ancestor) and the first descendant.
// Require a descendant-only suffix: no task, including a MIX join or an
// independent branch, can straddle this cut. Every lane crosses cuts in order.
inline bool mix_cut(
    const CalendarPhase &phase, const RangeCalendarTemplate &layout, uint32_t producer,
    const std::vector<bool> &ancestors, const std::vector<uint32_t> &previous, std::vector<uint32_t> &cut
) {
    std::vector<bool> after(phase.tasks.size());
    for (size_t i = producer + 1; i < after.size(); ++i)
        for (const auto pred : phase.fanins[i])
            if (pred == static_cast<int32_t>(producer) || after[pred]) {
                after[i] = true;
                break;
            }
    const auto task = [&](uint32_t row) {
        return percounter_order_task_id(layout.rows[row].entry);
    };
    for (size_t worker = 0; worker < layout.worker_count; ++worker) {
        const auto start = layout.indexes[worker];
        const auto end = layout.indexes[worker + 1];
        uint32_t i = start;
        while (i < end && !after[task(i)])
            ++i;
        if (i == start || i == end || i <= previous[worker] || !ancestors[task(i - 1)]) return false;
        cut[worker] = i;
        for (; i < end; ++i)
            if (!after[task(i)]) return false;
    }
    return true;
}

// Only single-consumer MIX -> Cube edges on one synchronous dependency chain
// may share a group. Task numbers alone cannot establish the credit order.
inline bool plan_mix_handoffs(
    const CalendarPhase &phase, MixHandoff mode, RangeCalendarTemplate &layout, RangeCalendarImage &image,
    std::vector<CalendarBarrierKind> &barriers
) {
    const auto n = phase.tasks.size();
    if (n != image.completion.tasks.size() || image.uses_cluster_input_share || !barriers.empty()) return false;
    std::vector<uint32_t> users(n);
    for (size_t i = 0; i < n; ++i) {
        const auto &t = phase.tasks[i];
        if (phase.task_ids[i] != i || t.has_predicate || t.may_defer || t.inline_completed || t.active_mask == 0 ||
            t.timing_slot != TASK_TIMING_SLOT_NONE)
            return false;
        for (auto p : phase.fanins[i])
            ++users[p];
    }
    std::vector<uint32_t> previous(layout.worker_count), cut(layout.worker_count);
    std::vector<bool> move(n);
    image.barrier_only_completion.resize(n);
    size_t prior_consumer = n;
    const auto offset = [&](uint32_t row) {
        return static_cast<uint32_t>(layout.rows_offset + row * sizeof(CalendarExecutionRow));
    };
    for (uint32_t b = 0; b < n; ++b) {
        const auto &to = phase.tasks[b];
        if (to.active_mask != 1 || to.sync_start || phase.fanins[b].size() != 1) continue;
        const uint32_t a = phase.fanins[b].front();
        const auto &from = phase.tasks[a];
        if (from.active_mask != 3 || !from.is_mix || from.sync_start || users[a] != 1) continue;
        if (image.completion.tasks[a].slot == UINT32_MAX || !layout.polls_task_fanins[b] ||
            layout.barrier_waits.task_fanins[b] != phase.fanins[b] || layout.barrier_waits.summarized_fanins[b])
            return false;
        std::vector<bool> ancestors(n);
        ancestors[a] = true;
        for (uint32_t end = a + 1; end > 0; --end) {
            if (!ancestors[end - 1]) continue;
            for (auto pred : phase.fanins[end - 1])
                ancestors[pred] = true;
        }
        if (prior_consumer != n && !ancestors[prior_consumer]) return false;
        prior_consumer = b;
        if (mode == MixHandoff::Counter || !mix_cut(phase, layout, a, ancestors, previous, cut)) {
            move[a] = mode != MixHandoff::Barrier;
            continue;
        }
        // Keep the original worker order and local join ordinals. Only the
        // direct consumer drops its wait; other lanes retain all dependencies.
        for (auto i : cut) {
            auto row = image.load<CalendarExecutionRow>(offset(i));
            row.flags |= CALENDAR_EXEC_BARRIER_RECEIVE;
            row.dispatch_and_barriers |= 1U;  // CalendarBarrierKind::Mix entry tag.
            image.store(offset(i), row);
        }
        previous = cut;
        barriers.push_back(CalendarBarrierKind::Mix);
        image.barrier_only_completion[a] = true;
        layout.polls_task_fanins[b] = false;
        for (uint32_t i = 0; i < layout.rows.size(); ++i) {
            const auto id = percounter_order_task_id(layout.rows[i].entry);
            if (id != a && id != b) continue;
            auto row = image.load<CalendarExecutionRow>(offset(i));
            if (id == a) {
                row.flags |= CALENDAR_EXEC_BARRIER_ONLY_COMPLETION;
            } else {
                if ((row.flags & CALENDAR_EXEC_BARRIER_RECEIVE) == 0 || row.wait_count != 1) return false;
                row.wait_count = 0;
                row.flags &= ~(CALENDAR_EXEC_INLINE_WAIT | CALENDAR_EXEC_PACED_WAIT);
            }
            image.store(offset(i), row);
        }
    }
    if (prior_consumer == n || (mode != MixHandoff::Counter && barriers.empty())) return false;

    // Removing credits must adjust every later target on the old chain.
    // Keep all other slot identities stable, including fan-in helper slots.
    auto &completion = image.completion;
    std::vector<uint32_t> totals(completion.slot_count);
    uint32_t dedicated = 0;
    for (size_t i = 0; i < n; ++i) {
        auto &counter = completion.tasks[i];
        if (counter.slot == UINT32_MAX) continue;
        const auto &task = phase.tasks[i];
        const uint64_t credits = uint64_t{static_cast<uint32_t>(task.block_num)} * task.subtask_count;
        if (image.barrier_only_completion[i]) {
            counter = {};
        } else if (move[i]) {
            if (credits > CALENDAR_COUNT_MASK - dedicated) return false;
            dedicated += static_cast<uint32_t>(credits);
            counter = {completion.slot_count, dedicated, 0};
        } else {
            totals[counter.slot] += static_cast<uint32_t>(credits);
            counter.target = totals[counter.slot];
        }
    }
    if (dedicated != 0) image.dedicated_mix_slot = completion.slot_count++;
    image.requires_synchronous_calls = true;
    return true;
}

}  // namespace simpler::percounter::range_calendar_detail
