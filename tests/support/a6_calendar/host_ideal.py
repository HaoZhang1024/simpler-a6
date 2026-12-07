# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Read the Calendar host's candidate replays from a separate, cold diagnostic process."""

import re
from collections import defaultdict
from itertools import chain

from peer_ipc0 import read_json, run_native

RUNTIME = "host_build_graph"
FIELDS = re.compile(r"\b(\w+)=([\w.-]+)")
ID = re.compile(r"[\da-fA-F]{16}")
EVENT = re.compile(r"\bcalendar: (MISS|IDEAL_TRIAL|IDEAL_BEST)\b")


def _read_iterations(lines):
    cold_keys = {}
    groups = defaultdict(lambda: {"trials": {}, "best": None})
    try:
        for line in lines:
            event = EVENT.search(line)
            if not event:
                continue
            fields = dict(FIELDS.findall(line[event.end() :]))
            pid, key = int(fields["pid"]), fields["key"]
            if pid < 1 or not ID.fullmatch(key):
                raise ValueError(f"Invalid Calendar process/key in {line.strip()}")
            if event[1] == "MISS":
                kind = fields["kind"]
                if cold_keys.setdefault((pid, key), kind) != kind:
                    raise ValueError(f"Conflicting Calendar kinds for {key}")
                continue
            iteration = int(fields["iteration"])
            group = groups[pid, key, iteration]
            zero, gap = int(fields["zero_cycles"]), int(fields["one_us_cycles"])
            if iteration < 0 or not 0 <= zero <= gap < 2**64 - 1:
                raise ValueError(f"Invalid Calendar ideal scores for {key}")
            if event[1] == "IDEAL_TRIAL":
                variant, plan = fields["variant"], fields["plan"]
                if variant in group["trials"] or not ID.fullmatch(plan):
                    raise ValueError(f"Duplicate candidate or invalid plan for {key} iteration {iteration}")
                group["trials"][variant] = {"variant": variant, "plan": plan, "zero_cycles": zero, "one_us_cycles": gap}
            else:
                if group["best"] is not None:
                    raise ValueError(f"Duplicate IDEAL_BEST for {key} iteration {iteration}")
                group["best"] = {
                    "count": int(fields["candidates"]),
                    "zero": (fields["zero_variant"], zero),
                    "one_us": (fields["one_us_variant"], gap),
                }
    except KeyError as exc:
        raise ValueError(f"Incomplete Calendar model record: missing {exc}") from exc

    if not groups or set(cold_keys) != {(pid, key) for pid, key, _ in groups}:
        raise ValueError("Cold Calendar MISS keys do not match the keys with ideal replay records")
    if len({pid for pid, _ in cold_keys}) != 1:
        raise ValueError("Expected one fresh single-rank native process for the Host diagnostic")
    return cold_keys, groups


def reduce_candidates(lines, *, clock_hz):
    if type(clock_hz) is not int or clock_hz <= 0:
        raise ValueError("Missing device-counter frequency from the matching formal L2 run")
    cold_keys, groups = _read_iterations(lines)
    iterations = []
    by_key = {key: {"kind": kind} for (_, key), kind in cold_keys.items()}
    for (pid, key, iteration), group in sorted(groups.items()):
        trials, best = group["trials"], group["best"]
        if not best or not trials or len(trials) != best["count"]:
            raise ValueError(f"Missing IDEAL_BEST or incomplete candidate list for {key} iteration {iteration}")
        winners = {}
        for field, label in (("zero", "zero_gap"), ("one_us", "one_us_gap")):
            variant, score = best[field]
            metric = f"{field}_cycles"
            if (
                variant not in trials
                or trials[variant][metric] != score
                or min(t[metric] for t in trials.values()) != score
            ):
                raise ValueError(f"IDEAL_BEST disagrees with the {label} trial minimum for {key} iteration {iteration}")
            winner = {
                "variant": variant,
                "plan": trials[variant]["plan"],
                "iteration": iteration,
                "cycles": score,
                "us": 1_000_000 * score / clock_hz,
            }
            winners[label] = winner
            if label not in by_key[key] or score < by_key[key][label]["cycles"]:
                by_key[key][label] = winner
        iterations.append({"pid": pid, "key": key, "iteration": iteration, "trials": list(trials.values()), **winners})

    result = {"status": "verified", "clock_freq_hz": clock_hz, "iterations": iterations, "by_key": by_key}
    if len(by_key) == 1:
        only = next(iter(by_key.values()))
        if only["kind"] == "outer":
            result.update(zero_us=only["zero_gap"]["us"], one_us=only["one_us_gap"]["us"])
    return result


def analyze_host_model(folder, *, clock_hz):
    rank = folder / "rank0"
    verdict = read_json(rank / "result.json")
    if (
        verdict.get("ideal_replay") is not True
        or verdict.get("passed") is not True
        or verdict.get("numerical_validation") is not True
        or verdict.get("rank") != 0
        or verdict.get("ranks") != 1
        or verdict.get("runtime") != RUNTIME
        or type(verdict.get("device")) is not int
    ):
        raise ValueError(f"{rank}: missing successful single-rank native Host diagnostic")
    logs = sorted((rank / "host").glob("host.*.log"))
    lines = chain.from_iterable(log.read_text(encoding="utf-8", errors="replace").splitlines() for log in logs)
    model = reduce_candidates(lines, clock_hz=clock_hz)
    model.update(device=verdict["device"], rank=0, log_files=[p.relative_to(folder).as_posix() for p in logs])
    return model


def collect_host_model(runner, bundle, libraries, device, folder, *, clock_hz):
    # A new native process starts with an empty in-memory PGO cache. The first
    # execution supplies training samples, the second exercises the stored plan.
    run_native(runner, bundle, libraries, RUNTIME, device, folder, level=0, warmup=0, rounds=2, ideal_replay=True)
    return analyze_host_model(folder, clock_hz=clock_hz)
