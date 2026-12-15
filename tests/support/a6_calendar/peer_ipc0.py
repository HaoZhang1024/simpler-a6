#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Run or inspect one A6 SRAM calendar diamond and match V-to-C return hints in its raw L2."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def calendar_events(raw):
    if "calendar_task_events" in raw:
        return raw["calendar_task_events"]
    if raw.get("metadata", {}).get("runtime") in ("percounter", "percounter_hscb"):
        return raw.get("percounter_task_events", {})
    return {}


def event_position(row):
    return tuple(row.get(field) for field in ("run_epoch", "task_id", "worker_id", "block_index"))


def counter_rechecks(rows, receive):
    rechecks = []
    for row in rows:
        if (
            row["kind"] == "peer_dmb_observed"
            and event_position(row) == event_position(receive)
            and row.get("token") == receive.get("token")
            and row["cycles"] >= receive["cycles"]
        ):
            sample = {"cycles": row["cycles"]}
            if type(row.get("ready_inputs")) is int and row["ready_inputs"] >= 0:
                sample["ready_inputs"] = row["ready_inputs"]
            if type(row.get("count")) is int and row["count"] >= 0:
                sample["raw_done_count"] = row["count"]
                if type(row.get("join_threshold")) is int and row["join_threshold"] > 0:
                    sample["raw_done_threshold"] = row["join_threshold"]
            if len(sample) > 1:
                rechecks.append(sample)
    return sorted(rechecks, key=lambda sample: sample["cycles"])


def _recheck_ready(samples, inputs):
    return any(
        s.get("ready_inputs", 0) >= inputs
        or ("raw_done_threshold" in s and s["raw_done_count"] >= s["raw_done_threshold"])
        for s in samples
    )


def inspect_trace(path, *, sources=(1, 2), target=3, diamond=True):
    raw = read_json(path)
    meta = raw.get("metadata", {})
    section = calendar_events(raw)
    rows = section.get("records", [])
    cores = meta.get("core_types", [])
    platform = meta.get("platform")
    report = {"file": path.name, "status": "trace_incomplete", "runtime": meta.get("runtime"), "platform": platform}
    if platform is not None and platform != "a6":
        return {**report, "status": "platform_mismatch"}
    if raw.get("chip_swimlane_level") != 2 or not isinstance(cores, list) or not rows or section.get("dropped") != 0:
        return report
    archived = meta.get("runtime") in ("percounter", "percounter_hscb") and "percounter_task_events" in raw
    model = meta.get("scheduler_model", "calendar" if archived else None)
    if model != "calendar" or section.get("unmatched_deferred_updates", 0) != 0:
        return report
    if any(not isinstance(r.get("run_epoch"), int) or not isinstance(r.get("cycles"), int)
           or not isinstance(r.get("worker_id"), int) or not 0 <= r["worker_id"] < len(cores) for r in rows):
        return report
    if any(type(row.get("block_index")) is not int for row in rows if _in_audit(row)):
        return report
    epochs = {r["run_epoch"] for r in rows}
    if len(epochs) != 1:
        return report
    branches = [r for r in rows if r.get("task_id") in sources and cores[r["worker_id"]] == "aiv"]
    join = [r for r in rows if r.get("task_id") == target and cores[r["worker_id"]] == "aic"]
    shape = {(r.get("task_id"), cores[r["worker_id"]]) for r in rows if r["kind"] == "kernel_end"}
    if diamond and shape != {(0, "aic"), (1, "aiv"), (2, "aiv"), (3, "aic")}:
        return report
    report.update(epoch=next(iter(epochs)), branch_events=dict(Counter(r["kind"] for r in branches)),
                  join_events=dict(Counter(r["kind"] for r in join)))
    pairs, _ = _peer_pairs(rows, branches, join, len(sources))
    pairs = [p for p in pairs if p["write_begin_cycles"] is not None]
    samples = []
    for pair in pairs[:4]:
        checks = pair["rechecks"]
        start = pair["write_begin_cycles"]
        samples.append({
            "from_task": pair["source_task"], "from_worker": pair["source_worker"],
            "to_task": target, "to_worker": pair["destination_worker"], "token": pair["token"],
            "write_begin": start, "issued": pair["published_cycles"], "observed_change": pair["mov_changed_cycles"],
            "ready_inputs": [s["ready_inputs"] for s in checks if "ready_inputs" in s],
            "raw_done_counts": [s["raw_done_count"] for s in checks if "raw_done_count" in s],
            "recheck_ready": pair["recheck_ready"],
            "completion_issue": [c for c in pair["completion_issue_cycles"] if c < start],
        })
    hints = any(r["kind"].startswith("peer_dmb_") for r in branches + join)
    report.update(status="matched_peer_change" if pairs else ("unpaired_events" if hints else "no_peer_events"),
                  paired_count=len(pairs), samples=samples,
                  ordered_ready_pairs=sum(p["credit_before_write_proven"] and p["recheck_ready"] for p in pairs))
    return report


