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

#if defined(__CCE_AICORE__)
// PIPE_S commands use the current execution queue's segment and the issuing core's port.
inline __aicore__ void percounter_hscb_command(uint32_t group, uint32_t threshold, bool clear = false) {
    const auto queue = static_cast<uint64_t>(get_acsqid());
    uint64_t payload = ((queue & 0x7f) << 25) | ((77824 + 160 * queue + group) & 0x1ffff);
#if defined(__DAV_VEC__)
    constexpr uint64_t base = 0x21c010000ULL;
#else
    constexpr uint64_t base = 0x21c000000ULL;
#endif
    uint64_t port = base + static_cast<uint64_t>(get_only_coreid()) * 0x20000;
    if (threshold == 0) {
        port += 8;  // Record credits one member.
    } else {
        payload |= (uint64_t{threshold} << 32) | (uint64_t{clear} << 22) | (8ULL << 17);  // SCB0
    }
    __st_hscb(payload, port, 0, static_cast<bisheng::cce::HscbReqType>(true));
}

inline __aicore__ bool percounter_hscb_should_stop(const LaneConfig &cfg) {
    return percounter_gm_read(cfg.control->lane_error) != 0 || percounter_exit_signalled(cfg, cfg.hscb_last_exit_poll);
}

template <bool SharedGm, typename Ready>
inline __aicore__ bool
percounter_hscb_poll(const LaneConfig &cfg, Ready ready, int64_t task, uint64_t detail, uint64_t retry_cycles = 0) {
    constexpr uint32_t poll_check_interval = 64;
    const uint64_t start = get_sys_cnt_aicore();
    uint64_t pending = 0;
    bool satisfied = false;
    for (;; ++pending) {
        if (ready()) {
            satisfied = true;
            break;
        }
        if (SharedGm || pending % poll_check_interval == 0) {
            if (percounter_hscb_should_stop(cfg)) break;
            if (scheduler_watchdog_expired(start, get_sys_cnt_aicore(), cfg.hscb_timeout_cycles)) {
                percounter_fail(cfg, SchedulerGraphResult::TIMEOUT, task, detail);
                break;
            }
        }
        if constexpr (SharedGm) {
            const uint64_t retry_start = get_sys_cnt_aicore();
            while (get_sys_cnt_aicore() - retry_start < retry_cycles)
                SPIN_WAIT_HINT();
        } else {
            SPIN_WAIT_HINT();
        }
    }
    if constexpr (profile_compiled) {
        if (cfg.scalar != nullptr) cfg.scalar->poll_loops += pending + !satisfied;
    }
    return satisfied;
}

inline __aicore__ bool percounter_hscb_ack(const LaneConfig &cfg, int64_t task, uint64_t detail) {
    const bool satisfied = percounter_hscb_poll<false>(
        cfg,
        []() __aicore__ {
            return get_ipc_scb_0() == 1;
        },
        task, detail
    );
    set_ipc_scb_0(0);
    return satisfied;
}
#endif

