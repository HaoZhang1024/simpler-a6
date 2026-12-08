#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Summarize the seven A6 HSCB cases from saved captures without opening a device."""

import argparse
import json
import math
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import hscb_limits as limits

CASES = ("swa", "c2a_full", "c1a_reindex", "c1a_reuse", "engram", limits.FULL_WAVE, "mpmd_diamond")
REPORT_ERRORS = (OSError, ValueError, RuntimeError, KeyError, TypeError, ImportError, subprocess.SubprocessError)
MISSING = "—"


def write_report(path, text):
    stream = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix=f".{path.name}.", dir=path.parent, delete=False
    )
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def save_json(path, data):
    write_report(path, json.dumps(data, indent=2) + "\n")


def display_error(error, root):
    message = " ".join(str(error).split()).replace(str(root), ".").replace(str(Path.home()), "~")
    return message[:240] or type(error).__name__


def read_passes(root, case):
    passes, completed = {}, {}
    for name in limits.PASSES:
        attempts = []
        for folder in sorted((root / case / name).glob("attempt-*")):
            path = folder / "feedback.json"
            note = {"feedback": path.relative_to(root).as_posix()}
            try:
                info = limits.read_json(path)
                if not isinstance(info, dict) or info.get("pass") != name:
                    raise ValueError("Feedback has an unexpected pass identifier")
                status = info["status"]
                if status not in ("checking", "running", "completed", "failed", "interrupted"):
                    raise ValueError("Feedback has an unknown status")
                if status == "completed":
                    if info["build"]["case"]["case"] != case:
                        raise ValueError("Feedback belongs to a different case")
                    limits._check_board(info["board"])
                    completed[name] = (folder / "native", info, note["feedback"])
                    continue
                note["status"] = status
                if info.get("error"):
                    note["error"] = display_error(info["error"], root)
            except REPORT_ERRORS as exc:
                note.update(status="invalid", error=display_error(exc, root))
            attempts.append(note)
        selected = completed.get(name)
        entry = {"status": "completed" if selected else attempts[-1]["status"] if attempts else "missing"}
        if selected:
            entry["selected_feedback"] = selected[2]
        if attempts:
            entry["other_attempts"] = attempts
        passes[name] = entry
    return passes, completed


def timing_summary(samples, fields):
    return {name: limits._stats(row[name] for row in samples) for name in fields}


def partial_analysis(folder, selected, root):
    report = {"status": "partial", "errors": {}, "host_ideal": {"status": "missing"}}
    for name, label in (("l0", "L0_actual"), ("l2", "L2_profiled")):
        if name not in selected:
            continue
        native, info, _ = selected[name]
        try:
            batch = limits._level_samples(native, folder, name, info)
            samples = batch["samples"]
            batch["host_timing_us"] = timing_summary(samples, ("aicore_us", "device_us"))
            if name == "l2":
                clocks = {sample["clock_freq_hz"] for sample in samples}
                if len(clocks) != 1:
                    raise ValueError("Formal L2 traces disagree on their clock")
                batch["clock_freq_hz"] = clocks.pop()
                timings = [row["timing_us"] for row in samples]
                batch["kernel_timing_us"] = timing_summary(timings, timings[0])
                if folder.name == limits.FULL_WAVE:
                    batch["handoff_timing_us"] = {
                        edge: timing_summary(
                            [sample["handoffs"][edge] for sample in samples],
                            [key for key in values if key.endswith("_us")],
                        )
                        for edge, values in samples[0]["handoffs"].items()
                    }
            report[label] = batch
        except REPORT_ERRORS as exc:
            report["errors"][name] = display_error(exc, root)
    if "ideal" in selected and "L2_profiled" in report:
        from host_ideal import analyze_host_model  # noqa: PLC0415

        native, info, _ = selected["ideal"]
        clock = report["L2_profiled"]["clock_freq_hz"]
        try:
            limits._check_cohort((selected["l2"][1], info))
            if info["clock_freq_hz"] != clock:
                raise ValueError("Cold Host model and formal L2 clocks differ")
            report["host_ideal"] = analyze_host_model(native, clock_hz=clock)
        except REPORT_ERRORS as exc:
            report["errors"]["ideal"] = display_error(exc, root)
    return report


