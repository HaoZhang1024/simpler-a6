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

#include "calendar_image.h"

#include <algorithm>
#include <map>

namespace simpler::percounter {

namespace {

uint64_t calendar_counter_add_command(uint64_t address) {
    if constexpr (CALENDAR_COMPLETION_IN_GM) {
        return address % alignof(CalendarGmCounter) == 0 ? address : 0;
    }
    return a5_soc_sram_add_address(address);
}

uint64_t range_add_command(const PercounterCounter &counter) {
    return calendar_counter_add_command(counter.completion_notify_address);
}

// A cumulative slot may use HSCB only when every contributing task completes
// on return. Distributed fan-in helpers must be able to poll all producers.
std::vector<uint32_t> calendar_hscb_groups(
    const RangeCalendarImage &image, const std::vector<bool> &completes_on_return, uint32_t &group_count
) {
    const auto &completion = image.completion;
    std::vector<uint32_t> groups(completion.slot_count);
    std::vector<bool> eligible(completion.slot_count, true);
    group_count = 0;
    if (completes_on_return.empty() || image.uses_cluster_input_share) return groups;
    for (size_t task = 0; task < completion.tasks.size(); ++task) {
        const auto slot = completion.tasks[task].slot;
        if (slot != UINT32_MAX &&
            (!image.hscb_executable[task] || task >= completes_on_return.size() || !completes_on_return[task]))
            eligible[slot] = false;
    }
    for (const auto &wait : image.waits) {
        if (wait.kind != RangeCalendarImage::WaitKind::FANIN_PRODUCER &&
            wait.kind != RangeCalendarImage::WaitKind::FUSED_PRODUCER)
            continue;
        if (wait.index >= completion.tasks.size()) continue;
        const auto slot = completion.tasks[wait.index].slot;
        if (slot != UINT32_MAX) eligible[slot] = false;
    }
    for (size_t slot = 0; slot < groups.size() && group_count < CALENDAR_HSCB_GROUP_LIMIT; ++slot) {
        if (eligible[slot]) groups[slot] = ++group_count;
    }
    return groups;
}

void calendar_hscb_clear_paced_waits(RangeCalendarImage &image, const CalendarRangeHeader &header) {
    // Paced polling handles GM counters. HSCB waits consume credits on the hardware path.
    for (uint32_t i = 0; i < header.range_count; ++i) {
        const auto range = image.load<CalendarRange>(header.range_offset + i * sizeof(CalendarRange));
        for (uint32_t j = 0; j < range.row_count; ++j) {
            const auto offset = range.rows_offset + j * sizeof(CalendarExecutionRow);
            auto row = image.load<CalendarExecutionRow>(offset);
            if ((row.flags & CALENDAR_EXEC_PACED_WAIT) == 0) continue;
            const auto dispatch = image.load<CalendarDispatch>(
                range.binding_offset + calendar_dispatch_offset(row.dispatch_and_barriers)
            );
            for (uint32_t k = 0; k < row.wait_count; ++k) {
                const auto wait =
                    image.load<CalendarWait>(range.binding_offset + dispatch.waits_offset + k * sizeof(CalendarWait));
                if ((wait.read_cmd & CALENDAR_WAIT_TAG_MASK) == CALENDAR_WAIT_NOTIFY && (wait.target >> 32) != 0) {
                    row.flags &= ~CALENDAR_EXEC_PACED_WAIT;
                    image.store(offset, row);
                    break;
                }
            }
        }
    }
}

}  // namespace

CalendarWait range_completion_wait(const PercounterCounter &counter, uint32_t task) {
    if constexpr (CALENDAR_USE_HSCB) {
        if (counter.hscb_group_plus_one != 0)
            return {
                counter.completion_notify_address | CALENDAR_WAIT_NOTIFY,
                (uint64_t{counter.hscb_group_plus_one} << 32) | counter.completion_notify_target
            };
    }
    if (counter.calendar_defer_bit == 0)
        return {counter.completion_notify_address | CALENDAR_WAIT_NOTIFY, counter.completion_notify_target};
    const auto bit = static_cast<uint32_t>(__builtin_ctz(counter.calendar_defer_bit));
    return {
        counter.completion_notify_address | CALENDAR_WAIT_DEFER,
        (uint64_t{task} << 32) | (uint64_t{bit} << 24) | counter.completion_notify_target
    };
}

bool bind_range_calendar(
    RangeCalendarImage &image, uint64_t base, const PercounterLayout &layout, void *host,
    const std::vector<uint64_t> &notifications, const std::vector<bool> &completes_on_return
) {
    const auto header = image.load<CalendarRangeHeader>(0);
    if (image.completion.tasks.size() != layout.task_count || notifications.size() != header.notify_slots_count)
        return false;
    if (image.completion.slot_count > notifications.size() ||
        std::any_of(image.completion.tasks.begin(), image.completion.tasks.end(), [&](const auto &mapped) {
            return mapped.slot != UINT32_MAX && mapped.slot >= image.completion.slot_count;
        }))
        return false;
    for (size_t i = 0; i < notifications.size(); ++i) {
        if (calendar_counter_add_command(notifications[i]) == 0) return false;
        image.store(header.notify_slots_offset + static_cast<uint32_t>(i * sizeof(uint64_t)), notifications[i]);
    }
    auto *control = region_at<PercounterControl>(host, layout.control_offset);
    std::vector<uint32_t> hscb_groups;
    if constexpr (CALENDAR_USE_HSCB) {
        if (image.hscb_executable.size() != layout.task_count) return false;
        hscb_groups = calendar_hscb_groups(image, completes_on_return, control->hscb_group_count);
    }
    auto *counters = region_at<PercounterCounter>(host, layout.counters_offset);
    for (size_t task_id = 0; task_id < image.completion.tasks.size(); ++task_id) {
        const auto &mapped = image.completion.tasks[task_id];
        if (mapped.slot == UINT32_MAX) continue;
        auto &counter = counters[task_id];
        counter.completion_notify_address = notifications[mapped.slot];
        counter.completion_notify_target = mapped.target;
        counter.calendar_defer_bit = mapped.defer_bit;
        if constexpr (CALENDAR_USE_HSCB) counter.hscb_group_plus_one = hscb_groups[mapped.slot];
    }
    std::copy(image.sync_widths.begin(), image.sync_widths.end(), control->max_sync_blocks);
    std::map<uint32_t, uint64_t> ready_address;
    if (layout.graph_invocation_count != 0) {
        auto *records = region_at<PercounterGraphInvocation>(host, layout.graph_invocations_offset);
        std::map<uint32_t, PercounterGraphInvocation> by_shell;
        for (uint32_t i = 0; i < layout.graph_invocation_count; ++i)
            by_shell.emplace(static_cast<uint32_t>(records[i].shell_task_id), records[i]);
        if (by_shell.size() != image.graph_shells.size()) return false;
        for (size_t i = 0; i < image.graph_shells.size(); ++i) {
            const uint32_t shell = image.graph_shells[i];
            const auto record = by_shell.find(shell);
            if (record == by_shell.end()) return false;
            records[i] = record->second;
            ready_address.emplace(
                shell, base + layout.graph_invocations_offset + i * sizeof(PercounterGraphInvocation) +
                           offsetof(PercounterGraphInvocation, calendar_ready)
            );
        }
    }
    const size_t first_phase_slot = image.completion.slot_count;
    const size_t first_fanin_slot = first_phase_slot + image.phase_slot_count;
    for (const auto &group : image.fused_fanins) {
        const size_t slot = first_fanin_slot + group.slot;
        if (slot >= notifications.size()) return false;
        for (uint32_t member = 0; member < group.producer_count; ++member) {
            const uint32_t producer = group.producers[member];
            if (producer >= layout.task_count || counters[producer].completion_notify_address != 0) return false;
            auto &counter = counters[producer];
            counter.completion_notify_address = notifications[slot];
            counter.completion_notify_target = group.credits;
            if ((group.defer_mask & (uint32_t{1} << member)) != 0)
                counter.calendar_defer_bit = uint32_t{1} << (24 + member);
        }
    }
    std::vector<CalendarWait> phase_waits(image.phase_ends.size());
    std::vector<uint64_t> phase_add(image.phase_ends.size(), 0);
    for (size_t phase = 0; phase < image.phase_ends.size(); ++phase) {
        const auto &end = image.phase_ends[phase];
        if (end.task != UINT32_MAX) {
            const auto &counter = counters[end.task];
            if (counter.completion_notify_address == 0 || image.completion.tasks[end.task].slot == UINT32_MAX)
                return false;
            phase_waits[phase] = range_completion_wait(counter, end.task);
        } else if (end.slot != UINT32_MAX) {
            const uint64_t set = notifications[first_phase_slot + end.slot];
            phase_waits[phase] = {set | CALENDAR_WAIT_NOTIFY, end.contributors};
            phase_add[phase] = calendar_counter_add_command(set);
        }
    }
    for (const auto &patch : image.waits) {
        switch (patch.kind) {
        case RangeCalendarImage::WaitKind::COMPLETION:
        case RangeCalendarImage::WaitKind::FANIN_PRODUCER:
        case RangeCalendarImage::WaitKind::FUSED_PRODUCER: {
            if (patch.index >= layout.task_count || counters[patch.index].completion_notify_address == 0) return false;
            const bool fused = image.completion.tasks[patch.index].slot == UINT32_MAX;
            if (fused != (patch.kind == RangeCalendarImage::WaitKind::FUSED_PRODUCER)) return false;
            image.store(patch.offset, range_completion_wait(counters[patch.index], patch.index));
            break;
        }
        case RangeCalendarImage::WaitKind::BARRIER_DEFER:
            if (patch.index >= layout.task_count || patch.target == 0 || patch.target > CALENDAR_COUNT_MASK)
                return false;
            image.store(
                patch.offset, CalendarWait{CALENDAR_WAIT_GM_TARGET, (uint64_t{patch.index} << 32) | patch.target}
            );
            break;
        case RangeCalendarImage::WaitKind::PHASE_END:
            if (patch.index >= phase_waits.size() || phase_waits[patch.index].read_cmd == 0) return false;
            image.store(patch.offset, phase_waits[patch.index]);
            break;
        case RangeCalendarImage::WaitKind::FANIN: {
            const size_t slot = first_fanin_slot + patch.index;
            if (slot >= notifications.size()) return false;
            image.store(patch.offset, CalendarWait{notifications[slot] | CALENDAR_WAIT_NOTIFY, patch.target});
            break;
        }
        case RangeCalendarImage::WaitKind::FUSED_FANIN: {
            if (patch.index >= image.fused_fanins.size()) return false;
            const auto &group = image.fused_fanins[patch.index];
            const size_t slot = first_fanin_slot + group.slot;
            if (slot >= notifications.size()) return false;
            const uint64_t target = (uint64_t{group.producer_count} << 32) | group.credits;
            image.store(patch.offset, CalendarWait{notifications[slot] | CALENDAR_WAIT_FUSED_FANIN, target});
            break;
        }
        case RangeCalendarImage::WaitKind::MATERIALIZED:
            if (const auto ready = ready_address.find(patch.index); ready != ready_address.end())
                image.store(patch.offset, CalendarWait{ready->second | CALENDAR_WAIT_GM_TARGET, patch.target});
            else return false;
            break;
        }
    }
    for (const auto &patch : image.dispatches) {
        auto record = image.load<CalendarDispatch>(patch.offset);
        const auto &counter = counters[patch.global_task];
        const bool barrier_only =
            !image.barrier_only_completion.empty() && image.barrier_only_completion[patch.global_task];
        if (counter.completion_notify_address == 0 && !barrier_only) return false;
        record.done_add_cmd = barrier_only ? 0 : range_add_command(counter);
        if constexpr (CALENDAR_USE_HSCB) {
            if (counter.hscb_group_plus_one != 0)
                record.done_add_cmd = (uint64_t{counter.hscb_group_plus_one - 1} << 1) | CALENDAR_HSCB_RECORD_BIT;
        }
        if (patch.shell < 0) {
            record.kernel_entry = counter.function_addresses[patch.role];
            record.args_address = counter.arguments_address;
            record.prefetch_word = calendar_argument_prefetch_word(counter.prefetch);
        }
        image.store(patch.offset, record);
    }
    if constexpr (CALENDAR_USE_HSCB) {
        if (control->hscb_group_count != 0) calendar_hscb_clear_paced_waits(image, header);
    }
    for (const auto &patch : image.extras) {
        auto extra = image.load<CalendarExecutionExtra>(patch.offset);
        if (patch.shell >= 0) {
            const auto &task = image.completion.tasks[patch.global_task];
            const auto &shell_counter = image.completion.tasks[patch.shell];
            extra.shell_add_cmd = task.slot == shell_counter.slot && task.target == shell_counter.target ?
                                      0 :
                                      range_add_command(counters[patch.shell]);
        } else {
            extra.predicate_address = counters[patch.global_task].predicate_address;
        }
        image.store(patch.offset, extra);
    }
    for (const auto &tail : image.tails) {
        if (tail.phase >= phase_add.size()) return false;
        auto range = image.load<CalendarRange>(tail.range);
        range.tail_add_cmd = phase_add[tail.phase];
        image.store(tail.range, range);
    }
    return true;
}

}  // namespace simpler::percounter
