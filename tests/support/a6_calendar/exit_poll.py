# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""A6 HSCB EXIT polling factorial. Work from one existing two-case package set."""

import argparse
import copy
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import mean, median

import device_wall
import field_hscb as field
import hscb_limits as limits
from hscb_suite_report import save_json, write_report
from inspect_handoffs import split_trace
from peer_ipc0 import fingerprint, read_json
from run_full_wave import HERE, REPO, RUNTIME

DIAMOND = "mpmd_diamond"
CHAIN = limits.FULL_WAVE
CASES = (DIAMOND, CHAIN)
# Delay after a completed/empty lane reads EXIT, lane stride, active HSCB check interval.
ARMS = {"A": (384, 4, 384), "B": (16000, 0, 384), "C": (384, 4, 16000), "D": (16000, 0, 16000)}
CORE = "a6/onboard/host_build_graph/aicore_kernel.o"
HEADER = Path("src/a5/runtime/host_build_graph/aicore/lane_loop.h")
PASSES = {"first": ("l0", 3, 10), "second": ("l0", 3, 10), "trace": ("l2", 2, 5)}


def overlay(source, arm):
    """Specialize the two independent delays in a private copy of the device header."""
    idle, stride, active = ARMS[arm]
    if source.count("PERCOUNTER_EXIT_POLL_CYCLES") != 3:
        raise ValueError("Unexpected EXIT interval users")
    replacements = [
        ("PERCOUNTER_EXIT_POLL_CYCLES = 384;", f"PERCOUNTER_EXIT_POLL_CYCLES = {idle};"),
        ("PERCOUNTER_EXIT_POLL_STRIDE_CYCLES = 4;", f"PERCOUNTER_EXIT_POLL_STRIDE_CYCLES = {stride};"),
        ("if (now - last_poll < PERCOUNTER_EXIT_POLL_CYCLES)", f"if (now - last_poll < {active}U)"),
    ]
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError(f"Unknown lane source: {old}")
        if arm != "A":
            source = source.replace(old, new)
    return source


def compile_core(folder, arm, *, backend="hscb", specialize=None):
    from simpler_setup.platform_info import load_build_config  # noqa: PLC0415
    from simpler_setup.runtime_builder import _DEFAULT_PROFILING_CONFIG, RuntimeBuilder  # noqa: PLC0415

    builder = RuntimeBuilder("a6")
    config = builder.runtime_dir / RUNTIME / "build_config.py"
    includes, sources = builder._resolve_target_dirs(config.parent, load_build_config(config), "aicore")
    original = REPO / HEADER
    if sources != [str(original.parent)] or sources[0] not in includes:
        raise ValueError("Unexpected A6 runtime source tree")
    dest = folder / "host_build_graph/aicore"
    shutil.copytree(original.parent, dest, ignore=shutil.ignore_patterns("__pycache__"))
    code = overlay(original.read_text(encoding="utf-8"), arm)
    if specialize is not None:
        code = specialize(code)
    header = dest / original.name
    header.write_text(code, encoding="utf-8")
    includes[includes.index(sources[0])] = str(dest)
    compiler = builder._runtime_compiler
    image = compiler.compile(
        "aicore",
        includes,
        [str(dest)],
        build_dir=str(folder / "cache"),
        output_dir=folder,
        cmake_defines={
            **_DEFAULT_PROFILING_CONFIG,
            "SIMPLER_A6_COMPLETION_COUNTERS": backend,
            "SIMPLER_RUNTIME_NAME": RUNTIME,
            "PTO_ISA_ROOT": compiler.pto_isa_root,
        },
    )
    return image, header


def text_digest(path):
    # ELF debug paths vary across builds. Compare just the linked device text.
    sections = subprocess.check_output(["readelf", "-SW", path], text=True)
    for line in sections.splitlines():
        fields = line.partition("]")[2].split()
        if fields[:2] == [".text", "PROGBITS"]:
            offset, size = (int(x, 16) for x in fields[3:5])
            code = path.read_bytes()[offset : offset + size]
            if len(code) == size and size:
                return hashlib.sha256(code).hexdigest()
    raise ValueError(f"Missing executable text in {path}")


def edited_build(original, arm, image_hash, code_hash, header_hash):
    build = copy.deepcopy(original)
    receipt = build["runtime_receipt"]
    if arm != "A":
        # Preserve the unmodified source tree identity separately from the experiment.
        receipt["base_runtime_source_sha256"] = receipt.pop("runtime_source_sha256")
        receipt["override_sha256"] = {HEADER.as_posix(): header_hash}
        receipt["runtime_sha256"][CORE] = image_hash
        build["files"]["lib/" + CORE] = image_hash
        build["base_archive_sha256"] = build.pop("archive_sha256")
    build["poll"] = {"arm": arm, "cycles": list(ARMS[arm]), "text": code_hash, "header": header_hash}
    return build


