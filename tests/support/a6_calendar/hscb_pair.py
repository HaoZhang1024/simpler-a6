#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Compare the field-built HSCB and SRAM A6 calendars on the same six-stage replay."""

import argparse
import json
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path

from peer_ipc0 import identify_board, image_hashes, read_json, run_native
from run_full_wave import AICORE_WALL, DEVICE_WALL, EXECUTIONS, REPO, STAGES, measure_swimlane


def capture_round(path, runtime):
    raw = read_json(path)
    if raw["metadata"].get("platform") != "a6":
        raise ValueError(f"Expected an A6 archive: {path}")
    result = measure_swimlane(path, runtime=runtime, require_completion_events=False)
    epoch = raw["aicore_tasks"][0][6]
    events = raw.get("calendar_task_events", {})
    records = [e for e in events.get("records", []) if e.get("run_epoch") == epoch and e.get("task_id") in (3, 4)]
    # Keep the field build's original event names. An ordinary completion_issue does not identify its transport.
    hscb = [e for e in records if any(word in e["kind"].lower() for word in ("hscb", "scb_", "waitspr"))]
    return {"epoch": epoch, "members": [s["members"] for s in result["stages"]],
            "layout": result["placement_sha256"], "gaps_us": result["handoff_us"],
            "l2_wall_us": result["worker_wall_us"], "dropped": events.get("dropped"),
            "t3_t4_events": dict(Counter(f't{e["task_id"]}.{e["kind"]}' for e in records)),
            "t3_t4_hscb_events": dict(Counter(f't{e["task_id"]}.{e["kind"]}' for e in hscb)),
            "hscb_samples": [dict(e) for e in (hscb[:2] + hscb[-2:] if len(hscb) > 4 else hscb)]}


def l0_samples(rank, warmup, rounds):
    # This repository's parser can run as a standalone tool without installing the runtime.
    sys.path.insert(0, str(REPO / "simpler_setup/tools"))
    try:
        from strace_timing import group_invocations, parse_spans
    finally:
        sys.path.pop(0)
    logs = sorted((rank / "host").glob("host.*.log"))
    lines = (line for f in logs for line in f.read_text(errors="replace").splitlines())
    samples = []
    for invocation in group_invocations(parse_spans(lines)):
        wall = [s for s in invocation.spans if s.name == AICORE_WALL]
        device = [s for s in invocation.spans if s.name == DEVICE_WALL]
        if not wall and not device:
            continue
        if len(wall) != 1 or len(device) != 1 or not 0 < wall[0].dur <= device[0].dur:
            raise ValueError(f"Missing or inconsistent timing pair in {rank}, invocation {invocation.inv}")
        samples.append({"inv": invocation.inv, "aicore_us": wall[0].dur / 1000, "device_us": device[0].dur / 1000})
    if len(samples) != warmup + rounds:
        raise ValueError(f"Expected {warmup + rounds} L0 timing pairs under {rank}, got {len(samples)}")
    return samples[warmup:]


def compare(args, report, save):
    bundle = args.bundle.resolve(strict=True)
    spec = read_json(bundle / "case.json")
    runtime = spec["runtime"]
    if (spec.get("case") != "full_wave_mix_chain" or spec.get("platform") != "a6"
            or runtime not in ("percounter", "host_build_graph") or spec.get("device_count") != 1
            or spec["source"]["executions"] != EXECUTIONS or (bundle / "snapshot.txt").read_text().strip() != "analytical"):
        raise ValueError("Select the A6 54C+54V six-stage analytical bundle used by the native runner")
    for i, (blocks, roles) in enumerate(STAGES, 1):
        ref = bundle / "reference" / f"{i}.bin"
        if ref.stat().st_size != blocks * len(roles) * 16 * 8:
            raise ValueError(f"Missing full reference including padding: {ref}")
    runner = args.runner.resolve(strict=True)
    libraries = {"sram": args.sram.resolve(strict=True), "hscb": args.hscb.resolve(strict=True)}
    images = {name: image_hashes(runner, bundle, lib, runtime) for name, lib in libraries.items()}
    if images["hscb"]["aicore_kernel.o"] == images["sram"]["aicore_kernel.o"]:
        raise ValueError("Both inputs resolve to the same AICore image. Select the two separately built calendars")
    report.update(board=identify_board(args.identify), images=images, runtime=runtime, runs=[])
    device = report["board"]["device"]
    save()
    # In each L2 job, reuse one worker for three consecutive replays. L0 runs have separate warmups.
    jobs = [(2, "hscb"), (2, "sram"), (0, "sram"), (0, "hscb"), (0, "hscb"), (0, "sram")]
    for i, (level, arm) in enumerate(jobs, 1):
        folder = args.output.resolve() / f"{i}-{arm}-L{level}"
        warmup, rounds = (0, 3) if level == 2 else (1, 5)
        run = {"arm": arm, "level": level, "directory": folder.name, "warmup": warmup, "rounds": rounds}
        report["runs"].append(run)
        save()
        run["result"] = run_native(runner, bundle, libraries[arm], runtime, device, folder,
                                   level=level, warmup=warmup, rounds=rounds)
        rank = folder / "rank0"
        if level == 2:
            run["captures"] = []
            for n in range(rounds):
                paths = list((rank / f"run{n}").glob("chip_swimlane_records*.json"))
                if len(paths) != 1:
                    run.setdefault("missing_l2", []).append({"round": n, "capture_files": len(paths)})
                    save()
                    continue
                run["captures"].append(capture_round(paths[0], runtime))
                save()
        else:
            run["samples"] = l0_samples(rank, warmup, rounds)
        save()
    layouts = [c["layout"] for batch in report["runs"] for c in batch.get("captures", [])]
    report["same_observed_l2_layout"] = len(set(layouts)) == 1 if len(layouts) == 6 else None
    means = {}
    for arm in libraries:
        samples = [s for batch in report["runs"] if batch["arm"] == arm for s in batch.get("samples", [])]
        means[arm] = {key: statistics.mean(s[key] for s in samples) for key in ("aicore_us", "device_us")}
    report["l0_mean_us"] = means
    report["hscb_minus_sram_us"] = {k: means["hscb"][k] - means["sram"][k] for k in means["hscb"]}
    report["status"] = "completed" if len(layouts) == 6 else "missing_l2"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("identify", "runner", "bundle", "hscb", "sram", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"status": "running"}
    dest = args.output / "feedback.json"

    def save():
        temp = dest.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(dest)

    try:
        compare(args, report, save)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report.update(status="failed", error=str(exc))
    save()
    print(f"{report['status']}: {dest}")
    if "error" in report:
        print(report["error"], file=sys.stderr)
    return int(report["status"] != "completed")


if __name__ == "__main__":
    sys.exit(main())