def route_summary(samples, is_chain):
    if not samples:
        return {}
    proofs = [sample["proof"] for sample in samples]
    waits_key, terminal_key = ("waits", "terminal") if is_chain else ("hscb_waits", "hscb_terminal")
    routes = {
        "rounds": len(proofs),
        "group_counts": sorted({proof.get("hscb_group_count", 1) for proof in proofs}),
        "wait_targets_per_round": sorted({len(proof[waits_key]) for proof in proofs}),
        "rounds_with_terminal": sum(bool(proof[terminal_key]) for proof in proofs),
        "terminal_watermarks": sorted(
            {
                tuple(row[key] for key in ("task_id", "group", "target", "observed"))
                for proof in proofs
                for row in proof[terminal_key]
            }
        ),
        "aicpu_sink_rounds": sum(bool(proof.get("aicpu_observed_sink")) for proof in proofs),
        "route_scope": "verified_chain" if is_chain else "verified_hscb_waits_may_include_gm",
    }
    if is_chain:
        routes["wait_targets"] = proofs[0][waits_key]
    return routes


def summarize_grid(detail):
    rounds = detail["samples"]
    zero = [row["zero_gap"] for row in rounds]
    fixed = [row["fixed_worker_1us"] for row in rounds]
    optimal = sum(bool(row.get("optimal")) for row in zero)
    bounded = sum(row.get("lower_ticks") is not None and row.get("feasible_ticks") is not None for row in zero)
    fixed_time = detail.get("fixed_worker_1us_ticks_time_us")
    lower = detail.get("zero_gap_lower_ticks_time_us")
    upper = detail.get("zero_gap_feasible_ticks_time_us")
    status = "incomplete"
    if rounds and fixed_time is not None and lower is not None and upper is not None:
        status = "optimal" if optimal == len(rounds) else "bounded"
    return {
        "status": status,
        "quantum_ns": detail["quantum_ns"],
        "rounds": len(rounds),
        "fixed_1us": fixed_time,
        "fixed_rounds": sum(row.get("ticks") is not None for row in fixed),
        "fixed_statuses": dict(Counter(row["status"] for row in fixed)),
        "zero_lower": lower,
        "zero_feasible": upper,
        "zero_optimal_rounds": optimal,
        "zero_bounded_rounds": bounded,
        "zero_statuses": dict(Counter(row["status"] for row in zero)),
        "l0_mean_vs_fixed_1us_percent": detail.get("L0_signed_percent_of_mean_fixed_worker_1us"),
        "unattributed_example": next(
            (
                {"run": row["run"], **row["unattributed_dependencies"]}
                for row in rounds
                if "unattributed_dependencies" in row
            ),
            None,
        ),
    }


