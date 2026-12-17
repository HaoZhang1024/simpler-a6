# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare C/W on static A6 calendars, including per-launch L0 plan checks."""

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean, median

import hscb_limits as limits
import mixed_suite as suite
from hscb_suite_report import save_json, write_report
from lowlat import revision
from mixed_audit import trace_key
from peer_ipc0 import fingerprint, read_json
from run_full_wave import REPO, RUNTIME
from waitspr_audit import count_info

CASES = ("swa", "c2a_full")
PASSES = {"trace": ("l2", 1, 3), "forward": ("l0", 3, 10), "reverse": ("l0", 3, 10)}
HOST = f"a6/onboard/{RUNTIME}/libhost_runtime.so"
STAMP = re.compile(r"A6 static calendar: plan=([0-9a-f]{16}) binding=([0-9a-f]{16}) waits=(\d+)\b")


def build_host(folder, backend, pin):
    from simpler_setup.platform_info import load_build_config  # noqa: PLC0415
    from simpler_setup.runtime_builder import _DEFAULT_PROFILING_CONFIG, RuntimeBuilder  # noqa: PLC0415

    builder = RuntimeBuilder("a6")
    config = builder.runtime_dir / RUNTIME / "build_config.py"
    includes, sources = builder._resolve_target_dirs(config.parent, load_build_config(config), "host")
    compiler = builder._runtime_compiler
    folder.mkdir(parents=True, exist_ok=True)
    return compiler.compile(
        "host",
        includes,
        sources,
        build_dir=str(folder / "cache"),
        output_dir=folder,
        cmake_defines={
            **_DEFAULT_PROFILING_CONFIG,
            "SIMPLER_RUNTIME_NAME": RUNTIME,
            "SIMPLER_A6_COMPLETION_COUNTERS": backend,
            "SIMPLER_PTO_ISA_BUILD_COMMIT": pin,
            "PTO_ISA_ROOT": compiler.pto_isa_root,
        },
    )


def package(root, arm, case):
    return suite.package(root / arm, case)


def original(base, matrix, arm, case, pin):
    saved = matrix["arms"][arm]
    if suite.manifest_hash(base / arm, case) != saved["packages"][case]:
        raise ValueError(f"{case}/{arm}: source manifest changed")
    src = package(base, arm, case)
    data = limits._read_prepared(src, backend=suite.MODES[arm])
    if (
        data["runtime_receipt"] != saved["runtime"]
        or data["case"]["case"] != case
        or data["checkout_revision"] != matrix["source"]
        or data["runtime_receipt"]["pto_isa_pin"] != pin
        or suite.waitspr.artifact(src, arm) != saved["binary"]
    ):
        raise ValueError(f"{case}/{arm}: unexpected source runtime, pin or case")
    return data


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    matrix = read_json(base / "matrix.json")
    pin = (REPO / "pto_isa.pin").read_text().strip()
    stamp = _runtime_source_stamp(REPO)
    if not stamp or base == root or root.is_relative_to(base):
        raise ValueError("Use a separate fixed comparison directory in the new checkout")
    if matrix["arms"]["C"]["runtime"]["override_sha256"] != matrix["arms"]["W"]["runtime"]["override_sha256"]:
        raise ValueError("Different EXIT settings")
    sources = {(a, c): original(base, matrix, a, c, pin) for a in "CW" for c in CASES}
    for case in CASES:
        c, w = sources["C", case], sources["W", case]
        if c["case"] != w["case"] or suite.inputs(c["files"]) != suite.inputs(w["files"]):
            raise ValueError(f"{case}: runner, inputs or kernel binaries differ")
    identity = dict(revision=revision(), host_source=stamp, suite=matrix["revision"], source=matrix["source"])
    if (root / "fixed.json").exists():
        saved = verify(root)
        if saved["identity"] != identity or saved["base"] != fingerprint(base / "matrix.json"):
            raise ValueError("Different source data or build. Select a new output directory")
    else:
        root.mkdir(parents=True, exist_ok=True)
        if (root / "results").exists():
            raise ValueError("Do not mix existing runs with a new preparation")
        packages = {}
        for arm in "CW":
            target = root / arm
            if not target.exists():
                print(f"Building {arm} Host only", flush=True)
                host = build_host(root / "build" / arm, suite.MODES[arm], pin)
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    stage = Path(tmp) / arm
                    for case in CASES:
                        data = sources[arm, case]
                        dest = suite.package(stage, case)
                        shutil.copytree(package(base, arm, case), dest)
                        shutil.copyfile(host, dest / "lib" / HOST)
                        receipt = data["runtime_receipt"]
                        receipt["runtime_sha256"][HOST] = data["files"]["lib/" + HOST] = fingerprint(host)
                        receipt["host_override"] = identity
                        data["original_manifest"] = matrix["arms"][arm]["packages"][case]
                        save_json(dest / "a6-runtime.json", receipt)
                        save_json(dest / limits.PREPARED_MANIFEST, data)
                    stage.rename(target)
            packages[arm] = {}
            for case in CASES:
                data = limits._read_prepared(package(root, arm, case), backend=suite.MODES[arm])
                if (
                    data["runtime_receipt"]["host_override"] != identity
                    or data["original_manifest"] != matrix["arms"][arm]["packages"][case]
                ):
                    raise ValueError("Stale prepared package, select a fresh output directory")
                packages[arm][case] = suite.manifest_hash(target, case)
        save_json(
            root / "fixed.json", dict(identity=identity, base=fingerprint(base / "matrix.json"), packages=packages)
        )
        verify(root)
    print("READY: SWA + C2A full, C/W, static calendar", flush=True)


