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
#include "host_build_graph/host/graph_cache.h"
#include "scheduler/argument_replicas.h"

#include <algorithm>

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
    if (completes_on_return.empty() || (image.uses_cluster_input_share && !CALENDAR_FULL_HWTS)) return groups;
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

// Inspect the resolved lane tables, including the copies used by nonzero
// dispatch replicas. A hardware wait cannot consume a GM fallback credit.
[[maybe_unused]] bool strict_program_valid(const RangeCalendarImage &image, const CalendarRangeHeader &header) {
    const auto slots = image.completion.slot_count;
    std::vector<uint32_t> issued(slots), targets(slots);
    for (const auto &task : image.completion.tasks)
        if (task.slot != UINT32_MAX) targets[task.slot] = std::max(targets[task.slot], task.target);
    const auto waits_valid = [&](uint32_t offset, uint32_t count) {
        if (count == 0) return true;
        if (!offset || offset > image.bytes.size() || count > (image.bytes.size() - offset) / sizeof(CalendarWait))
            return false;
        for (uint32_t i = 0; i < count; ++i) {
            const auto wait = image.load<CalendarWait>(offset + i * sizeof(CalendarWait));
            const auto group = static_cast<uint32_t>(wait.target >> 32);
            const auto threshold = static_cast<uint32_t>(wait.target);
            if ((wait.read_cmd & CALENDAR_WAIT_TAG_MASK) != CALENDAR_WAIT_NOTIFY || !group || group > slots ||
                !threshold || threshold > targets[group - 1])
                return false;
        }
        return true;
    };
    for (uint32_t worker = 0; worker < header.worker_count; ++worker) {
        const auto lane = image.load<CalendarLane>(header.lanes_offset + worker * sizeof(CalendarLane));
        if (!waits_valid(lane.exit_wait_offset, lane.exit_wait_count)) return false;
        for (uint32_t j = 0; j < lane.row_count; ++j) {
            const auto row = image.load<CalendarExecutionRow>(lane.rows_offset + j * sizeof(CalendarExecutionRow));
            const bool barrier_only = (row.flags & CALENDAR_EXEC_BARRIER_ONLY_COMPLETION) != 0;
            const bool relay = (row.flags & CALENDAR_EXEC_INPUT_FOLLOWER) != 0;
            if ((row.flags &
                 (CALENDAR_EXEC_CONTROL | CALENDAR_EXEC_PREDICATE | CALENDAR_EXEC_FANIN | CALENDAR_EXEC_INPUT_OWNER)) ||
                (row.wait_count && ((row.flags & CALENDAR_EXEC_PACED_WAIT) || relay)) ||
                ((barrier_only || relay) && (!CALENDAR_FULL_HWTS || !header.barrier_count)))
                return false;
            for (uint32_t i = 0; i < CALENDAR_DISPATCH_REPLICAS; ++i) {
                const uint64_t at =
                    calendar_dispatch_offset(row.dispatch_and_barriers) + uint64_t{i} * lane.dispatch_replica_stride;
                if (at + sizeof(CalendarDispatch) > image.bytes.size()) return false;
                const auto call = image.load<CalendarDispatch>(static_cast<uint32_t>(at));
                if (call.profile_task_id >= image.completion.tasks.size()) return false;
                const auto slot = image.completion.tasks[call.profile_task_id].slot;
                if (!waits_valid(call.waits_offset, row.wait_count)) return false;
                if (barrier_only) {
                    if (slot != UINT32_MAX || call.done_add_cmd || image.barrier_only_completion.empty() ||
                        !image.barrier_only_completion[call.profile_task_id])
                        return false;
                    continue;
                }
                if (slot >= slots || call.done_add_cmd != ((uint64_t{slot} << 1) | CALENDAR_HSCB_RECORD_BIT))
                    return false;
                if (i == 0) ++issued[slot];
            }
        }
    }
    return issued == targets;
}

void calendar_hscb_clear_paced_waits(RangeCalendarImage &image, const CalendarRangeHeader &header) {
    const auto clear = [&](uint32_t offset, uint32_t binding) {
        auto row = image.load<CalendarExecutionRow>(offset);
        if ((row.flags & CALENDAR_EXEC_PACED_WAIT) == 0) return;
        const auto dispatch =
            image.load<CalendarDispatch>(binding + calendar_dispatch_offset(row.dispatch_and_barriers));
        for (uint32_t i = 0; i < row.wait_count; ++i) {
            const auto wait = image.load<CalendarWait>(dispatch.waits_offset + i * sizeof(CalendarWait));
            if ((wait.read_cmd & CALENDAR_WAIT_TAG_MASK) == CALENDAR_WAIT_NOTIFY && (wait.target >> 32) != 0) {
                row.flags &= ~CALENDAR_EXEC_PACED_WAIT;
                image.store(offset, row);
                return;
            }
        }
    };
    // Ordinary ranges use absolute dispatch offsets; staged ranges use their binding base.
    for (uint32_t i = 0; i < header.range_count; ++i) {
        const auto range = image.load<CalendarRange>(header.range_offset + i * sizeof(CalendarRange));
        for (uint32_t j = 0; j < range.row_count; ++j)
            clear(range.rows_offset + j * sizeof(CalendarExecutionRow), range.binding_offset);
    }
}

}  // namespace

