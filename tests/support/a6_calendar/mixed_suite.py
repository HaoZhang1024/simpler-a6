# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run a matched A6 calendar sweep using the eight frozen single-card cases."""

import argparse
import copy
import os
import platform
import re
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean

import exit_poll as poll
import field_hscb as field
import grid_bounds as grid
import hscb_limits as limits
import lowlat
import waitspr
from hscb_suite_report import save_json, write_report
from peer_ipc0 import fingerprint, read_json
from run_full_wave import REPO, _verify_counter_bind, build_calendar_runtime
from waitspr_audit import count_info

MODES = {"N": "cntnotify", "C": "hscb", "W": "hscb-mixed-waitspr"}
LOW = "lowlat"
CASES = (LOW, "swa", "c1a_reuse", *(case for case in field.CASES if case not in {"swa", "c1a_reuse"}))


def package(base, case):
    return base / LOW / "prepared" if case == LOW else base / "prepared" / case


def inputs(files):
    return {p: h for p, h in files.items() if not p.startswith("lib/")}


def frozen(base):
    """A previous checkout produced the runner, task graphs and callable images."""
    low = package(base, LOW)
    original = read_json(low / "build.json")
    if original["inputs"] != lowlat.files(lowlat.SOURCE) or original["files"] != lowlat.files(low):
        raise ValueError("Frozen Lowlat inputs or binaries differ from their manifest")
    records = {LOW: original}
    for case in field.CASES:
        data = limits._read_prepared(package(base, case))
        if (
            data["case"]["case"] != case
            or data["checkout_revision"] != original["revision"]
            or data["runner_sha256"] != original["files"][lowlat.NATIVE_RUNNER]
            or data["runtime_receipt"] != original["runtime"]
        ):
            raise ValueError(f"{case}: mixed source packages, runner or runtime")
        records[case] = data
    return records


def build_arm(base, records, dest, arm):
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    mode = MODES[arm]
    runtime = build_calendar_runtime(mode)
    receipt = verified_build(REPO, runtime, mode)
    if receipt["pto_isa_pin"] != records[LOW]["runtime"]["pto_isa_pin"]:
        raise ValueError("Runtime and frozen kernels require different PTO-ISA revisions")
    libs = {name: runtime / "lib" / name for name in receipt["runtime_sha256"]}
    if arm != "N":
        # Match the 16 us active EXIT check interval in both HSCB arms.
        core, header = poll.compile_core(dest.parent / "work", "C", backend=mode)
        receipt["base_runtime_source_sha256"] = receipt.pop("runtime_source_sha256")
        receipt["override_sha256"] = {poll.HEADER.as_posix(): fingerprint(header)}
        libs[poll.CORE] = core
        receipt["runtime_sha256"][poll.CORE] = fingerprint(core)
    for case, source in records.items():
        data = copy.deepcopy(source)
        target = package(dest, case)
        shutil.copytree(package(base, case), target)
        for name, binary in libs.items():
            key = "lib/" + name
            shutil.copyfile(binary, target / key)
            data["files"][key] = receipt["runtime_sha256"][name]
        if case == LOW:
            data["input_revision"] = data["revision"]
            data["revision"] = lowlat.revision()
            data["runtime"] = receipt
            save_json(target / "build.json", data)
        else:
            data["base_archive_sha256"] = data.pop("archive_sha256")
            data["runtime_receipt"] = receipt
            save_json(target / "a6-runtime.json", receipt)
            save_json(target / limits.PREPARED_MANIFEST, data)