def verify(root):
    matrix = read_json(root / "fixed.json")
    if matrix["identity"]["revision"] != revision():
        raise ValueError("Run from the same checkout that prepared fixed.json")
    for arm in "CW":
        for case in CASES:
            if suite.manifest_hash(root / arm, case) != matrix["packages"][arm][case]:
                raise ValueError("Changed fixed package")
            limits._read_prepared(package(root, arm, case), backend=suite.MODES[arm])
    return matrix


def output(root, arm, case, segment):
    return root / "results" / case / segment / arm


def run_one(root, arm, case, segment):
    saved = read_json(root / "fixed.json")
    if suite.manifest_hash(root / arm, case) != saved["packages"][arm][case]:
        raise ValueError("Changed fixed package")
    suite.waitspr.configure_logging()
    limits.run_pass(
        package(root, arm, case),
        output(root, arm, case, segment),
        *PASSES[segment],
        backend=suite.MODES[arm],
        pgo_enabled=False,
    )


def host_stamp(native, arm, count):
    groups = suite.bindings(native, arm)
    logs = sorted((native / "rank0/host").glob("host.*.log"))
    stamps = [s for log in logs for s in STAMP.findall(log.read_text(errors="replace"))]
    if len(stamps) != count or len(set(stamps)) != 1 or len(groups) != 1:
        raise ValueError(f"{native}: {len(stamps)}/{count} static receipts, {len(set(stamps))} plans, groups {groups}")
    return (*stamps[0], next(iter(groups)))


def checked(root, arm, case, segment, device, cohort):
    level, warmup, rounds = PASSES[segment]
    step = limits._completed_passes(output(root, arm, case, segment)).get(level)
    if not step:
        return None
    native, info = step
    identity = {k: info[k] for k in ("host", "board", "log_environment")}
    if (
        info["board"]["device"] != device
        or info["log_environment"] != suite.waitspr.LOG_ENV
        or info.get("pgo_enabled") is not False
        or (info["warmup"], info["rounds"]) != (warmup, rounds)
        or (cohort and cohort != identity)
        or info["build"] != read_json(package(root, arm, case) / limits.PREPARED_MANIFEST)
    ):
        raise ValueError(f"{case}/{arm}/{segment}: changed package, PGO, sample count, board or logging")
    cohort.update(identity)
    graph = info["build"]["case"]
    limits._verify_numeric(native, device, limits.LEVELS[level], warmup, rounds, graph, pgo_enabled=False)
    stamp = host_stamp(native, arm, warmup + rounds)
    if level == "l0":
        samples = limits.l0_samples(native / "rank0", warmup, rounds)
        return dict(stamp=stamp, samples=samples, info_lines=count_info(native))
    keys, windows, waits = set(), [], []
    for i in range(warmup, warmup + rounds):
        path = limits._round_trace(native / "rank0", i)
        row = suite.trace(native, path, graph, arm)
        if row["groups"] != stamp[-1] or row["hz"] != info["clock_freq_hz"]:
            raise ValueError(f"{case}/{arm}: trace and Host disagree")
        keys.add(trace_key(read_json(path), row)[:3])
        windows.append(row["window"])
        waits.append(row["waits"])
    return dict(stamp=stamp, keys=sorted(keys), windows=windows, waits=waits, hz=info["clock_freq_hz"])


def mismatch(traces):
    c, w = traces["C"], traces["W"]
    if c["stamp"] != w["stamp"]:
        return "Host 排表或绑定不同"
    if c["hz"] != w["hz"]:
        return "L2 计时频率不同"
    if min(c["waits"] + w["waits"]) <= 0:
        return "存在未观察到 HSCB 等待的轮次"
    if len(c["keys"]) != 1 or c["keys"] != w["keys"]:
        return "L2 落核、核内顺序或等待目标不同"
    return ""


