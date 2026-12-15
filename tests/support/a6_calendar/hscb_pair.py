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
from itertools import accumulate
from pathlib import Path

from peer_ipc0 import calendar_events, identify_board, image_hashes, inspect_trace, read_json, run_native
from run_full_wave import AICORE_WALL, CNTNOTIFY_BIND, DEVICE_WALL, EXECUTIONS, REPO, STAGES, measure_swimlane


def capture_round(path, runtime):
    raw = read_json(path)
    platform = raw["metadata"].get("platform")
    field_format = runtime in ("percounter", "percounter_hscb") and "percounter_task_events" in raw
    if platform != "a6" and not (platform is None and field_format):
        raise ValueError(f"Expected an A6 archive: {path}")
    result = measure_swimlane(path, runtime=runtime, require_completion_events=False)
    events = calendar_events(raw)
    rows = events.get("records", [])
    records = [e for e in rows if e.get("task_id") in (3, 4)]
    # Keep the field build's original event names. An ordinary completion_issue does not identify its transport.
    hscb = [e for e in records if any(word in e["kind"].lower() for word in ("hscb", "scb_", "waitspr"))]
    satisfied = sorted({(e.get("group"), e.get("threshold")) for e in records
                        if e["kind"] == "hscb_wait_satisfied" and e["task_id"] == 4
                        and isinstance(e.get("group"), int) and e["group"] >= 0
                        and isinstance(e.get("threshold"), int) and e["threshold"] > 0})
    members = [s["members"] for s in result["stages"]]
    checked_waits = {(e.get("task_id"), e.get("group"), e.get("threshold")) for e in rows
                     if e.get("kind") == "hscb_wait_satisfied"}
    expected = {(task, 0, target) for task, target in enumerate(accumulate(members[:-1]), 1)}
    return {"runtime": runtime, "platform": platform, "members": members,
            "field_group0_thresholds_match": checked_waits == expected,
            "t4_waits": satisfied, "t3_t4_peer": inspect_trace(path, sources=(3,), target=4, diamond=False),
            "layout": result["placement_sha256"], "gaps_us": result["handoff_us"],
            "l2_wall_us": result["worker_wall_us"], "dropped": events.get("dropped"),
            "t3_t4_events": dict(Counter(f't{e["task_id"]}.{e["kind"]}' for e in records)),
            "t3_t4_hscb_events": dict(Counter(f't{e["task_id"]}.{e["kind"]}' for e in hscb)),
            "hscb_samples": [dict(e) for e in (hscb[:2] + hscb[-2:] if len(hscb) > 4 else hscb)]}


def wall_spans(rank, warmup, rounds):
    # This repository's parser can run as a standalone tool without installing the runtime.
    sys.path.insert(0, str(REPO / "simpler_setup/tools"))
    try:
        from strace_timing import group_invocations, parse_spans  # noqa: PLC0415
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
        samples.append((invocation, wall[0], device[0]))
    if len(samples) != warmup + rounds:
        raise ValueError(f"Expected {warmup + rounds} L0 timing pairs under {rank}, got {len(samples)}")
    return samples[warmup:]


def l0_samples(rank, warmup, rounds):
    return [
        {"inv": invocation.inv, "aicore_us": core.dur / 1000, "device_us": device.dur / 1000}
        for invocation, core, device in wall_spans(rank, warmup, rounds)
    ]


def validate_chain(bundle):
    spec = read_json(bundle / "case.json")
    runtime = spec["runtime"]
    if (spec.get("case") != "full_wave_mix_chain" or spec.get("platform") != "a6"
            or runtime not in ("percounter", "host_build_graph") or spec.get("device_count") != 1
            or spec["source"]["executions"] != EXECUTIONS
            or (bundle / "snapshot.txt").read_text().strip() != "analytical"):
        raise ValueError("Select the A6 54C+54V six-stage analytical bundle used by the native runner")
    for i, (blocks, roles) in enumerate(STAGES, 1):
        ref = bundle / "reference" / f"{i}.bin"
        if ref.stat().st_size != blocks * len(roles) * 16 * 8:
            raise ValueError(f"Missing full reference including padding: {ref}")
    return runtime


