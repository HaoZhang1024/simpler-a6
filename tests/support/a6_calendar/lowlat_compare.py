# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Offline B/C/D comparison for the A6 single-card Lowlat replay."""

import argparse
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import lowlat
from peer_ipc0 import read_json

# Projected by the 54-cluster static calendar for this frozen schedule (one-based).
UNCOVERED = {1, 2, 21, 40}


def check_routes(name, raw, result):
    events = raw["calendar_task_events"]["records"]
    ends = defaultdict(list)
    waits = defaultdict(list)
    barriers = Counter()
    for event in events:
        if event["kind"] == "kernel_end":
            ends[event["task_id"]].append(event)
        if event["kind"] == "hscb_wait_satisfied":
            waits[event["task_id"]].append(event)
        if event["kind"] == "handoff_wait_barrier":
            barriers[event["worker_id"]] += 1
    expected_barriers = {} if name == "B" else dict.fromkeys(range(108), 39)
    if barriers != expected_barriers:
        raise ValueError(f"{name}: unexpected per-worker barrier counts {dict(barriers)}")
    counts = Counter()
    chain_group = None
    for index, pair in enumerate(result["projection_links"], 1):
        b = pair["consumer"]
        receivers = ends[b]
        hardware = sum(e.get("wait_source") == "hardware_barrier" for e in receivers)
        use_barrier = name != "B" and index not in UNCOVERED
        if len(receivers) != 20 or hardware != (20 if use_barrier else 0):
            raise ValueError(f"{name} pair {index}: unexpected hardware barrier coverage {hardware}/20")
        if use_barrier or name == "C":
            if waits[b]:
                raise ValueError(f"{name} pair {index}: unexpected HSCB wait")
            if not use_barrier and any(
                row.get("wait_source") not in ("direct_cnt_notify", "periodic_counter", "initial_ready")
                for row in receivers
            ):
                raise ValueError(f"{name} pair {index}: missing counter wait")
            route = "HWTS" if use_barrier else "GM"
        else:
            route = "HSCB"
            members = {(r["block_index"], r["worker_id"]) for r in receivers}
            if len(waits[b]) != 20 or {(r["block_index"], r["worker_id"]) for r in waits[b]} != members:
                raise ValueError(f"{name} pair {index}: missing or duplicate HSCB member")
            if chain_group is None:
                chain_group = waits[b][0]["group"]
            target = 32 * (counts[route] + 1)
            if any(r["group"] != chain_group or r["threshold"] != target for r in waits[b]):
                raise ValueError(f"{name} pair {index}: wrong HSCB group or threshold {target}")
        pair["route"] = route
        counts[route] += 1
    gaps = [p["gap_us"] for p in result["projection_links"]]
    if len(gaps) != 43:
        raise ValueError("Expected 43 projection handoffs")
    # A different lane order changes the work interleaved with each handoff.
    order = sorted((r[0], r[3], r[1], r[7]) for r in raw["aicore_tasks"])
    placement = [(w, t, block) for w, _, t, block in order]
    span = max(r[4] for r in raw["aicore_tasks"]) - min(r[3] for r in raw["aicore_tasks"])
    return {
        "counts": [counts[k] for k in ("HWTS", "HSCB", "GM")],
        "group": chain_group,
        "mean_us": statistics.mean(gaps),
        "window_us": span * 1e6 / raw["metadata"]["clock_freq_hz"],
        "placement": hashlib.sha256(json.dumps(placement).encode()).hexdigest(),
    }


def inspect_arm(root, name):
    folder = root / name
    feedback = read_json(folder / "feedback.json")
    _, rounds = lowlat.COMPARISONS[name]
    if not feedback["passed"] or feedback["action"] != name or feedback["pgo"] or len(feedback["checks"]) != rounds:
        raise ValueError(f"Check {name}/feedback.json")
    board = feedback["board"]
    key = (feedback["revision"], board["soc"], board["device"], feedback["package"])
    records = []
    for i in range(rounds):
        directory = folder / "rank0" / f"run{i}"
        (path,) = directory.glob("chip_swimlane_records*.json")
        raw = read_json(path)
        deps = read_json(directory / "deps.json")
        result = lowlat.audit(raw, {(int(e["pred"]), int(e["succ"])) for e in deps["edges"]})
        result.update(check_routes(name, raw, result))
        records.append(result)
    (folder / "handoffs.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    return key, records


def report(root):
    arms = {}
    failures = {}
    identities = set()
    placements = set()
    for name in lowlat.ARMS:
        try:
            key, samples = inspect_arm(root, name)
            identities.add(key)
            placements.update(s["placement"] for s in samples)
            arms[name] = samples
        except (OSError, ValueError, KeyError) as exc:
            failures[name] = str(exc)
    comparable = len(arms) == 3 and len(identities) == 1 and len(placements) == 1
    lines = ["## A6 Lowlat · 三组单卡 L2", ""]
    if len(identities) == 1:
        rev, soc, device, _ = next(iter(identities))
        lines += [f"`{rev[:10]}` · {soc} · device {device} · PGO off · 每组 3 轮，每轮 43 对 · µs", ""]
    lines.extend(["| 指标 | B 独立 HSCB | C 硬件屏障 | D 组合 |", "| --- | ---: | ---: | ---: |"])
    values = {}
    for name, samples in arms.items():
        gaps = [p["gap_us"] for s in samples for p in s["projection_links"]]
        by_pair = list(zip(*(s["projection_links"] for s in samples)))
        means = [statistics.mean(p["gap_us"] for p in group) for group in by_pair]
        common = [v for i, v in enumerate(means, 1) if i not in UNCOVERED]
        other = [v for i, v in enumerate(means, 1) if i in UNCOVERED]
        values[name] = [
            " / ".join(map(str, samples[0]["counts"])),
            " / ".join(f"{s['mean_us']:.3f}" for s in samples),
            f"{statistics.mean(gaps):.3f}",
            f"{statistics.median(gaps):.3f}",
            f"{sorted(gaps)[(len(gaps) * 95 - 1) // 100]:.3f}",
            f"{max(gaps):.3f}",
            f"{statistics.mean(common):.3f}",
            f"{statistics.mean(other):.3f}",
            f"{statistics.mean(s['window_us'] for s in samples):.3f}",
        ]
    labels = (
        "逐轮 HWTS / HSCB / GM 对数",
        "三轮各自均值",
        "投影交接均值",
        "P50",
        "P95",
        "最大值",
        "可用屏障的 39 对均值",
        "第 1、2、21、40 对均值",
        "整图 L2 窗口均值",
    )
    for i, label in enumerate(labels):
        cells = [values[n][i] if n in values else "未通过" for n in lowlat.ARMS]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    if comparable:
        lines += ["", "三组构建产物、设备和逐核执行顺序一致，9 轮均通过数值、依赖和实际通路检查。"]
    else:
        lines += ["", "请核对三组的执行结果、构建产物、设备和逐核顺序。仅比较全部检查通过的数据。"]
        lines += [f"- {n} {msg}" for n, msg in failures.items()]
    text = "\n".join(lines)
    (root / "comparison.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    return comparable


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    raise SystemExit(0 if report(parser.parse_args().root.resolve()) else 1)