def analyze(root, device, queue=None, *, collect=False):
    manifest = verify(root)
    cohort = {}
    results = {}
    for case in CASES:
        item = {"reason": ""}
        results[case] = item
        for segment, order in (("trace", "CW"), ("forward", "CW"), ("reverse", "WC")):
            group = {}
            item[segment] = group
            for arm in order:
                print(f"{case} {segment} {arm}", flush=True)
                data = checked(root, arm, case, segment, device, cohort)
                if data is None and collect:
                    suite.field.submit(
                        queue,
                        device,
                        [sys.executable, str(Path(__file__).resolve()), "one", str(root), arm, case, segment],
                    )
                    data = checked(root, arm, case, segment, device, cohort)
                if data is None:
                    item["reason"] = f"缺少 {segment}/{arm}"
                    break
                group[arm] = data
                if segment != "trace" and data["stamp"] != item["trace"][arm]["stamp"]:
                    item["reason"] = f"{segment}/{arm} 的 L0 与 L2 排表或绑定不同"
                    break
            if not item["reason"] and segment == "trace":
                item["reason"] = mismatch(group)
            if item["reason"]:
                print(case, item["reason"], flush=True)
                break
    text = summary(manifest, device, results)
    save_json(root / "details.json", dict(cohort=cohort, results=results))
    write_report(root / "feedback.md", text)
    print(text)
    return int(any(v["reason"] for v in results.values()))


def summary(manifest, device, results):
    identity = manifest["identity"]
    lines = [
        f"# A6 固定排表 · 设备 {device} · Host {identity['revision'][:10]} · 设备运行库 {identity['suite'][:10]}",
        "",
        "关闭在线 PGO，C 为 HSCB 软件确认，W 为 WaitSpr。时间单位 µs，负差表示 W 更快。",
    ]
    for case, item in results.items():
        lines.extend(["", f"## {case}", ""])
        for arm, r in item["trace"].items():
            plan, binding, _, groups = r["stamp"]
            lines.append(
                f"- {arm} 排表 {plan}，绑定 {binding}，{groups} 组，等待数 {r['waits']}，"
                f"L2 核窗口均值 {mean(r['windows']):.3f}"
            )
        if item["reason"]:
            lines.extend(["", f"未通过固定排表校验，{item['reason']}。"])
            continue
        lines.extend(
            [
                "",
                "每次启动的 Host 排表与绑定一致，L2 的实际落核、核内执行顺序和等待目标一致。",
                "",
                "| L0 顺序 | C 均值 | W 均值 | W−C | W 相对 C | C / W 中位数 | Device C / W | 入口 INFO 行 C / W |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        diffs = []
        for key, label in (("forward", "C→W"), ("reverse", "W→C"), ("both", "合计")):
            segments = ("forward", "reverse") if key == "both" else (key,)
            runs = {a: [r for s in segments for r in item[s][a]["samples"]] for a in "CW"}
            c, w = [mean(r["aicore_us"] for r in runs[a]) for a in "CW"]
            med = " / ".join(f"{median(r['aicore_us'] for r in runs[a]):.3f}" for a in "CW")
            wall = " / ".join(f"{mean(r['device_us'] for r in runs[a]):.3f}" for a in "CW")
            info = []
            for a in "CW":
                counts = [item[s][a]["info_lines"] for s in segments]
                info.append("—" if None in counts else str(sum(counts)))
            lines.append(
                f"| {label} | {c:.3f} | {w:.3f} | {w - c:+.3f} | {w / c - 1:+.2%} | {med} | {wall} | "
                f"{' / '.join(info)} |"
            )
            if key != "both":
                diffs.append(w - c)
        if diffs[0] * diffs[1] <= 0:
            lines.extend(["", "两个顺序的差值方向不一致或出现持平，分开看两批。"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "collect", "report", "one"):
        cmd = actions.add_parser(name)
        cmd.add_argument("root", type=Path)
        if name == "prepare":
            cmd.add_argument("base", type=Path)
        elif name == "one":
            cmd.add_argument("arm", choices=("C", "W"))
            cmd.add_argument("case", choices=CASES)
            cmd.add_argument("segment", choices=PASSES)
        else:
            cmd.add_argument("--device", type=int, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.base.resolve(strict=True))
    elif args.action == "one":
        run_one(root, args.arm, args.case, args.segment)
    elif args.action == "collect":
        return analyze(root, args.device, suite.field.select_queue(args.device), collect=True)
    else:
        return analyze(root, args.device)
    return 0


if __name__ == "__main__":
    sys.exit(main())
