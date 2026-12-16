# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Read completed WaitSpr traces, timing endpoints and CANN log evidence without launching a device."""

import argparse
import gzip
from pathlib import Path
from statistics import mean

import device_wall
import exit_poll as poll
import grid_bounds as grid
import hscb_limits as limits
import waitspr
from hscb_suite_report import save_json, write_report
from peer_ipc0 import read_json


def count_info(native):
    """Return None when no exported CANN log is available, not a false zero."""
    files = entries = 0
    for p in (native / "rank0/ascend").rglob("*"):
        if not p.is_file() or ".log" not in p.name:
            continue
        try:
            stream = gzip.open if p.suffix == ".gz" else open
            with stream(p, "rb") as log:
                entries += sum(b"aicpu_execute: Starting AICPU kernel execution" in line for line in log)
        except (OSError, EOFError):
            return None
        files += 1
    return entries if files else None


def endpoints(native, info):
    try:
        pairs = device_wall.endpoint_pairs(sorted((native / "rank0/host").glob("host.*.log")), info["board"]["device"])
    except (ValueError, KeyError, OSError):
        return None
    if len(pairs) != info["warmup"] + info["rounds"] or any(set(p) != {"dev", "aicore"} for p in pairs.values()):
        return None
    return max(abs(actual - logged) for p in pairs.values() for actual, logged in p.values())


def inspect_case(root, case, arm, build, cohort):
    runs = {}
    errors = []
    lines = []
    models = []
    for segment, (name, _, _) in poll.PASSES.items():
        folder = root / "runs" / case / arm / segment
        done = poll.saved(folder, segment, build, cohort["board"]["device"], cohort)
        if not done:
            raise ValueError(f"Missing completed {case}/{arm}/{segment}")
        native, info = done
        runs[segment] = device_wall.samples(native, info, limits.LEVELS[name])
        if name == "l0":
            errors.append(endpoints(native, info))
            lines.append(count_info(native))
        else:
            for row in runs[segment]:
                raw = limits._round_trace(native / "rank0", row["run"])
                models.append(grid.analyze_round(raw, build["case"], 1))
    formal = runs["first"] + runs["second"]
    profiled = runs["trace"]

    def phase(key):
        return mean(r[key] for r in profiled) if all(key in r for r in profiled) else None

    def model(name, key):
        ticks = [m[name].get(key) for m in models]
        return None if None in ticks else mean(ticks) * grid.QUANTUM_NS / 1000

    return dict(
        core=mean(r["aicore_us"] for r in formal),
        device=mean(r["device_us"] for r in formal),
        outside=mean(r["outside_us"] for r in formal),
        outside_forward=mean(r["outside_us"] for r in runs["first"]),
        outside_reverse=mean(r["outside_us"] for r in runs["second"]),
        head=phase("before_start_us"),
        central=phase("start_to_sinks_us"),
        tail=phase("after_sinks_us"),
        zero=model("zero_gap", "lower_ticks"),
        fixed=model("fixed_worker_1us", "ticks"),
        info=sum(lines) if None not in lines else None,
        endpoint_error_ns=max(errors) if None not in errors else None,
    )


def fmt(x):
    return "—" if x is None else str(x) if isinstance(x, int) else f"{x:.3f}"


def settings(cohort):
    env = cohort["log_environment"]
    return " / ".join(
        str(env.get(key) or "未设")
        for key in ("ASCEND_GLOBAL_LOG_LEVEL", "ASCEND_MODULE_LOG_LEVEL", "ASCEND_SLOG_PRINT_TO_STDOUT")
    )


def report(root, previous):
    arms = waitspr.verify(root)
    cohort = read_json(root / "details.json")["cohort"]
    label = cohort["board"]["device"]
    lines = [
        f"# A6 WaitSpr 离线复核 · 设备 {label}",
        "",
        "日志变量依次为全局等级 / 模块配置 / 标准输出。",
        f"- 本批 {settings(cohort)}",
    ]
    stats = {}
    for case in poll.CASES:
        for arm in waitspr.MODES:
            stats[case, arm] = inspect_case(root, case, arm, arms[arm][case], cohort)
    if previous:
        try:
            prior = read_json(previous / "details.json")["cohort"]
            if (prior["host"], prior["board"]) != (cohort["host"], cohort["board"]):
                raise ValueError("主机或设备不一致")
            old = {}
            for case in poll.CASES:
                build = arms["C"][case].copy()
                del build["comparison"]
                old[case, "上轮 C"] = inspect_case(previous, case, "C", build, prior)
            stats.update(old)
            lines.append(f"- 上轮 C {settings(prior)}，主机、设备、runner 和运行库记录匹配")
        except (ValueError, OSError, KeyError):
            lines.append("- 上轮 C 的原始目录缺失或核验未通过，仅列本批")
    else:
        lines.append("- 未指定上轮 EXIT 目录，仅列本批")
    lines += [
        "",
        "| 用例 | 组 | AICore L0 | 零间隙下界 | 1 µs 模型 | L0 相对模型 |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for (case, arm), r in stats.items():
        fixed = r["fixed"]
        ratio = f"{100 * (r['core'] / fixed - 1):+.2f}%" if fixed else "—"
        lines.append(f"| {case} | {arm} | {fmt(r['core'])} | {fmt(r['zero'])} | {fmt(fixed)} | {ratio} |")
    lines += [
        "",
        "| 用例 | 组 | Device L0 | 窗口外正序 / 逆序 | 端点误差 ns | 入口日志行 | L2 启动前 / 执行至终点 / 终点后 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for (case, arm), r in stats.items():
        phases = " / ".join(fmt(r[k]) for k in ("head", "central", "tail"))
        lines.append(
            f"| {case} | {arm} | {fmt(r['device'])} | {fmt(r['outside_forward'])} / "
            f"{fmt(r['outside_reverse'])} | {fmt(r['endpoint_error_ns'])} | {fmt(r['info'])} | {phases} |"
        )
    lines += [
        "",
        "时间单位 µs，端点误差取两段 L0 的最大绝对误差（含预热）。入口日志行含预热。"
        "缺项用 — 表示，未找到日志时无法判定实际等级。",
    ]
    text = "\n".join(lines) + "\n"
    save_json(root / "audit.json", {f"{c}/{a}": r for (c, a), r in stats.items()})
    write_report(root / "audit.md", text)
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    report(args.root.resolve(strict=True), args.previous)