def compare(args, report, save):
    bundle = args.bundle.resolve(strict=True)
    runtime = validate_chain(bundle)
    runner = args.runner.resolve(strict=True)
    libraries = {"sram": args.sram.resolve(strict=True), "hscb": args.hscb.resolve(strict=True)}
    runtimes = {"sram": runtime, "hscb": args.hscb_runtime}
    images = {name: image_hashes(runner, bundle, lib, runtimes[name]) for name, lib in libraries.items()}
    if images["hscb"]["aicore_kernel.o"] == images["sram"]["aicore_kernel.o"]:
        raise ValueError("Both inputs resolve to the same AICore image. Select the two separately built calendars")
    report.update(board=identify_board(args.identify), images=images, runtimes=runtimes, runs=[])
    device = report["board"]["device"]
    save()
    # In each L2 job, reuse one worker for three consecutive replays. L0 runs have separate warmups.
    jobs = [(2, "sram"), (2, "hscb"), (0, "sram"), (0, "hscb"), (0, "hscb"), (0, "sram")]
    for i, (level, arm) in enumerate(jobs, 1):
        if i == 2:
            sram = report["runs"][0]
            captures = sram["captures"]
            report["route_checks"] = {
                "cntnotify_bind": sram["cntnotify_bind"],
                "ordered_peer_receive": any(c["t3_t4_peer"].get("ordered_ready_pairs", 0) for c in captures),
                "sram_events_complete": len(captures) == 3 and all(c["dropped"] == 0 for c in captures),
            }
            if not all(report["route_checks"].values()):
                report["status"] = "missing_l2" if len(captures) != 3 else "routes_unverified"
                return
        if i == 3:
            sram, hscb = report["runs"]
            captures = hscb["captures"] + sram["captures"]
            if len(captures) != 6:
                report["status"] = "missing_l2"
                return
            report["same_observed_l2_layout"] = len({c["layout"] for c in captures}) == 1
            report["route_checks"].update(
                same_layout=report["same_observed_l2_layout"],
                hscb_events_complete=all(c["dropped"] == 0 for c in hscb["captures"]),
                hscb_t4_wait=all(c["field_group0_thresholds_match"] if runtimes["hscb"].endswith("_hscb")
                                 else bool(c["t4_waits"]) for c in hscb["captures"]),
            )
            if not all(report["route_checks"].values()):
                report["status"] = "routes_unverified"
                return
        folder = args.output.resolve() / f"{i}-{arm}-L{level}"
        warmup, rounds = (0, 3) if level == 2 else (1, 5)
        run = {"arm": arm, "level": level, "directory": folder.name, "warmup": warmup, "rounds": rounds}
        report["runs"].append(run)
        save()
        run["result"] = run_native(runner, bundle, libraries[arm], runtimes[arm], device, folder,
                                   level=level, warmup=warmup, rounds=rounds)
        rank = folder / "rank0"
        if level == 2:
            run["captures"] = []
            for n in range(rounds):
                paths = list((rank / f"run{n}").glob("recording_*/execution_*/chip_swimlane_records.json"))
                if len(paths) != 1:
                    run.setdefault("missing_l2", []).append({"round": n, "capture_files": len(paths)})
                    save()
                    continue
                run["captures"].append(capture_round(paths[0], runtimes[arm]))
                save()
            if arm == "sram":
                binds = [pair for log in (rank / "host").glob("host.*.log")
                         for pair in CNTNOTIFY_BIND.findall(log.read_text(errors="replace"))]
                run["cntnotify_bind"] = bool(binds) and all(int(n) > 0 and int(n) == int(m) for n, m in binds)
        else:
            run["samples"] = l0_samples(rank, warmup, rounds)
        save()
    means = {}
    for arm in libraries:
        samples = [s for batch in report["runs"] if batch["arm"] == arm for s in batch.get("samples", [])]
        means[arm] = {key: statistics.mean(s[key] for s in samples) for key in ("aicore_us", "device_us")}
    report["l0_mean_us"] = means
    report["hscb_minus_sram_us"] = {k: means["hscb"][k] - means["sram"][k] for k in means["hscb"]}
    report["status"] = "completed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    archive = commands.add_parser("inspect", help="read an archived six-stage L2 trace without using a device")
    archive.add_argument("capture", type=Path)
    live = commands.add_parser("run", help="compare two prepared calendars after checking the two L2 routes")
    for name in ("identify", "runner", "bundle", "hscb", "sram"):
        live.add_argument("--" + name, required=True, type=Path)
    live.add_argument("--hscb-runtime", required=True,
                      choices=("percounter_hscb", "host_build_graph_hscb", "percounter", "host_build_graph"))
    for entry in (archive, live):
        entry.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"status": "running"}
    dest = args.output / "feedback.json"

    def save():
        temp = dest.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(dest)

    try:
        if args.action == "inspect":
            runtime = read_json(args.capture)["metadata"]["runtime"]
            report.update(capture=capture_round(args.capture, runtime), status="inspected")
        else:
            compare(args, report, save)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report.update(status="failed", error=str(exc))
    save()
    print(f"{report['status']}: {dest}")
    if "error" in report:
        print(report["error"], file=sys.stderr)
    return int(report["status"] not in ("completed", "inspected"))


if __name__ == "__main__":
    sys.exit(main())
