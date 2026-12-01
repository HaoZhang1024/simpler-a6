#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Prepare and run the three A6 counter investigations. Keep each attempt and a small feedback file."""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
GM_REPO = "https://github.com/mihudaner/simpler-a6.git"
GM_LDDEV = "2f3053ca09bbaa46bd92ca1ffd00f6af5c676293"
REUSABLE_RESULTS = {
    "gm": "summary.json",
    "gm_source": "source/.git/HEAD",
    "gm_build": "bundle/prepared.json",
    "gm_live": "capture/summary.json",
    "probe_build": "bin/cntnotify_probe",
    "board": "device.json",
    "inc": "probe.json",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def feedback(batch, state):
    path = batch / "feedback.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def completed(batch, state, key, result=None):
    entry = state["steps"].get(key, {})
    if entry.get("status") != "ok":
        return False
    directory = batch / entry["directory"]
    return directory.is_dir() and (result is None or (directory / result).is_file())


def execute(batch, state, key, make_command, *, result=None, summarize=None, stdout_json=False):
    """A successful step may be reused in this batch; retries always get a fresh directory."""
    steps = state["steps"]
    if completed(batch, state, key, result):
        print(f"{key}: reuse {steps[key]['directory']}", flush=True)
        return True
    run = Path(tempfile.mkdtemp(prefix=f"{key}-", dir=batch))
    entry = {"status": "running", "directory": run.name, "log": f"{run.name}/console.log"}
    steps[key] = entry
    feedback(batch, state)
    print(f"{key}: {run.name}/console.log", flush=True)
    try:
        with (run / "console.log").open("w", encoding="utf-8") as console:
            subprocess.run(make_command(run), cwd=REPO, stdout=console, stderr=subprocess.STDOUT, check=True)
        if stdout_json:
            # The ACL loader can print informational text in the same process.
            with (run / "console.log").open(encoding="utf-8", errors="replace") as log:
                rows = [json.loads(line) for line in log if line.startswith('{"passed":')]
            if len(rows) != 1 or rows[0].get("passed") is not True:
                raise ValueError("Expected one successful JSON record from the device check")
            (run / result).write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
        if result:
            artifact = run / result
            if not artifact.is_file():
                raise ValueError(f"Missing expected result: {result}")
            entry["result"] = f"{run.name}/{result}"
            if summarize:
                entry["values"] = summarize(read_json(artifact))
        entry["status"] = "ok"
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError, TypeError) as exc:
        entry.update(status="failed", error=str(exc))
        with (run / "console.log").open("rb") as log:
            length = log.seek(0, os.SEEK_END)
            log.seek(max(0, length - 2048))
            entry["log_tail"] = log.read().decode(errors="replace").splitlines()[-6:]
        print(f"{key}: {exc}; inspect {entry['log']}", file=sys.stderr)
    feedback(batch, state)
    return entry["status"] == "ok"


def gm_values(report):
    trace = report["representative_trace"]
    return {"source": report["evidence"], "L0_L2_means_us": report["averages_us"],
            "run9_worker_us": trace["worker_wall_us"], "run9_gaps_us": trace["handoff_us"]}


def register_hscb(state, references):
    """Record a pointer to the existing field evidence. No probing or upload."""
    evidence = list(state["hscb"].get("evidence", []))
    for value in references:
        if value.startswith(("https://", "http://")):
            item = {"reference": value}
        else:
            path = Path(value).resolve(strict=True)
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            item = {"reference": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}
        if item not in evidence:
            evidence.append(item)
    state["hscb"] = {"status": "received_pending_review", "evidence": evidence}


def chain_values(report):
    capture = report["L2"]["captures"][0]
    return {"bind_slots": report["L0"]["cntnotify_bind_slots"], "L0": report["L0"]["timing"],
            "executions": capture["executions"], "handoff_us": capture["handoff_us"],
            "t3_to_t4": capture["t3_to_t4"]}


def live_gm_values(report):
    traces = report["L2"]["worker_traces"]
    return {
        "source": report["evidence"],
        "version": report["runtime_commit"],
        "callable": report["callable_sha256"],
        "L0_aicore_us": report["L0"]["aicore_us_mean"],
        "L0_device_us": report["L0"]["device_us_mean"],
        "L2_t3_to_t4_us": {key: value["handoff_us"]["t3->t4"] for key, value in traces.items()},
    }