def check_arm(dest, arm, records=None):
    mode = MODES[arm]
    low = lowlat.verify(package(dest, LOW), backend=mode)
    files = {LOW: low["files"]}
    for case in field.CASES:
        data = limits._read_prepared(package(dest, case), backend=mode)
        if (
            data["case"]["case"] != case
            or data["runtime_receipt"] != low["runtime"]
            or data["checkout_revision"] != low["input_revision"]
            or data["runner_sha256"] != low["files"][lowlat.NATIVE_RUNNER]
        ):
            raise ValueError(f"{arm}/{case}: inconsistent application or runtime")
        if records and data["case"] != records[case]["case"]:
            raise ValueError(f"{arm}/{case}: task graph changed")
        files[case] = data["files"]
    if records and any(inputs(f) != inputs(records[c]["files"]) for c, f in files.items()):
        raise ValueError(f"{arm}: frozen applications differ")
    return low


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    records = frozen(base)
    stamp = _runtime_source_stamp(REPO)
    matrix = {}
    root.mkdir(parents=True, exist_ok=True)
    for arm in MODES:
        dest = root / arm
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                stage = Path(tmp) / arm
                build_arm(base, records, stage, arm)
                check_arm(stage, arm, records)
                stage.rename(dest)
        receipt = check_arm(dest, arm, records)["runtime"]
        if not stamp or receipt.get("base_runtime_source_sha256", receipt.get("runtime_source_sha256")) != stamp:
            raise ValueError(f"{arm}: stale runtime, use a new output directory")
        matrix[arm] = {
            "runtime": receipt,
            "binary": waitspr.artifact(package(dest, LOW), arm),
            "packages": {case: manifest_hash(dest, case) for case in CASES},
        }
        print(arm, matrix[arm]["binary"], flush=True)
    if matrix["C"]["runtime"]["override_sha256"] != matrix["W"]["runtime"]["override_sha256"]:
        raise ValueError("Different control polling settings")
    if len({v["binary"]["text"] for v in matrix.values()}) != 3:
        raise ValueError("Expected three distinct device images")
    save_json(root / "matrix.json", dict(revision=lowlat.revision(), source=records[LOW]["revision"], arms=matrix))
    print("READY: 3 runtimes, 24 packages, Lowlat + 7 standard cases", flush=True)


def manifest_hash(dest, case):
    return fingerprint(package(dest, case) / ("build.json" if case == LOW else limits.PREPARED_MANIFEST))


def verify(root):
    matrix = read_json(root / "matrix.json")
    if matrix["revision"] != lowlat.revision():
        raise ValueError("Changed checkout since preparation")
    for arm, mode in MODES.items():
        item = matrix["arms"][arm]
        if item["runtime"]["backend"] != mode or check_arm(root / arm, arm)["runtime"] != item["runtime"]:
            raise ValueError(f"{arm}: runtime mismatch")
        for case in CASES:
            if manifest_hash(root / arm, case) != item["packages"][case]:
                raise ValueError(f"{arm}/{case}: package changed")
    return matrix


def schedule():
    for case in CASES:
        for level, order in (("l2", "NCW"), ("l0", "WCN")):
            for arm in order:
                yield case, arm, level


def counts(case, level):
    if case == LOW:
        name = "normal" if level == "l0" else "l2"
        return lowlat.WARMUP[name], lowlat.PASSES[name][1]
    return (3, 10) if level == "l0" else (2, 10 if case == limits.FULL_WAVE else 5)


def one(root, case, arm, level):
    waitspr.configure_logging()
    dest = root / arm
    expected = read_json(root / "matrix.json")["arms"][arm]["packages"][case]
    if manifest_hash(dest, case) != expected:
        raise ValueError("Prepared case changed")
    if case != LOW:
        limits.run_pass(package(dest, case), dest / "results" / case, level, *counts(case, level), backend=MODES[arm])
        return

    name = "normal" if level == "l0" else "l2"
    folder = dest / LOW / name
    folder.mkdir()
    info = {
        "host": platform.node(),
        "log_environment": {k: os.environ.get(k) for k in waitspr.LOG_ENV},
        "passed": False,
    }
    try:
        lowlat.run(dest / LOW, name, info, backend=MODES[arm])
        info["passed"] = True
    finally:
        save_json(folder / "feedback.json", info)


def saved(root, case, arm, level, device, cohort):
    dest = root / arm
    if case == LOW:
        name = "normal" if level == "l0" else "l2"
        native = dest / LOW / name
        if not native.exists():
            return None
        info = read_json(native / "feedback.json")
        if (
            not info["passed"]
            or info["action"] != name
            or info["pgo"] is not False
            or info["package"] != manifest_hash(dest, case)
            or len(info["checks"]) != info["rounds"]
        ):
            raise ValueError(f"Invalid Lowlat job in {native}")
    else:
        step = limits._completed_passes(dest / "results" / case).get(level)
        if not step:
            return None
        native, info = step
        if info["build"] != read_json(package(dest, case) / limits.PREPARED_MANIFEST):
            raise ValueError(f"Different inputs or runtime in {native}")
    identity = {key: info[key] for key in ("host", "board", "log_environment")}
    if (
        info["board"]["device"] != device
        or info["log_environment"] != waitspr.LOG_ENV
        or (info["warmup"], info["rounds"]) != counts(case, level)
        or (cohort and cohort != identity)
    ):
        raise ValueError(f"Different environment, device or round counts in {native}")
    cohort.update(identity)
    return native, info