def summarize_case(root, name, seconds):
    folder = root / name
    passes, selected = read_passes(root, name)
    case = {"case": name, "status": "incomplete", "passes": passes, "hscb_proof_status": "pending"}
    if not folder.is_dir():
        return case
    try:
        analysis = limits.analyze(folder)
        if analysis["case"]["case"] != name:
            raise ValueError("Analysis belongs to a different case")
        analysis_state = {"status": "verified"}
    except REPORT_ERRORS as exc:
        analysis = partial_analysis(folder, selected, root)
        analysis_state = {"status": "partial", "error": display_error(exc, root), "pass_errors": analysis["errors"]}
        analysis.update(case={"case": name}, error=analysis_state["error"])
    save_json(folder / "analysis.json", analysis)
    case["analysis"] = {**analysis_state, "details": f"{name}/analysis.json"}
    l2 = analysis.get("L2_profiled", {})
    case["l0_us"] = analysis.get("L0_actual", {}).get("host_timing_us", {})
    case["l2_kernel_window_us"] = l2.get("kernel_timing_us", {}).get("kernel_window")
    case["l2_device_us"] = l2.get("host_timing_us", {}).get("device_us")
    case["sample_counts"] = {
        "l0": len(analysis.get("L0_actual", {}).get("samples", [])),
        "l2": len(l2.get("samples", [])),
    }
    host = analysis["host_ideal"]
    case["host"] = {
        "status": host["status"],
        "keys": host.get("by_key", {}),
        "l0_mean_comparison": analysis.get("L0_mean_actual_vs_host_ideal"),
    }
    case["hscb"] = route_summary(l2.get("samples", []), name == limits.FULL_WAVE)
    if case["hscb"]:
        case["hscb_proof_status"] = "verified_chain" if name == limits.FULL_WAVE else "waits_observed"
    elif passes["l2"]["status"] in ("completed", "failed", "invalid", "interrupted"):
        case["hscb_proof_status"] = "failed"
    if name == limits.FULL_WAVE and l2:
        case["011"] = {
            "decomposition_us": l2["kernel_timing_us"],
            "handoffs_us": l2["handoff_timing_us"],
            "l0_vs_model": analysis.get("L0_actual_vs_011_L2_models"),
            "l2_vs_model": analysis.get("L2_profiled_vs_011_L2_models"),
        }
    try:
        grid = limits.grid(folder, seconds)
        if grid["case"] != name:
            raise ValueError("Grid analysis belongs to a different case")
        grid_summary = summarize_grid(grid)
    except REPORT_ERRORS as exc:
        grid = {"case": name, "status": "unavailable", "error": display_error(exc, root)}
        grid_summary = grid
    save_json(folder / "grid.json", grid)
    case["grid"] = {**grid_summary, "details": f"{name}/grid.json"}
    if (
        analysis_state["status"] == "verified"
        and len(selected) == len(limits.PASSES)
        and host["status"] == "verified"
        and grid_summary["status"] in ("bounded", "optimal")
    ):
        case["status"] = "complete"
    return case


def stat_pair(values):
    return f"{values['mean']:.3f} / {values['median']:.3f}" if values else MISSING


def percent(value):
    return f"{value:+.2f}%" if value is not None else MISSING


def lines_for_attempts(case):
    for name, entry in case["passes"].items():
        for row in entry.get("other_attempts", []):
            message = f" ({row['error']})" if row.get("error") else ""
            yield f"- {case['case']} / {name} {row['status']}{message} · `{row['feedback']}`"
    for name, error in case.get("analysis", {}).get("pass_errors", {}).items():
        yield f"- {case['case']} / {name} recheck failed ({error})"


