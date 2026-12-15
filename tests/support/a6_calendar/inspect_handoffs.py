# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Split short-graph handoffs in a completed A6 batch. CPU only."""

import argparse
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

import hscb_limits as limits
from hscb_pair import l0_samples
from hscb_suite_report import write_report
from peer_ipc0 import read_json


def crossing(left, right, notifications, us):
    """Intersect the first receiver's wait with [last producer return, first consumer start]."""
    start = max(e["cycles"] for e in left)
    first = min(right, key=lambda e: (e["kernel_start_cycles"], e["worker_id"], e["block_index"]))
    stop = first["kernel_start_cycles"]
    if stop < start:
        raise ValueError("Dependent stages overlap")
    span = stop - start
    out = dict(
        gap=span * us,
        before=0.0,
        wait=0.0,
        after=0.0,
        unknown=span * us,
        hscb=(first["task_id"], first["worker_id"], first["block_index"]) in notifications,
    )
    # The timestamp after posting can overlap the receiver's wait.
    if all("kernel_completion_cycles" in e for e in left):
        if any(e["kernel_completion_cycles"] < e["cycles"] for e in left):
            raise ValueError("Completion precedes kernel return")
        out["publish"] = (max(e["kernel_completion_cycles"] for e in left) - start) * us
    if "wait_start_cycles" in first and "inputs_ready_cycles" in first:
        begin, ready = first["wait_start_cycles"], first["inputs_ready_cycles"]
        if not 0 < begin <= ready <= stop:
            raise ValueError("Invalid receiver wait interval")
        begin, ready = max(start, begin), max(start, ready)
        out.update(before=(begin - start) * us, wait=(ready - begin) * us, after=(stop - ready) * us, unknown=0.0)
    return out


def split_trace(path, case, expected_cycles):
    raw = read_json(path)
    us = 1_000_000 / limits._clock(raw)
    events = raw["calendar_task_events"]
    if events["dropped"] or events["unmatched_deferred_updates"]:
        raise ValueError("Incomplete events")
    limits._member_timings(raw)
    rows = defaultdict(list)
    notifications = set()
    for e in events["records"]:
        if e["kind"] == "kernel_end":
            rows[e["task_id"]].append(e)
        elif e["kind"] == "hscb_wait_satisfied":
            notifications.add((e["task_id"], e["worker_id"], e["block_index"]))
    if case["case"] == limits.FULL_WAVE:
        groups = [rows[i] for i in range(6)]
        counts = limits.MEMBERS
    else:
        ids = limits.read_replay_task_map(path, case["source"])
        groups = [rows[ids[0]], rows[ids[1]] + rows[ids[2]], rows[ids[3]]]
        counts = (1, 2, 1)
    if tuple(map(len, groups)) != counts or sum(map(len, rows.values())) != sum(counts):
        raise ValueError("Unexpected member set")
    stages, total = [], 0
    for group in groups:
        starts = [e["kernel_start_cycles"] for e in group]
        span = max(e["cycles"] for e in group) - min(starts)
        longest = max(e["cycles"] - e["kernel_start_cycles"] for e in group)
        stages.append(
            dict(
                span=span * us,
                longest=longest * us,
                skew=(span - longest) * us,
                spread=(max(starts) - min(starts)) * us,
            )
        )
        total += span
    gaps = [crossing(a, b, notifications, us) for a, b in zip(groups, groups[1:])]
    if not math.isclose(total * us + sum(g["gap"] for g in gaps), expected_cycles * us, abs_tol=1e-8):
        raise ValueError("Stage spans and gaps disagree with the verified L2 window")
    return stages, gaps


def avg(rows, key):
    if any(key not in r for r in rows):
        return "—"
    return f"{mean(r[key] for r in rows):.3f}"