AUDIT_EDGES = {
    "diamond": (("t1/t2->t3", (1, 2), 3, "aic"),),
    "six-stage": (("t3->t4", (3,), 4, "aic"), ("t1->t2", (1,), 2, "aiv")),
}


def _in_audit(row):
    kind = row.get("kind", "") if isinstance(row, dict) else ""
    return isinstance(kind, str) and (kind.startswith("peer_dmb_") or kind in ("completion_issue", "kernel_end"))


def _role(row, cores):
    worker = row["worker_id"]
    if 0 <= worker < len(cores):
        return cores[worker]
    role = str(row.get("role", "")).upper()
    if role in ("C", "AIC"):
        return "aic"
    if role in ("V", "V0", "V1", "AIV"):
        return "aiv"
    return None


def _transport(row):
    name = row.get("transport")
    return name if isinstance(name, str) and name else "unspecified"


def _peer_pairs(rows, branches, join, inputs):
    writes = [r for r in rows if r["kind"] == "peer_dmb_published"]
    changes = [r for r in rows if r["kind"] == "peer_dmb_mov_changed"]
    reasons = Counter()
    if not branches or not join:
        reasons["missing_edge_worker_evidence"] += 1
    samples = []
    for rx in (r for r in join if r["kind"] == "peer_dmb_mov_changed"):
        epoch, _, worker, block = event_position(rx)
        token = rx.get("token")
        if type(token) is not int or not 0 <= token < (1 << 32):
            reasons["missing_token"] += 1
            continue
        sends = [r for r in writes if (r["run_epoch"], r.get("token")) == (epoch, token)]
        if any(type(r.get("target_worker")) is not int for r in sends):
            reasons["ambiguous_target"] += 1
            continue
        matched = [r for r in sends if r["target_worker"] == worker]
        if len(matched) > 1 or sum(
            (r["run_epoch"], r["worker_id"], r.get("token")) == (epoch, worker, token) for r in changes
        ) > 1:
            reasons["duplicate_token_at_destination"] += 1
            continue
        if not matched or matched[0] not in branches:
            reasons["no_matching_source_and_target"] += 1
            continue
        tx = matched[0]
        if tx["worker_id"] == worker:
            reasons["same_worker"] += 1
            continue
        begins = [
            r["cycles"] for r in branches
            if r["kind"] == "peer_dmb_write_begin" and event_position(r) == event_position(tx)
            and (r.get("token"), r.get("target_worker")) == (token, worker)
        ]
        if len(begins) > 1:
            reasons["duplicate_write_begin"] += 1
            continue
        elif not begins:
            reasons["missing_write_begin"] += 1
        elif begins[0] > min(tx["cycles"], rx["cycles"]):
            reasons["inconsistent_write_begin"] += 1
            continue
        begin = begins[0] if begins else None
        credits = sorted(
            r["cycles"] for r in branches if r["kind"] == "completion_issue"
            and event_position(r) == event_position(tx) and r.get("contribution") == 1
        )
        rechecks = counter_rechecks(join, rx)
        if not rechecks:
            reasons["missing_same_target_recheck"] += 1
        samples.append({
            "epoch": epoch, "token": token, "source_task": tx["task_id"], "source_worker": tx["worker_id"],
            "source_block": tx["block_index"], "destination_task": rx["task_id"], "destination_worker": worker,
            "source_cluster": tx.get("cluster_index"), "destination_cluster": rx.get("cluster_index"),
            "destination_block": block, "transport": _transport(tx),
            "write_begin_cycles": begin, "published_cycles": tx["cycles"], "mov_changed_cycles": rx["cycles"],
            "completion_issue_cycles": credits, "rechecks": rechecks,
            "credit_before_write_proven": begin is not None and len(credits) == 1 and credits[0] < begin,
            "first_recheck_ready": _recheck_ready(rechecks[:1], inputs),
            "recheck_ready": _recheck_ready(rechecks, inputs),
        })
    return samples, reasons