def originals(batch):
    inputs = {}
    for case in CASES:
        source = batch / "prepared" / case
        data = limits._read_prepared(source)
        if data["case"]["case"] != case:
            raise ValueError(f"Wrong input at {source}")
        inputs[case] = data
    for key in ("runner_sha256", "checkout_revision", "runtime_receipt"):
        if inputs[CHAIN][key] != inputs[DIAMOND][key]:
            raise ValueError(f"Different base {key} across cases")
    return inputs


def check_arm(batch, inputs, arm):
    folder = batch / "exit-poll/arms" / arm
    header = overlay((REPO / HEADER).read_text(encoding="utf-8"), arm).encode()
    if (folder / HEADER.name).read_bytes() != header:
        raise ValueError(f"Incorrect polling source in {folder}")
    core = folder / CHAIN / "lib" / CORE
    digest, code = fingerprint(core), text_digest(core)
    builds = {}
    for case, original in inputs.items():
        expected = edited_build(original, arm, digest, code, hashlib.sha256(header).hexdigest())
        builds[case] = limits._read_prepared(folder / case)
        if builds[case] != expected:
            raise ValueError(f"Unmatched {case} package in arm {arm}")
    return builds


def verify(batch):
    inputs = originals(batch)
    arms = {arm: check_arm(batch, inputs, arm) for arm in ARMS}
    if len({pair[CHAIN]["poll"]["text"] for pair in arms.values()}) != len(ARMS):
        raise ValueError("The four arms must contain distinct AICore instructions")
    return arms


def prepare(batch):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.a6_calendar_manifest import verified_build  # noqa: PLC0415

    inputs = originals(batch)
    for case, data in inputs.items():
        if verified_build(REPO, batch / "prepared" / case, "hscb") != data["runtime_receipt"]:
            raise ValueError(f"Base runtime receipt changed in {case}")
    output = batch / "exit-poll/arms"
    output.mkdir(parents=True, exist_ok=True)
    for arm, setting in ARMS.items():
        dest = output / arm
        if not dest.exists():
            print(f"Building {arm} {setting} (AICore only)", flush=True)
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                stage = Path(tmp) / "package"
                stage.mkdir()
                image, header = compile_core(Path(tmp) / "work", arm)
                code = text_digest(image)
                if arm == "A" and code != text_digest(batch / "prepared" / CHAIN / "lib" / CORE):
                    raise ValueError(
                        "Rebuilt A differs from the saved device code. Check the original CANN environment."
                    )
                shutil.copyfile(header, stage / HEADER.name)
                for case, data in inputs.items():
                    package = stage / case
                    shutil.copytree(batch / "prepared" / case, package)
                    if arm != "A":
                        shutil.copyfile(image, package / "lib" / CORE)
                    build = edited_build(data, arm, fingerprint(image), code, fingerprint(header))
                    save_json(package / "a6-runtime.json", build["runtime_receipt"])
                    save_json(package / limits.PREPARED_MANIFEST, build)
                    limits._read_prepared(package)
                stage.rename(dest)
        info = check_arm(batch, inputs, arm)[CHAIN]
        print(f"Verified {arm}: {info['poll']['text'][:16]}", flush=True)
    verify(batch)
    print("READY: A/B/C/D, 2 cases, 4 distinct device images")


def schedule():
    for segment, order in (("first", "ABCD"), ("second", "DCBA"), ("trace", "ABCD")):
        for case in CASES:
            for arm in order:
                yield case, arm, segment


def saved(folder, segment, build, device, cohort):
    level, warmup, rounds = PASSES[segment]
    completed = limits._completed_passes(folder)
    if not completed:
        return None
    if set(completed) != {level}:
        raise ValueError(f"Mixed levels in {folder}")
    native, info = completed[level]
    if (
        info["build"] != build
        or info["board"]["device"] != device
        or (info["warmup"], info["rounds"]) != (warmup, rounds)
    ):
        raise ValueError(f"Different image, input, device or sample counts in {folder}")
    identity = {key: info[key] for key in ("host", "board", "log_environment")}
    if cohort and cohort != identity:
        raise ValueError(f"Host, board or logging differs in {folder}")
    cohort.update(identity)
    return native, info