def report_case(folder, result):
    name = result["case"]["case"]
    chain = name == limits.FULL_WAVE
    stages = [f"t{i}" for i in range(6)] if chain else ["t0", "t1∥t2", "t3"]
    samples = result["L2_profiled"]["samples"]
    window = mean(s["timing_us"]["kernel_window"] for s in samples)
    captures = [split_trace(folder / s["trace"], result["case"], s["kernel_window_cycles"]) for s in samples]
    times = [s["aicore_us"] for s in result["L0_actual"]["samples"]]
    lines = [
        "",
        f"## {name}",
        "",
        f"L0 正式 {len(times)} 轮，均值 / P50 / 最小 / 最大 "
        f"{mean(times):.3f} / {median(times):.3f} / {min(times):.3f} / {max(times):.3f} µs。"
        f"L2 正式 {len(samples)} 轮，窗口均值 {window:.3f} µs。",
    ]
    regular = folder / result["passes"]["l0"] / "native/rank0"
    warmup = result["L0_actual"]["native_result"]["warmup"]
    launches = l0_samples(regular, warmup=0, rounds=warmup + len(times))
    first_two = " / ".join(f"{row['aicore_us']:.3f}" for row in launches[:2])
    lines.append(f"正式进程前两次实际核窗口 {first_two} µs，前 {warmup} 次为预热。")
    if "ideal" in result["passes"]:
        try:
            rank = folder / result["passes"]["ideal"] / "native/rank0"
            cold = l0_samples(rank, warmup=0, rounds=2)
            lines.append(
                f"诊断进程 AICore 实测第 1 / 2 轮 {cold[0]['aicore_us']:.3f} / "
                f"{cold[1]['aicore_us']:.3f} µs。Host 零间隙 / 1 µs 估值 "
                f"{result['host_ideal']['zero_us']:.3f} / {result['host_ideal']['one_us']:.3f} µs。"
            )
        except (KeyError, ValueError, OSError):
            lines.append("诊断进程计时或单图估值缺失。")
    lines += ["", "| 阶段 | 跨度 | 最慢成员 | 跨度减最慢成员 | 首末启动差 |", "| --- | ---: | ---: | ---: | ---: |"]
    for i, label in enumerate(stages):
        rows = [s[i] for s, _ in captures]
        lines.append(
            f"| {label} | {avg(rows, 'span')} | {avg(rows, 'longest')} | {avg(rows, 'skew')} | {avg(rows, 'spread')} |"
        )
    lines += [
        "",
        "| 交接 | 间隔 | 等待前 | 等输入 | 就绪后 | 未归属 | 发布滞后 | 首核有 HSCB 事件 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for i, (left, right) in enumerate(zip(stages, stages[1:])):
        rows = [g[i] for _, g in captures]
        cells = " | ".join(avg(rows, k) for k in ("gap", "before", "wait", "after", "unknown", "publish"))
        lines.append(f"| {left} → {right} | {cells} | {sum(r['hscb'] for r in rows)}/{len(rows)} |")
    return lines


def report(batch):
    outputs = [batch / "results" / case for case in (limits.FULL_WAVE, "mpmd_diamond")]
    results = [limits.analyze(folder) for folder in outputs]
    if any(data["case"]["case"] != folder.name for folder, data in zip(outputs, results)):
        raise ValueError("Wrong benchmark case")

    def identity(data):
        return (
            data["build"]["checkout_revision"],
            data["build"]["runtime_receipt"]["runtime_sha256"],
            data["board"],
            data["host"],
        )

    if identity(results[0]) != identity(results[1]):
        raise ValueError("Different builds, hosts or devices")
    lines = [
        f"# A6 小图交接 · {results[0]['build']['checkout_revision'][:10]} · 设备 {results[0]['board']['device']}",
        "",
        "单位 µs。L2 每轮按后继首个启动成员拆分段间空白，再取均值。并行分支取联合跨度。",
        "等待前、等输入、就绪后和未归属合计为间隔。发布滞后单列，可能与接收侧重叠。",
    ]
    for folder, result in zip(outputs, results):
        lines.extend(report_case(folder, result))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    root = parser.parse_args().batch.resolve(strict=True)
    text = report(root)
    write_report(root / "handoff-feedback.md", text)
    print(text)