// A fresh launch relocates counter storage. Compare the logical slots and resolved
// wait targets, including the HSCB group encoded in the upper half of each target.
uint64_t calendar_binding_id(const RangeCalendarImage &image, const PercounterCounter *counters) {
    uint64_t hash = 1469598103934665603ULL;
    for (size_t i = 0; i < image.completion.tasks.size(); ++i) {
        const auto &task = image.completion.tasks[i];
        const uint64_t fields[] = {
            task.slot, counters[i].completion_notify_target, counters[i].hscb_group_plus_one,
            counters[i].calendar_defer_bit
        };
        hash = graph_hash_bytes(hash, fields, sizeof(fields));
    }
    for (const auto &patch : image.waits) {
        const auto wait = image.load<CalendarWait>(patch.offset);
        const uint64_t fields[] = {
            patch.offset, static_cast<uint64_t>(patch.kind), patch.index, wait.read_cmd & CALENDAR_WAIT_TAG_MASK,
            wait.target
        };
        hash = graph_hash_bytes(hash, fields, sizeof(fields));
    }
    return hash;
}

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
    RangeCalendarImage &image, const PercounterLayout &layout, void *host, const std::vector<uint64_t> &notifications,
    const std::vector<bool> &completes_on_return
) {
    auto header = image.load<CalendarRangeHeader>(0);
    if constexpr (CALENDAR_HWTS_MIX || CALENDAR_DIRECT_HSCB) {
        if (header.barrier_count &&
            (completes_on_return.size() != layout.task_count ||
             std::find(completes_on_return.begin(), completes_on_return.end(), false) != completes_on_return.end()))
            return false;
    }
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
    if (header.boundary_count != 0 || header.graph_order_offset != 0) {
        if (notifications.empty() || uint64_t{header.boundary_count} + header.worker_count > CALENDAR_COUNT_MASK)
            return false;
        header.progress_notify = notifications.back();
        image.store(0, header);
    }
    auto *control = region_at<PercounterControl>(host, layout.control_offset);
    std::vector<uint32_t> hscb_groups;
    if constexpr (CALENDAR_USE_HSCB) {
        if (image.hscb_executable.size() != layout.task_count) return false;
        hscb_groups = calendar_hscb_groups(image, completes_on_return, control->hscb_group_count);
        if constexpr (CALENDAR_STRICT_HSCB) {
            // No partial binding: an uncredited producer can strand a hardware waiter.
            if (image.dispatches.empty() || image.fanin_slot_count || !image.fused_fanins.empty() ||
                header.has_deferred_tasks || header.boundary_count || header.graph_order_offset ||
                layout.graph_invocation_count ||
                (!CALENDAR_FULL_HWTS && (header.barrier_count || image.uses_cluster_input_share)) ||
                !control->hscb_group_count || control->hscb_group_count != header.notify_slots_count ||
                control->hscb_group_count != image.completion.slot_count)
                return false;
            for (const auto &task : image.completion.tasks) {
                if (task.slot != UINT32_MAX &&
                    (task.defer_bit || !task.target || task.target > CALENDAR_COUNT_MASK || !hscb_groups[task.slot]))
                    return false;
            }
        }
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
    const size_t first_fanin_slot = image.completion.slot_count;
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
    for (const auto &patch : image.waits) {
        if constexpr (CALENDAR_STRICT_HSCB) {
            if (patch.kind != RangeCalendarImage::WaitKind::COMPLETION || patch.index >= layout.task_count ||
                !counters[patch.index].hscb_group_plus_one)
                return false;
        }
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
        }
    }
    for (const auto &patch : image.dispatches) {
        if constexpr (CALENDAR_STRICT_HSCB) {
            if (patch.graph_body || patch.global_task >= layout.task_count) return false;
            const bool covered = CALENDAR_FULL_HWTS && header.barrier_count && !image.barrier_only_completion.empty() &&
                                 image.barrier_only_completion[patch.global_task];
            if (!covered && !counters[patch.global_task].hscb_group_plus_one) return false;
        }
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
        if (!patch.graph_body) {
            record.kernel_entry = counter.function_addresses[patch.role];
            record.args_address = counter.arguments_address;
            record.prefetch_word = calendar_argument_prefetch_word(counter.prefetch);
        }
        for (uint32_t replica = 0; replica < CALENDAR_DISPATCH_REPLICAS; ++replica) {
            const uint32_t displacement = replica * patch.replica_stride;
            auto copy = record;
            if (!patch.graph_body && replica != 0 && counter.argument_replica_base != 0) {
                auto prefetch = counter.prefetch;
                prefetch.tensor_distance = prefetch.tensor_bytes;
                copy.prefetch_word = calendar_argument_prefetch_word(prefetch);
                copy.args_address =
                    counter.argument_replica_base + prefetch.tensor_bytes +
                    (replica - 1) * calendar_argument_copy_bytes(prefetch.tensor_bytes / sizeof(simpler::hbg::Tensor));
            }
            // External waits and extras use image offsets. Only an inline wait moves with its dispatch.
            if (record.waits_offset == patch.offset + offsetof(CalendarDispatch, inline_wait))
                copy.waits_offset += displacement;
            image.store(patch.offset + displacement, copy);
        }
    }
    if constexpr (CALENDAR_USE_HSCB) {
        if (control->hscb_group_count != 0) calendar_hscb_clear_paced_waits(image, header);
    }
    if constexpr (CALENDAR_STRICT_HSCB) {
        if (!strict_program_valid(image, header)) return false;
    }
    for (const auto &patch : image.extras) {
        if (patch.graph_body) continue;
        auto extra = image.load<CalendarExecutionExtra>(patch.offset);
        extra.predicate_address = counters[patch.global_task].predicate_address;
        image.store(patch.offset, extra);
    }
    return true;
}

}  // namespace simpler::percounter