def _edge_audit(rows, cores, name, sources, target, target_role):
    branches = [r for r in rows if r["task_id"] in sources and _role(r, cores) == "aiv"]
    join = [r for r in rows if r["task_id"] == target and _role(r, cores) == target_role]
    samples, reasons = _peer_pairs(rows, branches, join, len(sources))

    branch_events = Counter(r["kind"] for r in branches if r["kind"].startswith("peer_dmb_"))
    target_events = Counter(r["kind"] for r in join if r["kind"].startswith("peer_dmb_"))
    rechecked = sum(bool(sample["rechecks"]) for sample in samples)
    if (branch_events or target_events) and not target_events["peer_dmb_mov_changed"]:
        reasons["no_changed_token_for_destination"] += 1
    return {
        "edge": name, "direction": f"aiv->{target_role}", "matched_publications": len(samples),
        "same_target_rechecks": rechecked,
        "ready_rechecks": sum(sample["recheck_ready"] for sample in samples),
        "credit_ordered_rechecks": sum(bool(s["rechecks"]) and s["credit_before_write_proven"] for s in samples),
        "source_peer_events": dict(branch_events), "destination_peer_events": dict(target_events),
        "batch_issue_transports": dict(Counter(
            _transport(r) for r in branches if r["kind"] == "peer_dmb_batch_issued"
        )),
        "limitations": dict(reasons), "samples": samples[:4],
    }


def _audit_events(raw, meta):
    if "traceEvents" in raw:
        # Only structured scheduler records carry identity and device cycles. Display spans
        # may omit starts, or repeat a marker, and their timestamps cannot replace cycles.
        rows = [
            event["args"] for event in (raw["traceEvents"] or [])
            if isinstance(event, dict) and event.get("ph") in ("i", "I") and _in_audit(event.get("args"))
        ]
        return rows, meta.get("calendar_task_events_dropped", meta.get("dropped")), 0
    section = calendar_events(raw)
    if not isinstance(section, dict):
        return [], None, 0
    rows = [r for r in (section.get("records") or []) if _in_audit(r)]
    return rows, section.get("dropped"), section.get("unmatched_deferred_updates", 0)


def audit_trace(path, *, case="diamond", raw=None):
    raw = read_json(path) if raw is None else raw
    if not isinstance(raw, dict) or not isinstance(raw.get("metadata", {}), dict):
        return {"file": path.name, "status": "insufficient", "reason": "expected a scheduler capture object"}
    meta = raw.get("metadata", {})
    perfetto = "traceEvents" in raw
    rows, dropped, unmatched = _audit_events(raw, meta)
    report = {
        "file": path.name, "format": "perfetto" if perfetto else "raw",
        "runtime": meta.get("runtime"), "platform": meta.get("platform"),
        "dropped": dropped if type(dropped) is int and dropped >= 0 else None,
        "status": "insufficient", "evidence_scope": "observational",
    }
    if meta.get("scheduler_model") not in (None, "calendar"):
        return {**report, "reason": "capture identifies a different scheduler"}
    if not rows or (not perfetto and raw.get("chip_swimlane_level") != 2):
        return {**report, "reason": "L2 structured scheduler events are absent"}
    if any(
        any(type(value) is not int or value < 0 for value in event_position(row))
        or type(row.get("cycles")) is not int or row["cycles"] <= 0
        for row in rows
    ):
        return {**report, "reason": "scheduler records lack epoch, task, worker, block or device cycles"}
    epochs = sorted({row["run_epoch"] for row in rows})
    report["epochs"] = epochs
    if len(epochs) != 1:
        return {**report, "status": "mixed_epochs"}
    if report["dropped"] or unmatched:
        return {**report, "status": "dropped_events"}
    cores = meta.get("core_types") or []
    if any(_role(r, cores) not in ("aic", "aiv") for r in rows if r["kind"].startswith("peer_dmb_")):
        return {**report, "reason": "scheduler records lack worker roles"}
    complete_raw = not perfetto and report["dropped"] == 0
    if complete_raw:
        report["evidence_scope"] = "raw_l2"
    edges = [_edge_audit(rows, cores, *edge) for edge in AUDIT_EDGES[case]]
    for edge in edges:
        edge["a6_credit_ordered_rechecks"] = (
            edge["credit_ordered_rechecks"] if complete_raw and report["platform"] == "a6" else 0
        )
    report["edges"] = edges
    if any(edge["same_target_rechecks"] for edge in edges):
        report["status"] = "observed_peer_handoff"
    elif any(edge["source_peer_events"] or edge["destination_peer_events"] for edge in edges):
        report["status"] = "inconclusive_peer_events"
    elif complete_raw and not any("missing_edge_worker_evidence" in edge["limitations"] for edge in edges):
        report["status"] = "no_peer_events_in_capture"
    else:
        report["reason"] = "no structured peer events with known capture completeness"
    return report