def bindings(native, arm):
    text = "\n".join(p.read_text(errors="replace") for p in (native / "rank0/host").glob("host.*.log"))
    if arm == "N":
        _verify_counter_bind(text.splitlines(), "cntnotify")
        return {0}
    prefix = "A6 calendar" if arm == "C" else "A6 mixed WaitSpr"
    found = re.findall(prefix + r": HSCB groups=(\d+) GM watermark/fallback slots=(\d+)", text)
    if not found or any(not 0 <= int(g) <= min(8, int(n)) for g, n in found):
        raise ValueError(f"{arm}: missing or invalid HSCB binding in {native}")
    return {int(g) for g, _ in found}


def trace(folder, path, case, arm):
    raw = read_json(path)
    name = case["case"]
    events = raw["calendar_task_events"]
    groups = events.get("hscb_group_count", 0)
    extra = {}
    if name in waitspr.CASES:
        details = waitspr.trace_details(folder, path, case, arm)
        extra = {key: details[key] for key in ("stages", "gaps", "join")}
        window = details["window"]
    else:
        proof = limits.analyze_model_trace(path, case, allow_no_hscb=True)
        window = proof["timing_us"]["kernel_window"]
    workers = [(t, w, b) for w, t, _, _, _, _, b, _ in raw["aicore_tasks"]]
    targets = [
        (e["task_id"], e["worker_id"], e["block_index"], e["group"], e["threshold"])
        for e in events["records"]
        if e["kind"] == "hscb_wait_satisfied"
    ]
    if arm == "N" and (targets or groups or events.get("hscb_terminal")):
        raise ValueError(f"CntNotify trace contains hardware credits: {path}")
    if len(targets) != len(set(targets)) or not {t[:3] for t in targets}.issubset(set(workers)):
        raise ValueError(f"Missing member for HSCB wait: {path}")
    return dict(
        groups=groups,
        waits=len(targets),
        placement=lowlat._identity_digest(workers),
        targets=lowlat._identity_digest(targets),
        window=window,
        hz=limits._clock(raw),
        path=str(path.relative_to(folder)),
        **extra,
    )


def measure(case, arm, level, job):
    native, info = job
    groups = bindings(native, arm)
    if case == LOW:
        if level == "l0":
            return info["l0_us"]
        if (
            not set(info["hscb_groups"]) <= groups
            or info["projection_pairs"] != 43 * info["rounds"]
            or info["projection_members"] != 860 * info["rounds"]
        ):
            raise ValueError("Lowlat projection set or binding mismatch")
        return info
    if level == "l0":
        rows = limits._level_samples(native, native, level, info)["samples"]
        return {key: mean(r[key] for r in rows) for key in ("aicore_us", "device_us")}
    warmup, rounds = counts(case, level)
    graph = info["build"]["case"]
    limits._verify_numeric(native, info["board"]["device"], 2, warmup, rounds, graph)
    rows = [trace(native, limits._round_trace(native / "rank0", i), graph, arm) for i in range(warmup, warmup + rounds)]
    if any(r["hz"] != info["clock_freq_hz"] or r["groups"] not in groups for r in rows):
        raise ValueError(f"Trace clock or HSCB groups differ from execution in {native}")
    return {k: [r[k] for r in rows] for k in ("placement", "targets")} | {
        "hscb_groups": [r["groups"] for r in rows],
        "hscb_waits": [r["waits"] for r in rows],
        "kernel_window_us": mean(r["window"] for r in rows),
        "rows": rows,
    }


