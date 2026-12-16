# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Recheck variability, placements and HSCB wait targets from a completed eight-case sweep."""

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

import mixed_suite as suite
from hscb_suite_report import write_report
from lowlat import _identity_digest as digest
from peer_ipc0 import read_json


def trace_key(raw, row):
    """Keep role and block when removing physical worker IDs from subscriptions."""
    types = raw["metadata"]["core_types"]
    lanes = defaultdict(list)
    workers = []
    for worker, task, _, start, _, _, block, _ in raw["aicore_tasks"]:
        workers.append((task, worker, block))
        lanes[worker].append((start, task, block))
    order = digest((w, [(t, b) for _, t, b in sorted(entries)]) for w, entries in lanes.items())
    targets = [
        (e["task_id"], e["worker_id"], e["block_index"], e["group"], e["threshold"])
        for e in raw["calendar_task_events"]["records"]
        if e["kind"] == "hscb_wait_satisfied"
    ]
    if digest(workers) != row["placement"] or digest(targets) != row["targets"]:
        raise ValueError("L2 evidence does not match the saved sweep")
    role_targets = digest((t, types[w], b, g, threshold) for t, w, b, g, threshold in targets)
    return row["placement"], order, row["targets"], role_targets


def matched_windows(arms):
    """Weight common strata by the smaller sample count. Do not pair unrelated round numbers."""
    c, w = arms["C"], arms["W"]
    weights = {key: min(len(c[key]), len(w[key])) for key in c.keys() & w.keys()}
    count = sum(weights.values())
    if not count:
        return 0, None
    return count, sum(n * (mean(w[k]) - mean(c[k])) for k, n in weights.items()) / count


def check_plan(case, jobs, results):
    variants = {}
    targets = {arm: set() for arm in "CW"}
    windows = {}
    for arm in suite.MODES:
        native, info = jobs[arm, "l2"]
        rows = results[arm]["l2"]["rows"]
        if len(rows) != info["rounds"]:
            raise ValueError(f"Incomplete {case}/{arm} L2")
        variants[arm] = set()
        windows[arm] = defaultdict(list)
        for i, row in enumerate(rows, info["warmup"]):
            path = suite.limits._round_trace(native / "rank0", i)
            if path != native / row["path"]:
                raise ValueError(f"Unexpected trace path for {case}/{arm}")
            key = trace_key(read_json(path), row)
            variants[arm].add(key[0])
            if arm != "N":
                targets[arm].add(key[3])
                if row["waits"]:
                    windows[arm][key[:3]].append(row["window"])
    count, delta = matched_windows(windows)
    placements = " / ".join(str(len(variants[a])) for a in "NCW")
    overlap = len(variants["C"] & variants["W"])
    c, w = targets["C"], targets["W"]
    combinations = f"{len(c)} / {len(w)} / {len(c & w)}"
    return f"| {case} | {placements} | {overlap} | {combinations} | {count}/{len(rows)} | {suite.fmt(delta)} |"


def projection_times(native, result):
    rounds = read_json(native / "handoffs.json")
    if len(rounds) != 3:
        raise ValueError("Expected three Lowlat rounds")
    samples = defaultdict(list)
    means = []
    for i, row in enumerate(rounds):
        for key in ("placement", "targets"):
            if row[key] != result[key][i]:
                raise ValueError("Lowlat handoffs and saved results disagree")
        links = row["projection_links"]
        selected = {(e["producer"], e["consumer"]): e["gap_us"] for e in links}
        if len(selected) != 43 or len(links) != 43 or (samples and selected.keys() != samples.keys()):
            raise ValueError("Expected the same 43 distinct Lowlat links")
        for edge, value in selected.items():
            samples[edge].append(value)
        means.append(mean(selected.values()))
    if abs(mean(means) - result["projection_first_start_mean_us"]) > 1e-6:
        raise ValueError("Lowlat gaps do not reproduce the original mean")
    return {k: mean(v) for k, v in samples.items()}, " / ".join(map(suite.fmt, means))


def compare_links(jobs, results):
    c, c_mean = projection_times(jobs["C", "l2"][0], results["C"]["l2"])
    w, w_mean = projection_times(jobs["W", "l2"][0], results["W"]["l2"])
    if c.keys() != w.keys():
        raise ValueError("Lowlat projection endpoints changed")
    diffs = [w[k] - c[k] for k in c]
    return [
        f"- 逐轮均值 C 为 {c_mean}，W 为 {w_mean}。",
        f"- 按相同投影对比较三轮均值。W 更短 {sum(d < 0 for d in diffs)}/43 对，"
        f"W−C 中位数 {median(diffs):+.3f}，最大差值 {max(diffs):+.3f}。",
    ]


def l0_values(case, arm, job, original):
    native, info = job
    samples = (
        info["samples"]
        if case == suite.LOW
        else suite.limits.l0_samples(native / "rank0", info["warmup"], info["rounds"])
    )
    values = [s["aicore_us"] for s in samples]
    if len(values) != info["rounds"] or abs(mean(values) - original["aicore_us"]) > 1e-6:
        raise ValueError(f"{case}/{arm}: L0 data do not reproduce the original sweep")
    return values


def report(root):
    data = read_json(root / "details.json")
    if data["missing"]:
        raise ValueError("Expected a complete mixed-suite report")
    matrix = suite.verify(root)
    cohort = data["cohort"]
    device = cohort["board"]["device"]
    plans, timings = [], []
    for case in suite.CASES:
        results = data["results"][case]
        jobs = {}
        for arm in suite.MODES:
            for level in ("l2", "l0"):
                job = suite.saved(root, case, arm, level, device, cohort)
                if not job:
                    raise ValueError(f"Missing {case}/{arm}/{level}")
                jobs[arm, level] = job
        if case == suite.LOW:
            links = compare_links(jobs, results)
        elif case not in suite.waitspr.CASES:
            plans.append(check_plan(case, jobs, results))
        c, w = [l0_values(case, arm, jobs[arm, "l0"], results[arm]["l0"]) for arm in "CW"]

        def spread(values):
            return " / ".join(map(suite.fmt, [min(values), median(values), max(values)]))

        timings.append(f"| {case} | {spread(c)} | {spread(w)} | {median(w) - median(c):+.3f} |")
    lines = [
        f"# A6 通用 WaitSpr 离线复核 · {matrix['revision'][:10]} · device {device} · µs",
        "",
        "## Lowlat",
        "",
        *links,
        "",
        "## 五个业务图 L2",
        "",
        "| 用例 | N/C/W 各自落核种数 | C/W 共有落核种数 | 等待组合 C/W/共有 | 可比轮次 | 匹配后 W−C 核窗口 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        *plans,
        "",
        "等待组合去核号后保留任务、核类型、块、组和阈值。可比轮次要求落核、核内顺序、物理等待记录一致。"
        "按每种组合两边较少的轮数加权，缺少匹配时显示 —。",
        "",
        "## AICore L0 · 每组 10 轮，按原执行顺序 W 后 C",
        "",
        "| 用例 | C 最小 / 中位 / 最大 | W 最小 / 中位 / 最大 | W−C 中位数之差 |",
        "| --- | ---: | ---: | ---: |",
        *timings,
    ]
    text = "\n".join(lines) + "\n"
    write_report(root / "audit.md", text)
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    report(parser.parse_args().root.resolve(strict=True))