def audit_archive(path, *, case):
    if path.is_file():
        return [audit_trace(path, case=case)]
    traces = []
    for file in sorted(path.rglob("*.json")):
        try:
            raw = read_json(file)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            traces.append({"file": file.relative_to(path).as_posix(), "status": "insufficient", "reason": str(exc)})
            continue
        if isinstance(raw, dict) and ("chip_swimlane_level" in raw or "traceEvents" in raw):
            report = audit_trace(file, case=case, raw=raw)
            report["file"] = file.relative_to(path).as_posix()
            traces.append(report)
    if not traces:
        raise ValueError("No raw or Perfetto JSON captures in the selected directory")
    return traces


def collect(folder):
    files = [folder] if folder.is_file() else sorted(folder.rglob("chip_swimlane_records*.json"))
    if not files:
        raise ValueError("No raw chip_swimlane_records*.json under the selected path")
    out = []
    for file in files:
        result = inspect_trace(file)
        result["file"] = file.name if folder.is_file() else str(file.relative_to(folder))
        out.append(result)
    return out


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def identify_board(identify):
    device = os.environ.get("TASK_DEVICE", "")
    if not device.isascii() or not device.isdecimal():
        raise ValueError("Run inside a single-device allocation with TASK_DEVICE")
    board = subprocess.run([identify.resolve(strict=True), device, "--identify"], capture_output=True,
                           text=True, timeout=30, check=False)
    if board.returncode:
        raise ValueError(f"A6 identification failed: {board.stderr.strip()}")
    identity = json.loads(board.stdout)
    if (identity.get("passed") is not True or identity.get("device") != int(device)
            or not identity["soc"].startswith("Ascend960")):
        raise ValueError("Expected the allocated Ascend960")
    return identity


def _runtime_directory(libs, runtime):
    # The field build can put a host_build_graph image in host_build_graph-hscb.
    # Accept that exact directory as well as the original onboard library root.
    return libs if (libs / "libhost_runtime.so").is_file() else libs / runtime


def image_hashes(runner, bundle, libs, runtime):
    names = ("libhost_runtime.so", "libaicpu_kernel.so", "aicore_kernel.o")
    directory = _runtime_directory(libs, runtime)
    images = [runner, bundle / "callable.bin", *(directory / n for n in names),
              directory.parent.parent / "dispatcher/libsimpler_aicpu_dispatcher.so"]
    return {f.name: fingerprint(f) for f in images}


@contextmanager
def _runner_libraries(libs, runtime, output):
    directory = _runtime_directory(libs, runtime)
    if directory.name == runtime:
        yield directory.parent
        return
    # The existing native runner looks up <onboard>/<runtime> and <onboard>/../dispatcher.
    # Give it those names for this invocation, leaving the field installation in place.
    with tempfile.TemporaryDirectory(prefix="runner-libs-", dir=output) as tmp:
        base = Path(tmp)
        onboard = base / "onboard"
        onboard.mkdir()
        (onboard / runtime).symlink_to(directory.resolve(strict=True), target_is_directory=True)
        (base / "dispatcher").symlink_to((directory.parent.parent / "dispatcher").resolve(strict=True),
                                        target_is_directory=True)
        yield onboard