def swa_values(report):
    l0, l2 = report["L0"], report["L2"]
    return {"references": l0["validated_references"], "bind_slots": l0["cntnotify_slots"],
            "L0_aicore_us": l0["aicore_mean_us"], "L0_device_us": l0["device_mean_us"],
            "L2_executions": l2["executions"], "L2_worker_us": l2["worker_wall_us"]}


def reusable_values(key, result, device):
    """Validate the independent observation before marking it successful in a new batch."""
    if key in ("gm_source", "probe_build"):
        return None
    report = read_json(result)
    if key == "gm":
        if report["evidence"] != "historical_reported_averages":
            raise ValueError("expected the historical GM report")
        return gm_values(report)
    if key == "gm_build":
        if report["variant"] != "lddev" or report["runtime_commit"] != GM_LDDEV:
            raise ValueError("expected the pinned ld_dev GM package")
        return None
    if report["device"] != device:
        raise ValueError("recorded device differs")
    if key == "gm_live":
        if report["evidence"] != "new_device_run" or report["variant"] != "lddev" or report["runtime_commit"] != GM_LDDEV:
            raise ValueError("expected a fresh result from the pinned ld_dev GM runtime")
        return live_gm_values(report)
    if report["passed"] is not True:
        raise ValueError("device check did not pass")
    if key == "board" and not (report["soc"].startswith("Ascend960") and report["aic"] == report["aiv"] == 54):
        raise ValueError("board does not report 54C+54V Ascend960")
    if key == "inc" and (report["inc_offset"] != 0x20 or report["readings"] != [[0, 1, 2], [0, 1, 2]]):
        raise ValueError("INC did not report two complete 0,1,2 sequences")
    return report


def reusable_attempt(batch, source, source_revision, entry, key, device):
    if entry.get("status") != "ok":
        return None
    previous = entry.get("reused_from", {})
    origin_batch = (source / previous.get("batch", ".")).resolve()
    try:
        directory = (source / entry["directory"]).resolve(strict=True)
        result = (directory / REUSABLE_RESULTS[key]).resolve(strict=True)
        if directory.parent != origin_batch or not result.is_relative_to(directory) or not result.is_file():
            return None
        values = reusable_values(key, result, device)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    imported = {
        "status": "ok",
        "directory": os.path.relpath(directory, batch),
        "log": os.path.relpath(directory / "console.log", batch),
        "result": os.path.relpath(result, batch),
        "reused_from": {
            "batch": os.path.relpath(origin_batch, batch),
            "revision": previous.get("revision", source_revision),
        },
    }
    if values is not None:
        imported["values"] = values
    return imported


def resume_batch(batch, source, revision, pto_pin, selected_device):
    if not source.is_dir() or source == batch or batch.is_relative_to(source) or source.is_relative_to(batch):
        raise ValueError("--resume-from requires a separate existing batch directory")
    payload = (source / "feedback.json").read_bytes()
    old = json.loads(payload)
    old_revision = old["revision"]
    if not isinstance(old_revision, str) or len(old_revision) != 40 or any(c not in "0123456789abcdef" for c in old_revision):
        raise ValueError("source feedback does not contain a full Git revision")
    ancestor = subprocess.run(["git", "-C", REPO, "merge-base", "--is-ancestor", old_revision, revision], check=False)
    if ancestor.returncode != 0:
        raise ValueError("the source batch revision must be an ancestor of the current checkout")
    host = socket.gethostname()
    old_device = old.get("device")
    same_host = old.get("device_host") == host
    same_device = same_host and type(old_device) is int and (selected_device is None or selected_device == old_device)
    probe_unchanged = old.get("pto_isa_pin") == pto_pin and subprocess.run(
        ["git", "-C", REPO, "diff", "--quiet", old_revision, revision, "--", str((HERE / "cnt_probe").relative_to(REPO)), "pto_isa.pin"],
        check=False,
    ).returncode == 0
    allowed = {"gm"}
    if same_host:
        allowed.update(("gm_source", "gm_build"))
        if probe_unchanged:
            allowed.add("probe_build")
    if same_device:
        allowed.update(("gm_live", "board"))
        if probe_unchanged:
            allowed.add("inc")

    steps = {}
    for key in REUSABLE_RESULTS:
        if key in allowed:
            entry = reusable_attempt(batch, source, old_revision, old["steps"].get(key, {}), key, old_device)
            if entry is not None:
                steps[key] = entry
    state = {
        "revision": revision,
        "pto_isa_pin": pto_pin,
        "steps": steps,
        "fresh_gm": old.get("fresh_gm", True),
        "hscb": old.get("hscb", {"status": "awaiting_yellow_return"}),
        "resume": {
            "source_batch": os.path.relpath(source, batch),
            "source_revision": old_revision,
            "source_feedback_sha256": hashlib.sha256(payload).hexdigest(),
            "reused": list(steps),
        },
    }
    if same_device:
        state.update(device=old_device, device_host=host)
    checkout = old.get("gm_checkout")
    if same_host and checkout and Path(checkout).is_dir():
        state["gm_checkout"] = checkout
    return state


