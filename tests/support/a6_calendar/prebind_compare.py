# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Replay frozen W and E binaries against the prebound early-signal runtime (E2)."""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean

import hwts_compare as hwts
import lowlat
from hscb_suite_report import save_json, write_report
from peer_ipc0 import fingerprint, read_json
from run_full_wave import REPO

ARMS = {"W": "W", "E": "E", "E2": "E"}
ORDER = {"trace": ("W", "E", "E2"), "forward": ("W", "E", "E2"), "reverse": ("E2", "E", "W")}


def applications(data):
    return {k: v for k, v in data["files"].items() if not k.startswith("lib/")}


def frozen(base):
    matrix = read_json(base / "hwts.json")
    data = {}
    for arm in ("W", "E"):
        src = base / arm / "prepared"
        record = read_json(src / "build.json")
        info = matrix["arms"][arm]
        if (
            fingerprint(src / "build.json") != info["package"]
            or record["revision"] != matrix["revision"]
            or record["runtime"]["backend"] != hwts.MODES[arm]
            or record["inputs"] != lowlat.files(lowlat.SOURCE)
            or record["files"] != lowlat.files(src)
            or record["runtime"]["pto_isa_pin"] != (REPO / "pto_isa.pin").read_text().strip()
            or hwts.disassembly(src, arm)["text"] != info["text"]
        ):
            raise ValueError(f"Unexpected frozen {arm} package or device image")
        data[arm] = record
    if applications(data["W"]) != applications(data["E"]):
        raise ValueError("Different baseline applications")
    return data, matrix


def prepare(root, base):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from simpler_setup.runtime_builder import _runtime_source_stamp  # noqa: PLC0415

    if root.is_relative_to(base):
        raise ValueError("Keep the saved HWTS experiment separate")
    source, previous = frozen(base)
    identity = dict(revision=lowlat.revision(), baseline=previous["revision"], source=fingerprint(base / "hwts.json"))
    stamp = _runtime_source_stamp(REPO)
    if not stamp:
        raise ValueError("Missing runtime sources")
    root.mkdir(exist_ok=True, parents=True)
    arms = {}
    for label, arm in ARMS.items():
        src = base / arm / "prepared"
        dest = root / label / "prepared"
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                if label == "E2":
                    print("Building E2", flush=True)
                    staged = hwts.prepare_runtime(src, source[arm], Path(tmp), hwts.MODES[arm])
                else:
                    # Only the package checkout changes. Keep the binary build receipt intact.
                    staged = Path(tmp) / "prepared"
                    shutil.copytree(src, staged)
                    data = dict(source[arm], revision=identity["revision"], frozen_revision=previous["revision"])
                    save_json(staged / "build.json", data)
                dest.parent.mkdir(exist_ok=True)
                staged.rename(dest)
        data = lowlat.verify(dest, hwts.MODES[arm])
        runtime = data["runtime"]
        if (
            applications(data) != applications(source[arm])
            or runtime["override_sha256"] != source["E"]["runtime"]["override_sha256"]
            or runtime["pto_isa_pin"] != source["E"]["runtime"]["pto_isa_pin"]
        ):
            raise ValueError(f"{label}: inputs, PTO-ISA or EXIT cadence changed")
        if label == "E2":
            if (
                runtime["base_runtime_source_sha256"] != stamp
                or data["base_package"] != previous["arms"]["E"]["package"]
            ):
                raise ValueError("Stale E2 build or different original package")
        elif data["files"] != source[arm]["files"] or runtime != source[arm]["runtime"]:
            raise ValueError(f"{arm}: baseline binaries changed")
        arms[label] = dict(package=fingerprint(dest / "build.json"), **hwts.disassembly(dest, arm))
        print(label, arms[label]["text"][:12], flush=True)
    if len({v["text"] for v in arms.values()}) != 3:
        raise ValueError("Expected three different device images")
    manifest = dict(identity, arms=arms)
    path = root / "hwts.json"
    if path.exists() and read_json(path) != manifest:
        raise ValueError("Changed packages, use a new output directory")
    save_json(path, manifest)
    print("READY: W / E / E2, Lowlat prebinding", flush=True)


def verify(root):
    matrix = read_json(root / "hwts.json")
    if matrix["revision"] != lowlat.revision() or set(matrix["arms"]) != set(ARMS):
        raise ValueError("Use the checkout and directory used to prepare E2")
    for label, arm in ARMS.items():
        folder = root / label / "prepared"
        if matrix["arms"][label]["package"] != fingerprint(folder / "build.json"):
            raise ValueError(f"{label}: package changed")
        lowlat.verify(folder, hwts.MODES[arm])
    return matrix


def verify_traces(traces):
    if len({r["order"] for r in traces.values()}) != 1 or len({r["stamp"][0] for r in traces.values()}) != 1:
        raise ValueError("Static plans or per-worker ordering changed")
    old, new = traces["E"], traces["E2"]
    if old["stamp"] != new["stamp"] or old["routes"] != new["routes"]:
        raise ValueError("HWTS positions or bindings changed")
    if len(set(old["targets"] + new["targets"])) != 1 or len(set(traces["W"]["targets"])) != 1:
        raise ValueError("HSCB targets changed")
    for r in (old, new):
        if not r["early"] or r["early"] != r["barriers"]:
            raise ValueError("Incomplete early arrivals")