def run_native(runner, bundle, libs, runtime, device, folder, *, level, warmup, rounds, pgo="online"):
    rank = folder / "rank0"
    logs = rank / "ascend"
    logs.mkdir(parents=True)
    env = {**os.environ, "ASCEND_PROCESS_LOG_PATH": str(logs), "SIMPLER_DEVICE_STRACE_ENABLE": "1",
           "DSV41_RECORD_PATH": str(rank / "submissions.bin"), "DSV41_ORIGINAL_ORCH": str(bundle / "orchestration.so")}
    with _runner_libraries(libs, runtime, folder) as root, (folder / "console.log").open("w", encoding="utf-8") as log:
        command = [runner, bundle, root, str(device), "0", folder / "rootinfo", rank, str(level), str(warmup),
                   str(rounds), f"--runtime={runtime}"]
        if pgo == "disabled":
            command.append("--disable-pgo")
        elif pgo == "ideal":
            command.append("--ideal-replay")
        elif pgo != "online":
            raise ValueError(f"Unknown PGO setting {pgo!r}")
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
    verdict = read_json(rank / "result.json")
    console = (folder / "console.log").read_text(errors="replace").splitlines()
    expected = [f"run={i} scheduler_mode=5 profiling={level} warmup={int(i < warmup)}"
                for i in range(warmup + rounds)]
    if (verdict.get("passed") is not True or verdict.get("numerical_validation") is not True
            or verdict.get("device") != int(device) or verdict.get("runtime") != runtime
            or [line.strip() for line in console if line.strip().startswith("run=")] != expected):
        raise ValueError("Missing passing numerical check or calendar mode 5")
    return verdict


def run(args, feedback):
    board = identify_board(args.identify)
    feedback["board"] = board
    bundle = args.bundle.resolve(strict=True)
    case = read_json(bundle / "case.json")
    if "diamond" not in str(case.get("case", "")).lower() or case.get("device_count", 1) != 1:
        raise ValueError("Select the original single-device diamond bundle")
    if (bundle / "snapshot.txt").read_text().strip() != "analytical" or not (bundle / "reference").is_dir():
        raise ValueError("Expected an analytical snapshot and its reference outputs")
    libs = args.libraries.resolve(strict=True)
    runner = args.runner.resolve(strict=True)
    feedback.update(case=case["case"], variant=case.get("variant"), runtime=args.runtime,
                    images=image_hashes(runner, bundle, libs, args.runtime))
    folder = args.output.resolve()
    feedback["runner_result"] = run_native(runner, bundle, libs, args.runtime, board["device"], folder,
                                           level=2, warmup=0, rounds=1)
    return collect(folder / "rank0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    old = sub.add_parser("inspect", help="read a single archived diamond L2 run or trace")
    old.add_argument("capture", type=Path)
    audit = sub.add_parser("audit", help="read archived raw L2 or Perfetto scheduler records without using a device")
    audit.add_argument("capture", type=Path)
    audit.add_argument("--case", choices=AUDIT_EDGES, default="diamond")
    live = sub.add_parser("run", help="one L2 run with the field-built SRAM runtime and the original bundle")
    for name in ("identify", "runner", "bundle", "libraries"):
        live.add_argument("--" + name, required=True, type=Path)
    live.add_argument("--runtime", choices=("percounter", "host_build_graph"), required=True)
    for entry in (old, audit, live):
        entry.add_argument("--output", required=True, type=Path, help="new directory for feedback.json")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    feedback = {"action": args.action}
    try:
        if args.action == "audit":
            feedback.update(case=args.case, traces=audit_archive(args.capture, case=args.case))
        else:
            feedback["traces"] = run(args, feedback) if args.action == "run" else collect(args.capture)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        feedback["error"] = str(exc)
    payload = json.dumps(feedback, indent=2, ensure_ascii=False)
    (args.output / "feedback.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return int("error" in feedback)


if __name__ == "__main__":
    sys.exit(main())