def collect(root, device):
    verify(root)
    queue = field.select_queue(device)
    cohort = {}
    for i, (case, arm, level) in enumerate(schedule(), 1):
        print(f"[{i}/48] {case} {arm} {level}", flush=True)
        job = saved(root, case, arm, level, device, cohort)
        if not job:
            field.submit(
                queue, device, [sys.executable, str(Path(__file__).resolve()), "one", str(root), case, arm, level]
            )
            job = saved(root, case, arm, level, device, cohort)
        if not job:
            raise ValueError(f"Missing successful {case}/{arm}/{level}")
        measure(case, arm, level, job)
    print("DONE: 48 passes", flush=True)


def models(native, info, data, seconds):
    rounds = [grid.analyze_round(native / r["path"], info["build"]["case"], seconds) for r in data["rows"]]

    def avg(name, key):
        values = [r[name].get(key) for r in rounds]
        return None if None in values else mean(values) * grid.QUANTUM_NS / 1000

    data["zero"] = avg("zero_gap", "lower_ticks")
    data["fixed"] = avg("fixed_worker_1us", "ticks")
    data["optimal"] = sum(bool(r["zero_gap"].get("optimal")) for r in rounds)
    data["model_results"] = [{k: r[k] for k in ("fixed_worker_1us", "zero_gap")} for r in rounds]


def comparison(traces, case):
    if set(traces) != set(MODES):
        return "缺组"
    labels = []
    if len({p for r in traces.values() for p in r["placement"]}) > 1:
        labels.append("落核变化")
    pair = [traces[a] for a in "CW"]
    if len({p for r in pair for p in r["targets"]}) > 1:
        labels.append("等待目标变化")
    if any(min(r["hscb_waits"]) == 0 for r in pair):
        labels.append("存在无 HSCB 等待的轮次")
    if case == LOW and any(
        r["projection_hscb_members"] != r["projection_members"] or r["projection_hscb_pairs"] != r["projection_pairs"]
        for r in pair
    ):
        labels.append("投影覆盖不全")
    return "、".join(labels) or "一致"


def fmt(v):
    return "—" if v is None else f"{v:.3f}"