def analyze(root, device, *, collect=False):
    manifest = verify(root)
    queue = hwts.field.select_queue(device) if collect else None
    cohort = {}
    runs = {}
    for stage, order in ORDER.items():
        runs[stage] = {}
        for label in order:
            print(stage, label, flush=True)

            def read():
                return hwts.read_step(root, ARMS[label], stage, manifest, device, cohort, label=label)

            data = read()
            if data is None and collect:
                hwts.field.submit(
                    queue, device, [sys.executable, str(Path(__file__).resolve()), "one", str(root), label, stage]
                )
                data = read()
            if data is None:
                raise ValueError(f"Missing {stage}/{label}")
            if stage != "trace" and data["stamp"] != runs["trace"][label]["stamp"]:
                raise ValueError(f"{label}: L0 and L2 bindings differ")
            runs[stage][label] = data
        if stage == "trace":
            verify_traces(runs["trace"])
            print("Matched lane order, HWTS positions and early arrivals", flush=True)
    text = summary(manifest, cohort["board"], runs)
    save_json(root / "details.json", dict(manifest=manifest, cohort=cohort, runs=runs))
    write_report(root / "feedback.md", text)
    print(text)


def summary(manifest, board, runs):
    traces = runs["trace"]
    restored = traces["E2"]
    selected = [i for i, s in enumerate(restored["routes"]) if s == "HWTS"]

    def counts(key):
        return [r[key] for r in restored["timing"]]

    lines = [
        f"# A6 Lowlat 预绑定 · {board['soc']} · 设备 {board['device']}",
        "",
        f"W / E 原始构建 {manifest['baseline'][:10]}，E2 构建 {manifest['revision'][:10]}。时间单位 µs。",
        f"逐核顺序一致。E 和 E2 每轮各 {len(selected)} 处 HWTS，逐核发送与接收对应。",
        f"- E2 各轮实际预绑定行 {counts('prebound_rows')}。",
        f"- E2 预绑定窗口发出提前信号 {counts('prebound_senders')}，其中 O-A {counts('prebound_projection_senders')}。",
    ]
    if not all(counts("prebound_projection_senders")):
        lines.append("- L2 未在每轮确认 O-A 从预绑定窗口发出信号，需检查记录路径。")
    lines += [
        "",
        "| 组 | 共同位置交接均值 / P50 / P95 | 43 对均值 / P50 / P95 | 整图 L2 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, r in traces.items():
        all_gaps = [v for row in r["gaps"] for v in row]
        covered = [row[i] for row in r["gaps"] for i in selected]
        lines.append(f"| {label} | {hwts.describe(covered)} | {hwts.describe(all_gaps)} | {r['window']:.3f} |")
    lines += [
        "",
        "| 组 | L0 正序 / 逆序 | AICore 均值 / P50 / P95 | Device 均值 | INFO 行 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    means = {}
    for label in ARMS:
        batches = [runs[k][label] for k in ("forward", "reverse")]
        samples = [r for b in batches for r in b["samples"]]
        means[label] = [mean(r["aicore_us"] for r in b["samples"]) for b in batches]
        counts_by_batch = [b["info_lines"] for b in batches]
        info = sum(counts_by_batch) if None not in counts_by_batch else "—"
        pair = " / ".join(f"{v:.3f}" for v in means[label])
        wall = mean(r["device_us"] for r in samples)
        lines.append(f"| {label} | {pair} | {hwts.describe([r['aicore_us'] for r in samples])} | {wall:.3f} | {info} |")
    lines += ["", "负差表示 E2 更快。"]
    for ref in ("E", "W"):
        diff = [x - y for x, y in zip(means["E2"], means[ref], strict=True)]
        gap = [mean(row[i] for row in restored["gaps"]) - mean(row[i] for row in traces[ref]["gaps"]) for i in selected]
        lines.append(
            f"- E2−{ref} AICore L0 正序 / 逆序 {diff[0]:+.3f} / {diff[1]:+.3f}，合计 {mean(diff):+.3f}"
            f"（{mean(diff) / mean(means[ref]):+.2%}）。共同位置交接 {mean(gap):+.3f}，"
            f"更短 {sum(v < 0 for v in gap)}/{len(gap)} 对。"
        )
        if diff[0] * diff[1] <= 0:
            lines.append(f"- E2 对 {ref} 的两批方向不一致或持平。")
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
            cmd.add_argument("label", choices=ARMS)
            cmd.add_argument("stage", choices=ORDER)
        else:
            cmd.add_argument("--device", type=int, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root, args.base.resolve(strict=True))
    elif args.action == "one":
        hwts.run_one(root, ARMS[args.label], args.stage, label=args.label)
    else:
        analyze(root, args.device, collect=args.action == "collect")


if __name__ == "__main__":
    main()