def collect(batch, device):
    arms = verify(batch)
    root = batch / "exit-poll"
    queue = field.select_queue(device)
    cohort = {}
    for index, (case, arm, segment) in enumerate(schedule(), 1):
        build = arms[arm][case]
        folder = root / "runs" / case / arm / segment
        level, warmup, rounds = PASSES[segment]
        print(f"[{index}/24] {case} {arm} {segment}", flush=True)
        done = saved(folder, segment, build, device, cohort)
        cmd = [
            sys.executable,
            str(HERE / "hscb_limits.py"),
            "run",
            str(root / "arms" / arm / case),
            str(folder),
            "--pass",
            level,
            "--warmup",
            str(warmup),
            "--rounds",
            str(rounds),
        ]
        if not done:
            field.submit(queue, device, cmd)
            done = saved(folder, segment, build, device, cohort)
        if not done:
            raise ValueError(f"No successful receipt in {folder}")
        if level == "l2":
            limits._level_samples(done[0], folder, level, done[1])


def join_waits(records, ids, hz):
    """Partition only the part of the two input waits after both branch kernels returned."""
    kernels = {e["task_id"]: e for e in records if e["kind"] == "kernel_end"}
    anchor = max(kernels[ids[i]]["cycles"] for i in (1, 2))
    sink = kernels[ids[3]]
    checkpoints = sorted(
        (e["cycles"], e["group"], e["threshold"])
        for e in records
        if e["kind"] == "hscb_wait_satisfied"
        and e["task_id"] == ids[3]
        and e["worker_id"] == sink["worker_id"]
        and e["block_index"] == sink["block_index"]
    )
    if len(checkpoints) != 2 or "wait_start_cycles" not in sink or "inputs_ready_cycles" not in sink:
        return None
    marks = [sink["wait_start_cycles"], checkpoints[0][0], checkpoints[1][0], sink["inputs_ready_cycles"]]
    if marks != sorted(marks) or marks[-1] > sink["kernel_start_cycles"]:
        return None
    clipped = [max(t, anchor) for t in marks]
    return {
        "targets": [entry[1:] for entry in checkpoints],
        "parts": [(b - a) * 1e6 / hz for a, b in zip(clipped, clipped[1:])],
    }


def l2_details(folder, sample, case):
    path = folder / sample["trace"]
    stages, gaps = split_trace(path, case, sample["kernel_window_cycles"])
    raw = read_json(path)
    records = raw["calendar_task_events"]["records"]
    # Match task placement and actual HSCB subscriptions, independent of timing.
    layout = sorted((r[0], r[1], r[6], r[7]) for r in raw["aicore_tasks"])
    waits = sorted(
        (e["worker_id"], e["task_id"], e["block_index"], e["group"], e["threshold"])
        for e in records
        if e["kind"] == "hscb_wait_satisfied"
    )
    joined = None
    if case["case"] == DIAMOND:
        ids = limits.read_replay_task_map(path, case["source"])
        joined = join_waits(records, ids, sample["clock_freq_hz"])
    layout_id = hashlib.sha256(repr((layout, waits, joined and joined["targets"])).encode()).hexdigest()
    return {
        "layout": layout_id,
        "join": joined,
        "stages": stages,
        "gaps": gaps,
        "window": sample["timing_us"]["kernel_window"],
        "hz": sample["clock_freq_hz"],
    }


def summarize(blocks, case):
    def times(name):
        return [r["aicore_us"] for r in blocks[name]]

    cores = times("first") + times("second")
    device = [r["device_us"] for name in ("first", "second") for r in blocks[name]]
    traces = blocks["trace"]
    return dict(
        first=mean(times("first")),
        second=mean(times("second")),
        core=mean(cores),
        p50=median(cores),
        device=mean(device),
        device_p50=median(device),
        outside=mean(device) - mean(cores),
        window=mean(t["window"] for t in traces),
        skew=mean(sum(s["skew"] for s in t["stages"]) for t in traces),
        gaps=mean(sum(g["gap"] for g in t["gaps"]) for t in traces),
        before=mean(t["gaps"][1]["before"] for t in traces),
        wait=mean(t["gaps"][1]["wait"] for t in traces),
        after=mean(t["gaps"][1]["after"] for t in traces),
        unknown=mean(t["gaps"][1]["unknown"] for t in traces),
        edge=mean(t["gaps"][1]["gap"] for t in traces),
        spread=mean(t["stages"][3 if case == CHAIN else 1]["spread"] for t in traces),
        first_gap=mean(t["gaps"][0]["gap"] for t in traces),
    )