def summary(matrix, cohort, results):
    board = cohort["board"]
    lines = [
        f"# A6 日历 · {matrix['revision'][:10]} · 输入 {matrix['source'][:10]} · "
        f"{board['soc']} · 设备 {board['device']}",
        "",
        "N 为 CntNotify，C 为通用 HSCB 软件确认，W 为通用 HSCB 硬件等待。时间单位 µs，CANN 全局日志等级 2。",
        "WAIT_SPR 静态位置数 " + " / ".join(f"{a} {v['binary']['waitspr_sites']}" for a, v in matrix["arms"].items()),
        "",
        "## Lowlat · PGO 关闭，43 对投影交接 × 3 轮",
        "",
        "| 组 | AICore L0 | Device L0 | L2 窗口 | 均值 / P50 / P95 | HSCB 对数 | HSCB 成员 | 每轮组数 / 等待事件 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for arm, passes in results[LOW].items():
        l0 = passes.get("l0", {})
        r = passes.get("l2")
        if not r:
            continue
        gaps = " / ".join(fmt(r["projection_first_start_" + k + "_us"]) for k in ("mean", "p50", "p95"))
        lines.append(
            f"| {arm} | {fmt(l0.get('aicore_us'))} | {fmt(l0.get('device_us'))} | {fmt(r['kernel_window_us'])} | "
            f"{gaps} | {r['projection_hscb_pairs']}/{r['projection_pairs']} | "
            f"{r['projection_hscb_members']}/{r['projection_members']} | {r['hscb_groups']} / {r['hscb_waits']} |"
        )
    lines += [
        "",
        "## 七例 · PGO 开启，最优轮指已证明零间隙下界可达的轮次，等待指 HSCB 等待满足事件",
        "",
        "| 用例 | 组 | AICore L0 | Device L0 | L2 | 零间隙下界 | 1 µs 模型 | L0 偏差 | 最优轮 | 等待/轮 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for case in field.CASES:
        for arm, passes in results[case].items():
            r = passes.get("l2")
            if not r:
                continue
            l0 = passes.get("l0", {})
            core, fixed = l0.get("aicore_us"), r["fixed"]
            delta = f"{(core / fixed - 1):+.2%}" if core is not None and fixed else "—"
            lines.append(
                f"| {case} | {arm} | {fmt(core)} | {fmt(l0.get('device_us'))} | {fmt(r['kernel_window_us'])} | "
                f"{fmt(r['zero'])} | {fmt(fixed)} | {delta} | {r['optimal']}/{len(r['rows'])} | "
                f"{mean(r['hscb_waits']):.1f} |"
            )
    lines += [
        "",
        "## 落核与等待目标",
        "",
        "比较三组 L2 的落核和 C/W 的等待目标。Lowlat 的等待目标只看 O-B。存在差异时单列原始值。",
        "",
        "| 用例 | 核对 | W−N AICore | W−C AICore |",
        "| --- | --- | ---: | ---: |",
    ]
    for case, arms in results.items():
        match = comparison({a: p["l2"] for a, p in arms.items() if "l2" in p}, case)
        deltas = ["—", "—"]
        if match == "一致" and all("l0" in p for p in arms.values()):
            deltas = [f"{arms['W']['l0']['aicore_us'] - arms[a]['l0']['aicore_us']:+.3f}" for a in "NC"]
        lines.append(f"| {case} | {match} | {deltas[0]} | {deltas[1]} |")
    lines += [
        "",
        "## L2 分段 · 从 t0 开始，菱形两路分支合为一段",
        "",
        "| 用例 | 组 | 段间间隔 | 各段错峰 | 第二处等待前 / 等待 / 就绪后 / 未归属 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case in waitspr.CASES:
        for arm, passes in results[case].items():
            if "l2" not in passes:
                continue
            rows = passes["l2"]["rows"]

            def vector(key, label):
                return " / ".join(fmt(mean(r[key][i][label] for r in rows)) for i in range(len(rows[0][key])))

            edge = " / ".join(fmt(mean(r["gaps"][1][k] for r in rows)) for k in ("before", "wait", "after", "unknown"))
            lines.append(f"| {case} | {arm} | {vector('gaps', 'gap')} | {vector('stages', 'skew')} | {edge} |")
    counts = {
        f"{c}/{a}": p["l0"].get("info_lines") for c, arms in results.items() for a, p in arms.items() if "l0" in p
    }
    lines += ["", f"L0 AICPU 入口 INFO 行数，含预热。{sum(v == 0 for v in counts.values())}/{len(counts)} 项为 0。"]
    for key, value in counts.items():
        if value != 0:
            lines.append(f"- {key} {value if value is not None else '缺少导出日志'}")
    return "\n".join(lines) + "\n"


def report(root, device, seconds):
    matrix = verify(root)
    cohort = {}
    results = {case: {arm: {} for arm in MODES} for case in CASES}
    missing = []
    for case, arm, level in schedule():
        job = saved(root, case, arm, level, device, cohort)
        if not job:
            missing.append(f"{case}/{arm}/{level}")
            continue
        data = measure(case, arm, level, job)
        if level == "l0":
            data["info_lines"] = count_info(job[0])
        if level == "l2" and case != LOW:
            print(f"Model {case}/{arm}", flush=True)
            models(*job, data, seconds)
            if data["zero"] is None or data["fixed"] is None:
                missing.append(f"{case}/{arm}/model")
        results[case][arm][level] = data
    if not cohort:
        raise ValueError("No completed runs")
    text = summary(matrix, cohort, results)
    if missing:
        text += "\n缺少 " + "、".join(missing) + "\n"
    save_json(root / "details.json", dict(cohort=cohort, results=results, missing=missing))
    write_report(root / "feedback.md", text)
    print(text)
    return int(bool(missing))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "collect", "report", "one"):
        cmd = commands.add_parser(name)
        cmd.add_argument("root", type=Path)
        if name == "prepare":
            cmd.add_argument("base", type=Path)
        elif name == "one":
            cmd.add_argument("case", choices=CASES)
            cmd.add_argument("arm", choices=MODES)
            cmd.add_argument("level", choices=limits.LEVELS)
        else:
            cmd.add_argument("--device", type=int, required=True)
            if name == "report":
                cmd.add_argument("--solver-seconds", type=float, default=20.0)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.base.resolve(strict=True))
    elif args.action == "one":
        one(root, args.case, args.arm, args.level)
    elif args.action == "collect":
        collect(root, args.device)
    else:
        return report(root, args.device, args.solver_seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