def dispatch(args, state):
    batch = args.output
    run = partial(execute, batch, state)
    py = sys.executable

    def probe_build():
        return run("probe_build", lambda d: ["bash", HERE / "cnt_probe/build.sh", REPO / "build/pto-isa", d / "bin"],
                   result="bin/cntnotify_probe")

    def done(key):
        return completed(batch, state, key, REUSABLE_RESULTS[key])

    def inc():
        if done("inc"):
            return True
        probe = batch / state["steps"]["probe_build"]["directory"] / "bin/cntnotify_probe"
        return run("inc", lambda _: [probe, str(args.device)], result="probe.json", summarize=dict, stdout_json=True)

    if args.probe:
        return done("inc") or (probe_build() and inc())
    gm_ok = run("gm", lambda d: ["bash", HERE / "gm/run.sh", "reported", d], result="summary.json", summarize=gm_values)
    fresh_gm = state["fresh_gm"]
    gm_live_done = done("gm_live")
    gm_built = True
    if fresh_gm and not gm_live_done and not done("gm_build"):
        gm_source = state.get("gm_checkout")
        if not gm_source:
            # Fetch the measured revision into a dedicated checkout. Never switch the operator's working branch.
            source_ok = run("gm_source", lambda d: [
                "bash", "-ec", 'git init -q "$1"; GIT_TERMINAL_PROMPT=0 git -C "$1" fetch -q --depth=1 "$2" "$3"; '
                'git -C "$1" checkout -q --detach FETCH_HEAD',
                "fetch-007", d / "source", GM_REPO, GM_LDDEV,
            ], result="source/.git/HEAD")
            if source_ok:
                gm_source = batch / state["steps"]["gm_source"]["directory"] / "source"
        gm_built = bool(gm_source) and run("gm_build", lambda d: [
            "bash", HERE / "gm/run.sh", "prepare", "lddev", d / "bundle", gm_source
        ], result="bundle/prepared.json")
    artifacts = REPO / "build/lib/a6/onboard/host_build_graph"
    if not all((artifacts / f).is_file() for f in ("libhost_runtime.so", "aicore_kernel.o", "libaicpu_kernel.so")):
        state["steps"].pop("runtime", None)
    built = run("runtime", lambda _: ["bash", HERE / "build_a6.sh"])
    probe_built = (done("board") and done("inc")) or probe_build()
    swa_built = built and run("swa_build", lambda d: [
        py, HERE / "swa/prepare.py", "--pto-isa", REPO / "build/pto-isa", "--build-dir", d / "bundle"
    ], result="bundle/build.json")
    if args.action == "prepare":
        return all((gm_ok, gm_built, built, swa_built, probe_built))

    if not probe_built:
        return False
    if not done("board"):
        probe = batch / state["steps"]["probe_build"]["directory"] / "bin/cntnotify_probe"
        if not run("board", lambda _: [probe, str(args.device), "--identify"],
                   result="device.json", summarize=dict, stdout_json=True):
            return False
    gm_live_ok = True
    if fresh_gm and gm_built and not gm_live_done:
        prepared = batch / state["steps"]["gm_build"]["directory"] / "bundle"
        gm_live_ok = run("gm_live", lambda d: [
            "bash", HERE / "gm/run.sh", "collect", str(args.device), prepared, d / "capture"
        ], result="capture/summary.json", summarize=live_gm_values)
    inc_ok = inc()
    chain_ok = inc_ok and built and run("chain", lambda d: [
        "bash", HERE / "run_full_wave.sh", str(args.device), d / "capture"
    ], result="capture/summary.json", summarize=chain_values)
    if chain_ok and swa_built:
        bundle = batch / state["steps"]["swa_build"]["directory"] / "bundle"
        swa_ok = run("swa", lambda d: [
            "bash", HERE / "swa/run.sh", str(args.device), bundle, d / "capture"
        ], result="capture/summary.json", summarize=swa_values)
    else:
        swa_ok = False
    return all((gm_ok, gm_built, gm_live_ok, chain_ok, swa_ok))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "hscb"))
    parser.add_argument("output", type=Path, help="Batch directory, reuse the same path when resuming")
    parser.add_argument("--device", type=int)
    parser.add_argument("--resume-from", type=Path, help="Import completed independent evidence into a new batch")
    parser.add_argument("--result", action="append", default=[], help="Existing HSCB report, trace file, or internal link")
    gm_option = parser.add_mutually_exclusive_group()
    gm_option.add_argument("--gm-checkout", type=Path, help="Reuse a local 007 source checkout")
    gm_option.add_argument("--gm-archive-only", action="store_true", help="Use the reported GM evidence without a fresh run")
    parser.add_argument("--probe", action="store_true", help="Run only the isolated CntNotify control on device")
    args = parser.parse_args()
    if (args.action == "hscb") != bool(args.result):
        parser.error("Use hscb with one or more --result references")
    if args.action == "hscb" and (args.gm_checkout or args.gm_archive_only or args.resume_from):
        parser.error("GM options and --resume-from apply to prepare or run")
    if args.action == "run":
        if args.device is None or args.device < 0 or os.getenv("TASK_DEVICE", str(args.device)) != str(args.device):
            parser.error("run requires the allocated logical A6 --device")
    elif args.device is not None or args.probe:
        parser.error("--device and --probe apply to run")
    args.output = args.output.resolve()
    if args.resume_from:
        args.resume_from = args.resume_from.resolve()
        if (args.output == args.resume_from or args.output.is_relative_to(args.resume_from)
                or args.resume_from.is_relative_to(args.output)):
            parser.error("--resume-from requires a batch directory separate from the source")
    args.output.mkdir(parents=True, exist_ok=True)
    revision = subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()
    state_file = args.output / "feedback.json"
    import fcntl  # noqa: PLC0415 -- yellow runs on Linux

    with (args.output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pto_pin = (REPO / "pto_isa.pin").read_text().strip()
        if state_file.is_file():
            state = read_json(state_file)
            if args.resume_from:
                source = state.get("resume", {}).get("source_batch")
                if source is None or (args.output / source).resolve() != args.resume_from:
                    parser.error("--resume-from requires a new batch or the same source recorded in this batch")
        elif args.resume_from:
            try:
                state = resume_batch(args.output, args.resume_from, revision, pto_pin, args.device)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                parser.error(f"Cannot resume {args.resume_from}: {exc}")
            reused = ", ".join(state["resume"]["reused"]) or "none"
            print(f"Imported completed evidence: {reused}", flush=True)
        else:
            state = {"revision": revision, "pto_isa_pin": pto_pin, "steps": {}}
        if state["revision"] != revision:
            parser.error("Use a new batch directory with --resume-from OLD_BATCH after changing the Simpler revision")
        if args.device is not None and state.get("device", args.device) != args.device:
            parser.error("Use a new batch directory for a different A6 device")
        state.setdefault("hscb", {"status": "awaiting_yellow_return"})
        if args.action == "hscb":
            try:
                register_hscb(state, args.result)
            except OSError as exc:
                parser.error(f"Cannot record the supplied HSCB reference: {exc}")
            feedback(args.output, state)
            print(f"Recorded existing HSCB evidence in {state_file}")
            return 0
        if args.device is not None:
            if state.get("device_host", socket.gethostname()) != socket.gethostname():
                parser.error("Use a new batch directory on a different device host")
            state["device_host"] = socket.gethostname()
            state["device"] = args.device
        if args.gm_archive_only:
            state["fresh_gm"] = False
        else:
            state.setdefault("fresh_gm", True)
        if args.gm_checkout:
            source = args.gm_checkout.resolve()
            if not source.is_dir():
                parser.error("--gm-checkout must be a local copy of the 007 source")
            if state.get("gm_checkout", str(source)) != str(source):
                parser.error("Use a new batch directory for a different 007 checkout")
            state["gm_checkout"] = str(source)
            state["fresh_gm"] = True
        feedback(args.output, state)
        success = dispatch(args, state)
    print(f"Feedback: {state_file}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