def describe(case, runs):
    values = {a: summarize(runs[a], case) for a in ARMS}
    layouts = {t["layout"] for blocks in runs.values() for t in blocks["trace"]}
    note = "落核与 HSCB 等待目标一致" if len(layouts) == 1 else f"发现 {len(layouts)} 种落核或等待目标，需核对后再归因"
    out = [
        "",
        f"## {case} · {note}",
        "",
        "| 组 | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for arm, m in values.items():
        out.append(
            f"| {arm} | {m['first']:.3f} / {m['second']:.3f} | {m['core']:.3f} / {m['p50']:.3f} | "
            f"{m['device']:.3f} / {m['device_p50']:.3f} | {m['outside']:.3f} |"
        )
    out.extend(["", "| 仅调整 | 组间差 | AICore L0 | Device L0 | 窗口外 |", "| --- | --- | ---: | ---: | ---: |"])
    for label, x, y in (
        ("退场", "B", "A"),
        ("退场", "D", "C"),
        ("工作核", "C", "A"),
        ("工作核", "D", "B"),
        ("两项", "D", "A"),
    ):
        cells = " | ".join(f"{values[x][k] - values[y][k]:+.3f}" for k in ("core", "device", "outside"))
        out.append(f"| {label} | {x}−{y} | {cells} |")
    focus = "t1 → t2" if case == CHAIN else "t1∥t2 → t3"
    stage = "t3" if case == CHAIN else "两路 Vector"
    out.extend(
        [
            "",
            f"L2 第二处交接为 {focus}，首末启动差取 {stage}。",
            "",
            "| 组 | 核窗口 | 错峰合计 | 间隔合计 | 第一处 | 第二处 | 等待前 / 等输入 / 就绪后 / 未归属 | 首末启动差 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for arm, m in values.items():
        out.append(
            f"| {arm} | {m['window']:.3f} | {m['skew']:.3f} | {m['gaps']:.3f} | "
            f"{m['first_gap']:.3f} | {m['edge']:.3f} | {m['before']:.3f} / {m['wait']:.3f} / "
            f"{m['after']:.3f} / {m['unknown']:.3f} | {m['spread']:.3f} |"
        )
    out.extend(
        [
            "",
            "| 组 | L2 观察终点到设备结束 | 有效轮 | 菱形两次确认及收尾 | 有效轮 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for arm in ARMS:
        traces = runs[arm]["trace"]
        tails = [r["after_sinks_us"] for r in traces if "after_sinks_us" in r]
        tail = f"{mean(tails):.3f}" if tails else "—"
        pairs = [r["join"] for r in traces if r.get("join")]
        parts = " / ".join(f"{mean(values):.3f}" for values in zip(*(row["parts"] for row in pairs))) or "—"
        if case == CHAIN:
            out.append(f"| {arm} | {tail} | {len(tails)} | — | — |")
        else:
            out.append(f"| {arm} | {tail} | {len(tails)} | {parts} | {len(pairs)} |")
    return out


def report(batch, device):
    arms = verify(batch)
    cohort = {}
    root = batch / "exit-poll"
    runs = {c: {a: {} for a in ARMS} for c in CASES}
    clocks = set()
    for case, arm, segment in schedule():
        build = arms[arm][case]
        folder = root / "runs" / case / arm / segment
        done = saved(folder, segment, build, device, cohort)
        if not done:
            raise ValueError(f"Incomplete collection: {folder}")
        level = PASSES[segment][0]
        rows = limits._level_samples(done[0], folder, level, done[1])["samples"]
        if level == "l2":
            rows = [l2_details(folder, r, build["case"]) for r in rows]
            cpu = device_wall.samples(done[0], done[1], 2)
            if len(cpu) != len(rows):
                raise ValueError("L2 wall and task trace count differ")
            for trace, marks in zip(rows, cpu):
                trace.update(marks)
            clocks.update(t["hz"] for t in rows)
        runs[case][arm][segment] = rows
    if clocks != {1_000_000_000}:
        raise ValueError(f"Expected the A6 1 GHz profiling clock, found {clocks}")
    base = arms["A"][CHAIN]
    lines = [
        f"# A6 EXIT · {base['checkout_revision'][:10]} · {cohort['board']['soc']} · device {device}",
        "",
        "单位 µs。每组每例 L0 正逆各 10 轮，L2 5 轮，差值为均值之差。",
        "A 当前，B 放慢退场轮询，C 放慢工作核 EXIT 检查，D 两项都放慢。",
        "AICore 指令区 " + "、".join(f"{a} {arms[a][CHAIN]['poll']['text'][:10]}" for a in ARMS),
    ]
    for case in CASES:
        lines.extend(describe(case, runs[case]))
    text = "\n".join(lines) + "\n"
    save_json(root / "details.json", {"runs": runs, "cohort": cohort, "arms": ARMS})
    write_report(root / "feedback.md", text)
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "collect", "report"))
    parser.add_argument("batch", type=Path)
    parser.add_argument("--device", type=int, default=0)
    args = parser.parse_args()
    root = args.batch.resolve(strict=True)
    if args.action == "prepare":
        prepare(root)
    elif args.action == "collect":
        collect(root, args.device)
    else:
        report(root, args.device)


if __name__ == "__main__":
    main()