inline __aicore__ bool percounter_hscb_start(const LaneConfig &cfg, uint32_t worker) {
#if defined(__CCE_AICORE__)
    cfg.hscb_groups = cfg.control->hscb_group_count;
    if (cfg.hscb_groups == 0) return true;
    if (cfg.hscb_groups > CALENDAR_HSCB_GROUP_LIMIT) {
        percounter_fail(cfg, SchedulerGraphResult::INVALID_ARGUMENTS, -1, cfg.hscb_groups);
        return false;
    }
    const uint64_t timeout = cfg.control->scheduler_timeout_cycles;
    cfg.hscb_timeout_cycles = timeout != 0 ? timeout : SCHEDULER_TIMEOUT_CYCLES;
    const uint32_t queue = static_cast<uint32_t>(get_acsqid()) + 1;
    if (percounter_hscb_should_stop(cfg)) return false;
    if (worker == 0) {
        for (uint32_t group = 0; group < cfg.hscb_groups; ++group) {
            // WaitClr(1) and Record clear the group and acknowledge its initialization.
            set_ipc_scb_0(0);
            percounter_hscb_command(group, 1, true);
            percounter_hscb_command(group, 0);
            if (!percounter_hscb_ack(cfg, -1, (uint64_t{group} << 32) | 1)) return false;
        }
        percounter_memory_barrier();
        percounter_gm_store(cfg.control->hscb_groups_ready, queue);
    } else {
        uint32_t owner = 0;
        if (!percounter_hscb_poll<true>(
                cfg,
                [&]() __aicore__ {
                    owner = percounter_gm_read(cfg.control->hscb_groups_ready);
                    return owner != 0;
                },
                -1, queue, 512 + 16 * worker
            ))
            return false;
        if (owner != queue) {
            percounter_fail(cfg, SchedulerGraphResult::INVALID_ARGUMENTS, -1, owner);
            return false;
        }
    }
    cfg.hscb_last_progress = get_sys_cnt_aicore();
    return true;
#else
    (void)worker;
    percounter_fail(cfg, SchedulerGraphResult::INVALID_ARGUMENTS);
    return false;
#endif
}

inline __aicore__ void percounter_hscb_record(const LaneConfig &cfg, uint32_t group) {
#if defined(__CCE_AICORE__)
    percounter_memory_barrier();  // Publish member outputs before the hardware credit.
    percounter_hscb_command(group, 0);
    // The comparison samples the progress clock on the first credit and every 16 thereafter.
    if constexpr (calendar_probe == A6CalendarProbe::SampleProgress) {
        if ((cfg.hscb_records++ & 15U) != 0) return;
    }
    // Supervisor scans do not see hardware-only credits.
    const uint64_t now = get_sys_cnt_aicore();
    if (now - cfg.hscb_last_progress >= cfg.hscb_timeout_cycles / 4) {
        percounter_gm_store(cfg.control->hscb_progress_cycle, now);
        cfg.hscb_last_progress = now;
    }
#else
    (void)cfg;
    (void)group;
#endif
}

inline __aicore__ bool percounter_hscb_wait(
    const LaneConfig &cfg, uint64_t address, uint32_t group, uint32_t threshold, uint64_t entry, bool range_exit
) {
    const int64_t task = entry != 0 ? percounter_order_task_id(entry) : -1;
    const uint64_t detail = (uint64_t{group} << 32) | threshold;
#if defined(__CCE_AICORE__)
    if (group >= cfg.hscb_groups || threshold == 0 || threshold > CALENDAR_COUNT_MASK || address == 0 ||
        address % alignof(CalendarGmCounter) != 0) {
        percounter_fail(cfg, SchedulerGraphResult::INVALID_ARGUMENTS, task, detail);
        return false;
    }
    // Keep initialization and terminal watermark observation interruptible.
    // Business waits use the core-local SCB0. A blocked WaitSpr relies on
    // the device operator timeout, not the Scalar polling watchdog.
    const bool hardware_wait = CALENDAR_USE_WAITSPR && !range_exit;
    if (!hardware_wait && percounter_hscb_should_stop(cfg)) return false;
    set_ipc_scb_0(0);
    // A regular Wait leaves the group count intact for other consumers.
    percounter_hscb_command(group, threshold);
    if (hardware_wait) {
        __wait_ast_scb(0, 1, PIPE_S);
        set_ipc_scb_0(0);
    } else if (!percounter_hscb_ack(cfg, task, detail)) {
        return false;
    }
    percounter_memory_barrier();
    // The range owner publishes a GM watermark only after hardware proved its target.
    if (range_exit) (void)atomicMax(reinterpret_cast<__gm__ uint32_t *>(address), threshold);
    if (entry != 0)
        percounter_record_task_event(
            cfg, PercounterTaskEventKind::HscbWaitSatisfied, entry, percounter_task_event_clock(cfg), detail
        );
    return true;
#else
    (void)address;
    (void)range_exit;
    percounter_fail(cfg, SchedulerGraphResult::INVALID_ARGUMENTS, task, detail);
    return false;
#endif
}
