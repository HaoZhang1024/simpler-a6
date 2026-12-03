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
GM_BACKENDS = ("gm-lddev", "gm-atomic")
REUSABLE_RESULTS = {
    "gm": "summary.json",
    "gm_live": "capture/summary.json",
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


def execute(batch, state, key, make_command, *, venv, result=None, summarize=None, stdout_json=False):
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
            subprocess.run(make_command(run), cwd=REPO, stdout=console, stderr=subprocess.STDOUT, check=True,
                           env={**os.environ, "VIRTUAL_ENV": str(venv)})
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
    return {"source": "prior_reported_measurements", "L0_L2_means_us": report["averages_us"],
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
    return {"bind_slots": report["L0"]["counter_bind_slots"], "L0": report["L0"]["timing"],
            "executions": capture["executions"], "handoff_us": capture["handoff_us"],
            "t3_to_t4": capture["t3_to_t4"], "placement_sha256": capture["placement_sha256"]}


def live_gm_values(report):
    traces = report["L2"]["worker_traces"]
    return {
        "source": "prior_device_measurement",
        "version": report["runtime_commit"],
        "callable": report["callable_sha256"],
        "L0_aicore_us": report["L0"]["aicore_us_mean"],
        "L0_device_us": report["L0"]["device_us_mean"],
        "L2_t3_to_t4_us": {key: value["handoff_us"]["t3->t4"] for key, value in traces.items()},
    }


def current_gm_values(report, baseline):
    gm = report["L0"]
    cnt = baseline["L0"]
    for field in ("device", "callable_sha256"):
        if gm[field] != cnt[field]:
            raise ValueError(f"current GM and CntNotify differ on {field}")
    for field in ("runtime_source_sha256", "pto_isa_pin"):
        if gm["provenance"][field] != cnt["provenance"][field]:
            raise ValueError(f"current GM and CntNotify differ on {field}")
    values = chain_values(report)
    values["backend"] = gm["provenance"]["backend"]
    values["source"] = "current_checkout"
    values["version"] = gm["provenance"]["revision"]
    values["cntnotify_version"] = cnt["provenance"]["revision"]
    values["callable_sha256"] = gm["callable_sha256"]
    values["cntnotify_aicore_us"] = cnt["timing"]["aicore_us"]["mean"]
    values["gm_minus_cntnotify_aicore_us"] = gm["timing"]["aicore_us"]["mean"] - values["cntnotify_aicore_us"]
    cnt_capture = baseline["L2"]["captures"][0]
    values["cntnotify_l2_placement_sha256"] = cnt_capture["placement_sha256"]
    values["same_l2_placement"] = values["placement_sha256"] == cnt_capture["placement_sha256"]
    values["comparison_scope"] = "same_observed_l2_placement" if values["same_l2_placement"] else "unpaired_placement"
    return values


def swa_values(report):
    l0, l2 = report["L0"], report["L2"]
    return {"references": l0["validated_references"], "bind_slots": l0["cntnotify_slots"],
            "L0_aicore_us": l0["aicore_mean_us"], "L0_device_us": l0["device_mean_us"],
            "L2_executions": l2["executions"], "L2_worker_us": l2["worker_wall_us"]}


def reusable_values(key, result, device):
    """Validate the independent observation before marking it successful in a new batch."""
    report = read_json(result)
    if key == "gm":
        if report["evidence"] != "historical_reported_averages":
            raise ValueError("expected the historical GM report")
        return gm_values(report)
    if report["device"] != device:
        raise ValueError("recorded device differs")
    if key == "gm_live":
        if report["evidence"] != "new_device_run" or report["variant"] != "lddev":
            raise ValueError("expected the prior ld_dev GM result")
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
    if (not isinstance(old_revision, str) or len(old_revision) != 40
            or any(c not in "0123456789abcdef" for c in old_revision)):
        raise ValueError("source feedback does not contain a full Git revision")
    ancestor = subprocess.run(["git", "-C", REPO, "merge-base", "--is-ancestor", old_revision, revision], check=False)
    if ancestor.returncode != 0:
        raise ValueError("the source batch revision must be an ancestor of the current checkout")
    host = socket.gethostname()
    old_device = old.get("device")
    same_host = old.get("device_host") == host
    same_device = same_host and type(old_device) is int and (selected_device is None or selected_device == old_device)
    probe_unchanged = old.get("pto_isa_pin") == pto_pin and subprocess.run(
        ["git", "-C", REPO, "diff", "--quiet", old_revision, revision, "--",
         str((HERE / "cnt_probe").relative_to(REPO)), "pto_isa.pin"],
        check=False,
    ).returncode == 0
    allowed = {"gm"}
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
    return state


def dispatch(args, state):
    batch = args.output
    venv = Path(os.environ.get("VIRTUAL_ENV") or (sys.prefix if sys.prefix != sys.base_prefix else REPO / ".venv"))
    run = partial(execute, batch, state, venv=venv)
    py = venv / "bin/python"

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
    artifacts = REPO / "build/lib/a6/onboard/host_build_graph"
    if not (REPO / "build/a6-runtime.json").is_file() or not all(
        (artifacts / f).is_file() for f in ("libhost_runtime.so", "aicore_kernel.o", "libaicpu_kernel.so")
    ):
        state["steps"].pop("runtime", None)
    built = run("runtime", lambda _: ["bash", HERE / "build_a6.sh"])
    comparison = state.get("gm_comparison")
    gm_built = True
    if comparison:
        manifest = REPO / "build/a6-comparison" / comparison / "a6-runtime.json"
        if not manifest.is_file():
            state["steps"].pop("gm_compare_build", None)
        gm_built = built and run("gm_compare_build", lambda _: [
            "bash", HERE / "gm/run.sh", "prepare", comparison
        ])
    probe_built = (done("board") and done("inc")) or probe_build()
    swa_built = built and run("swa_build", lambda d: [
        py, HERE / "swa/prepare.py", "--pto-isa", REPO / "build/pto-isa", "--build-dir", d / "bundle"
    ], result="bundle/build.json")
    if args.action == "prepare":
        return all((gm_built, built, swa_built, probe_built))

    if not probe_built:
        return False
    if not done("board"):
        probe = batch / state["steps"]["probe_build"]["directory"] / "bin/cntnotify_probe"
        if not run("board", lambda _: [probe, str(args.device), "--identify"],
                   result="device.json", summarize=dict, stdout_json=True):
            return False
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
    gm_ok = not comparison
    if comparison and gm_built and chain_ok:
        baseline_dir = batch / state["steps"]["chain"]["directory"]
        baseline = read_json(baseline_dir / "capture/summary.json")
        gm_ok = run("gm_compare", lambda d: [
            "bash", HERE / "gm/run.sh", "collect", comparison, str(args.device), d / "capture"
        ], result="capture/summary.json", summarize=lambda report: current_gm_values(report, baseline))
    return all((gm_ok, chain_ok, swa_ok))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "hscb"))
    parser.add_argument("output", type=Path, help="Batch directory, reuse the same path when resuming")
    parser.add_argument("--device", type=int)
    parser.add_argument("--resume-from", type=Path, help="Import completed independent evidence into a new batch")
    parser.add_argument("--result", action="append", default=[], help="Existing HSCB report, trace, or internal link")
    parser.add_argument(
        "--compare-gm", nargs="?", const="gm-lddev", choices=GM_BACKENDS,
        help="Opt in to an additional six-stage run with a GM backend built from this checkout",
    )
    parser.add_argument("--probe", action="store_true", help="Run only the isolated CntNotify control on device")
    args = parser.parse_args()
    if (args.action == "hscb") != bool(args.result):
        parser.error("Use hscb with one or more --result references")
    if args.action == "hscb" and (args.compare_gm or args.resume_from):
        parser.error("--compare-gm and --resume-from apply to prepare or run")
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
    return parser, args


def main():
    parser, args = parse_args()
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
        if state["revision"] != revision:
            parser.error("Use a new batch directory with --resume-from OLD_BATCH after changing the Simpler revision")
        if args.device is not None:
            if state.get("device_host", socket.gethostname()) != socket.gethostname():
                parser.error("Use a new batch directory on a different device host")
            state["device_host"] = socket.gethostname()
            state["device"] = args.device
        if args.compare_gm:
            if state.get("gm_comparison", args.compare_gm) != args.compare_gm:
                parser.error("Use a new batch to select a different GM comparison backend")
            state["gm_comparison"] = args.compare_gm
        feedback(args.output, state)
        success = dispatch(args, state)
    print(f"Feedback: {state_file}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