def markdown(summary):
    cases = summary["cases"]
    missing = sum(case["status"] != "complete" for case in cases)
    lines = [
        "# A6 HSCB suite",
        "",
        f"{len(CASES) - missing}/{len(CASES)} cases complete. Timing columns show mean / P50 in µs.",
        "Completed cases require verified HSCB L2 evidence.",
        "",
        "| Case | Status | L0 / L2 / cold Host | L0 AICore | L0 Device | L2 kernel window | HSCB proof |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for case in cases:
        passes = " / ".join(case["passes"][name]["status"] for name in limits.PASSES)
        l0 = case.get("l0_us", {})
        proof = case["hscb_proof_status"].replace("_", " ")
        if l0 and proof in ("failed", "pending"):
            proof += " · L0 numeric and timing only"
        lines.append(
            f"| {case['case']} | {case['status']} | {passes} | {stat_pair(l0.get('aicore_us'))} | "
            f"{stat_pair(l0.get('device_us'))} | {stat_pair(case.get('l2_kernel_window_us'))} | {proof} |"
        )
    lines.extend(["", "## Feedback and rechecks", ""])
    notes = [line for case in cases for line in lines_for_attempts(case)]
    for case in cases:
        for name in ("analysis", "grid"):
            issue = case.get(name, {})
            if "error" in issue and (
                name == "analysis"
                and any(row["status"] == "completed" for row in case["passes"].values())
                or name == "grid"
                and case["passes"]["l2"]["status"] == "completed"
            ):
                notes.append(f"- {case['case']} / {name} {issue['status']} ({issue['error']})")
    lines.extend(notes or ["No unsuccessful attempts or recheck failures recorded."])
    lines.extend(
        [
            "",
            "## Cold Host calendar candidates",
            "",
            "A signed percentage compares L0 mean with a single outer calendar. Multi-key rows are per calendar.",
            "",
            "| Case / calendar key | Kind | Zero-gap winner (µs, variant, iteration, plan) "
            "| 1 µs winner (µs, variant, iteration, plan) | L0 gap vs models |",
            "| --- | --- | --- | --- | ---: |",
        ]
    )
    for case in cases:
        host = case.get("host", {})
        comparison = host.get("l0_mean_comparison") or {}
        gaps = " / ".join(
            percent(comparison.get(key, {}).get("signed_percent_of_model")) for key in ("zero_gap", "one_us_gap")
        )
        for key, model in host.get("keys", {}).items():
            winners = []
            for label in ("zero_gap", "one_us_gap"):
                winner = model[label]
                winners.append(f"{winner['us']:.3f}, {winner['variant']}, {winner['iteration']}, {winner['plan']}")
            lines.append(f"| {case['case']} / {key} | {model['kind']} | {' | '.join(winners)} | {gaps} |")
    lines.extend(
        [
            "",
            "## HSCB evidence from formal L2",
            "",
            "| Case | Groups observed | Wait targets per round | Terminal rows (task, group, target→observed) |"
            " Rounds with terminal / AICPU sink / total |",
            "| --- | --- | --- | --- | ---: |",
        ]
    )
    for case in cases:
        route = case.get("hscb", {})
        if route:
            groups = ", ".join(map(str, route["group_counts"]))
            waits = ", ".join(map(str, route["wait_targets_per_round"]))
            terminal = ", ".join(f"{t}, {g}, {want}→{got}" for t, g, want, got in route["terminal_watermarks"])
            lines.append(
                f"| {case['case']} | {groups} | {waits} | "
                f"{terminal or MISSING} | "
                f"{route['rounds_with_terminal']} / {route['aicpu_sink_rounds']} / {route['rounds']} |"
            )
    lines.extend(["", "Model-case HSCB wait evidence allows GM fallback on other paths.", ""])
    chain = next(case for case in cases if case["case"] == limits.FULL_WAVE)
    lines.extend(chain_lines(chain))
    lines.extend(grid_lines(cases))
    return "\n".join(lines) + "\n"


def chain_lines(chain):
    lines = ["## 011 six-stage decomposition", ""]
    if "011" not in chain:
        return [*lines, "No validated six-stage L2 capture."]
    model = chain["011"]
    targets = ", ".join(f"t{task}/g{group}={target}" for task, group, target in chain["hscb"]["wait_targets"])
    lines.extend([f"HSCB wait thresholds {targets}.", "", "| Component (µs) | Mean / P50 |", "| --- | ---: |"])
    for key, label in (
        ("kernel_window", "L2 kernel window"),
        ("model_0us", "Zero-gap model"),
        ("model_1us", "Model with five 1 µs handoffs"),
        ("quantization_remainder", "Quantization remainder"),
        ("within_stage_skew", "Within-stage skew"),
        ("sum_stage_spans", "Sum of stage spans"),
        ("sum_gaps", "Sum of stage gaps"),
    ):
        lines.append(f"| {label} | {stat_pair(model['decomposition_us'][key])} |")
    lines.extend(
        [
            "",
            "| Handoff | Business-kernel gap mean / P50 | Last finish to successor start, first / P50 / P95 |",
            "| --- | ---: | ---: |",
        ]
    )
    for edge, timing in model["handoffs_us"].items():
        delays = " / ".join(f"{timing[f'finish_to_start_{q}_us']['median']:.3f}" for q in ("first", "p50", "p95"))
        lines.append(f"| {edge} | {stat_pair(timing['gap_us'])} | {delays} |")
    return lines


def grid_lines(cases):
    lines = [
        "",
        "## #3410 grid models",
        "",
        "A bounded row reports the certified lower and feasible upper times. Optimal counts apply only to rounds "
        "with matching bounds.",
        "",
        "| Case | Fixed-worker 1 µs | L0 gap vs fixed | Zero-gap lower / feasible upper (mean; P50) | "
        "Proven optimal / with bounds / total | Status |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for case in cases:
        grid = case.get("grid", {})
        if "rounds" in grid:
            lo, hi = grid.get("zero_lower"), grid.get("zero_feasible")
            interval = (
                f"{lo['mean']:.3f}–{hi['mean']:.3f}; {lo['median']:.3f}–{hi['median']:.3f}" if lo and hi else MISSING
            )
            model_status = grid["status"]
            if model_status == "incomplete":
                counts = ", ".join(f"{key} {count}" for key, count in grid["zero_statuses"].items())
                model_status += f" (fixed {grid['fixed_rounds']}/{grid['rounds']}; zero {counts})"
            lines.append(
                f"| {case['case']} | {stat_pair(grid['fixed_1us'])} | "
                f"{percent(grid.get('l0_mean_vs_fixed_1us_percent'))} | {interval} | "
                f"{grid['zero_optimal_rounds']} / {grid['zero_bounded_rounds']} / {grid['rounds']} | {model_status} |"
            )
        else:
            lines.append(f"| {case['case']} | {MISSING} | {MISSING} | {MISSING} | {MISSING} | unavailable |")
    for case in cases:
        sample = case.get("grid", {}).get("unattributed_example")
        if sample:
            edges = ", ".join(f"{e['pred']}→{e['succ']} ({e['source']})" for e in sample["incident_edges"])
            lines.extend(
                [
                    "",
                    f"{case['case']} run {sample['run']}: {sample['task_id_count']} unresolved task IDs, "
                    f"{sample['incident_edge_count']} incident edges. Sample: {edges}.",
                ]
            )
    return lines


def calendar_table(cases):
    lines = [
        "# A6 HSCB 日历调度七例",
        "",
        "单位 µs，采用正式轮均值。",
        "",
        "| 固定切片 | PGO L0 实测 | 零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    notes = []
    for row in cases:
        name, grid = row["case"], row.get("grid", {})
        actual = row.get("l0_us", {}).get("aicore_us")
        verified = row.get("hscb_proof_status") in ("verified_chain", "waits_observed")
        lower, fixed = grid.get("zero_lower"), grid.get("fixed_1us")

        def cell(stat):
            return f"{stat['mean']:.3f}" if stat else MISSING

        ratio = 100 * (actual["mean"] / fixed["mean"] - 1) if actual and fixed and fixed["mean"] > 0 else None
        lines.append(
            f"| {name} | {cell(actual) if verified else MISSING} | {cell(lower)} | {cell(fixed)} | "
            f"{percent(ratio) if verified else MISSING} |"
        )
        if grid.get("status") == "bounded":
            notes.append(
                f"- {name} 的零间隙列取已证明下界，可执行上界均值为 {cell(grid['zero_feasible'])} µs，"
                f"已证明最优 {grid['zero_optimal_rounds']}/{grid['rounds']} 轮。"
            )
        if not (verified and actual and lower and fixed):
            notes.append(f"- {name} 尚有缺项，见同目录 summary.md 的逐例状态。")
    return "\n".join(lines + (["", *notes] if notes else [])) + "\n"


def report(root, seconds):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Solver seconds must be positive and finite")
    cases = [summarize_case(root, case, seconds) for case in CASES]
    summary = {
        "status": "complete" if all(case["status"] == "complete" for case in cases) else "incomplete",
        "solver_seconds_per_round": seconds,
        "cases": cases,
    }
    save_json(root / "summary.json", summary)
    write_report(root / "a6-calendar-table.md", calendar_table(summary["cases"]))
    write_report(root / "summary.md", markdown(summary))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results_root", type=Path)
    parser.add_argument("--solver-seconds", type=float, default=3)
    args = parser.parse_args(argv)
    root = args.results_root.resolve()
    if not root.is_dir():
        parser.error("results_root must be an existing directory")
    if not math.isfinite(args.solver_seconds) or args.solver_seconds <= 0:
        parser.error("--solver-seconds must be positive and finite")
    summary = report(root, args.solver_seconds)
    print(f"{summary['status']}: {root / 'summary.md'}")
    return int(summary["status"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
