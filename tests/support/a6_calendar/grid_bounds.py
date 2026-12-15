#!/usr/bin/env python3
# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Offline scheduling bounds using the captured business-kernel durations.

The fixed placement replay charges one microsecond per worker or dependency
handoff. The zero-gap model uses the non-preemptive, typed-capacity scheduling
formulation from archived A5 sync_bound.py (292e3d1532). Both retain MIX and
sync_start admission groups and floor each measured duration to 100 ns.
"""

import hashlib
import json
import math
import struct
import tarfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from statistics import mean, median

from hscb_limits import read_replay_task_map
from peer_ipc0 import fingerprint, read_json
from run_full_wave import STAGES

QUANTUM_NS = 100
ONE_US = 10
SOLVER_VERSION = "9.15.6755"
CHAIN = "full_wave_mix_chain"
DIAMOND = "mpmd_diamond"
CAPACITY = {"aic": 54, "aiv": 54}
EDGE_DIAGNOSTIC_LIMIT = 12
PLAN_MEMBER = "plan-rank0.bin"
PLAN_MAGIC = 0x4453563431523031
PLAN_HEADER = struct.Struct("<4IQ8i")
ALLOCATE, SUBMIT, DUMMY = 1, 2, 3


@dataclass(frozen=True)
class Member:
    task: int
    block: int
    worker: int
    kind: str
    start_cycles: int
    end_cycles: int
    ticks: int


class UnknownDependencyTasks(ValueError):
    def __init__(self, tasks, edges, reason):
        super().__init__(f"Dependency edge refers to an unknown task: {reason}")
        sample = []
        seen = 0
        for edge in edges:
            if int(edge["pred"]) in tasks or int(edge["succ"]) in tasks:
                seen += 1
                if len(sample) < EDGE_DIAGNOSTIC_LIMIT:
                    sample.append({key: edge.get(key) for key in ("pred", "succ", "source")})
        self.details = {
            "task_ids": [str(task) for task in sorted(tasks)[:EDGE_DIAGNOSTIC_LIMIT]],
            "task_id_count": len(tasks),
            "incident_edges": sample,
            "incident_edge_count": seen,
        }


def _active(kernel):
    return 0 <= kernel < 0xFFFFFFFF


def _source_plan(path, case):
    if case["case"] == CHAIN:
        stages = {
            i: (blocks, (0 if "aic" in roles else -1, 1 if "aiv" in roles else -1, -1), blocks > 1)
            for i, (blocks, roles) in enumerate(STAGES)
        }
        return stages, set(stages), {(i, i + 1) for i in range(len(stages) - 1)}
    source = case["source"]
    mapping = read_replay_task_map(path, source)
    tasks = set(mapping.values())
    stages = {}
    for stage in source["stages"]:
        flag = stage["sync_start"]
        if type(flag) is not bool:
            raise ValueError("A prepared sync_start flag is missing or invalid")
        task = mapping[stage["source_task_id"]]
        stages[task] = (stage["block_num"], tuple(stage["kernel_ids"]), flag)
    expected_edges = None
    if case["case"] == DIAMOND:
        expected_edges = {(mapping[pred], mapping[succ]) for pred, succ in source["edges"]}
    return stages, tasks, expected_edges


def _plan_operations(data, first, last):
    """Read the operations between the same two SUBMIT/DUMMY records as select_slice."""
    magic, operand_size = struct.unpack_from("<2Q", data)
    if magic != PLAN_MAGIC or not 0 < operand_size <= 4096:
        raise ValueError("The pinned replay plan has an invalid header")
    offset, in_slice = 16, False
    allocations, submissions = set(), set()
    while offset < len(data):
        op, tensors, scalars, deps, task, *_ = PLAN_HEADER.unpack_from(data, offset)
        end = offset + PLAN_HEADER.size + tensors * operand_size + (scalars + deps) * 8
        if end > len(data):
            raise ValueError("The pinned replay plan is truncated")
        offset = end
        if not in_slice and op in (SUBMIT, DUMMY) and task == first:
            in_slice = True
        if not in_slice or op not in (ALLOCATE, SUBMIT, DUMMY):
            continue
        if task in allocations or task in submissions:
            raise ValueError("The pinned replay slice repeats a source task ID")
        (allocations if op == ALLOCATE else submissions).add(task)
        if op in (SUBMIT, DUMMY) and task == last:
            return frozenset(allocations), frozenset(submissions)
    raise ValueError("The pinned replay slice boundaries are missing")


@lru_cache(maxsize=5)
def _frozen_replay_operations(name):
    from model_cases.prepare import HERE, checked_asset, swa  # noqa: PLC0415

    if name == "swa":
        fixture = read_json(swa.FIXTURES / "fixture.json")
        archive = swa.FIXTURES / "swa.tar.xz"
    else:
        lock = read_json(HERE / "sources.json")
        files = lock["cases"][name]
        fixture = read_json(checked_asset(lock, files["fixture"]))
        archive = checked_asset(lock, files["archive"])
    if (
        fixture["case"] != f"pypto_lib_latest/{name}"
        or fixture["archive"] != archive.name
        or fingerprint(archive) != fixture["archive_sha256"]
    ):
        raise ValueError("The pinned replay fixture differs from its manifest")
    with tarfile.open(archive, "r:xz") as packed:
        member = packed.getmember(PLAN_MEMBER)
        if not member.isfile():
            raise ValueError("The pinned replay plan is not a regular archive member")
        with packed.extractfile(member) as stream:
            data = stream.read()
    if hashlib.sha256(data).hexdigest() != fixture["files"][PLAN_MEMBER]:
        raise ValueError("The pinned replay plan differs from its manifest")
    bounds = fixture["source"]
    return _plan_operations(data, int(bounds["first_source_task"]), int(bounds["last_source_task"]))


def _allocation_targets(path, case, raw):
    source_allocations, source_submissions = _frozen_replay_operations(case["case"])
    if source_submissions != set(case["source"]["task_ids"]):
        raise ValueError("Prepared SUBMIT/DUMMY IDs differ from the pinned replay operations")
    lines = (path.parents[2] / "source-task-map.txt").read_text(encoding="utf-8").splitlines()
    mapping = dict(tuple(map(int, line.split())) for line in lines)
    if (
        len(lines) != len(mapping)
        or len(mapping) != len(set(mapping.values()))
        or mapping.keys() != source_allocations | source_submissions
    ):
        raise ValueError("Native source-task-map does not cover exactly the pinned replay operations")
    inline = set(raw["calendar_task_events"]["inline_completed_task_ids"])
    return {mapping[source]: source for source in source_allocations if mapping[source] in inline}


def _confirm_allocations(path, case, raw, unknown, edge_rows):
    try:
        candidates = _allocation_targets(path, case, raw)
    except (OSError, ValueError, KeyError, TypeError, struct.error, tarfile.TarError) as exc:
        raise UnknownDependencyTasks(unknown, edge_rows, str(exc)) from exc

    unresolved = unknown - candidates.keys()
    for row in edge_rows:
        pred, succ = int(row["pred"]), int(row["succ"])
        if pred in unknown and row.get("source") not in ("creator", "explicit"):
            unresolved.add(pred)
        if succ in unknown:
            unresolved.add(succ)
    if unresolved:
        raise UnknownDependencyTasks(unresolved, edge_rows, "endpoint is not a confirmed inline allocation producer")
    return {task: candidates[task] for task in sorted(unknown)}


def _read_dag(path, case, raw, deps, stages, allowed_tasks, expected_edges):
    tasks = {int(node["task_id"]): node for node in deps["tasks"]}
    if len(tasks) != len(deps["tasks"]):
        raise ValueError("Duplicate dependency task")
    edges = {(int(edge["pred"]), int(edge["succ"])) for edge in deps["edges"]}
    if expected_edges is not None and (edges != expected_edges or set(tasks) != allowed_tasks):
        raise ValueError("Synthetic case dependency graph differs from the known graph")
    for task, (block_num, kernels, _) in stages.items():
        if task not in tasks or (tasks[task]["block_num"], tuple(tasks[task]["kernel_ids"])) != (block_num, kernels):
            raise ValueError(f"Dependency graph is missing the prepared execution shape of task {task}")
    for task, node in tasks.items():
        if task not in stages and any(_active(kernel) for kernel in node["kernel_ids"]):
            raise ValueError(f"Unmodeled executable dependency task {task}")
    if missing := allowed_tasks - set(tasks):
        raise ValueError(f"Dependency graph is missing a prepared SUBMIT or DUMMY task: {min(missing)}")
    endpoints = {task for edge in edges for task in edge}
    unknown = endpoints - set(tasks)
    allocations = _confirm_allocations(path, case, raw, unknown, deps["edges"]) if unknown else {}
    if len(stages) > 1 and not edges:
        raise ValueError("Dependency graph has no captured edges")
    return set(tasks) | allocations.keys(), sorted(edges), allocations


def _topological(vertices, edges):
    graph = TopologicalSorter()
    for vertex in sorted(vertices):
        graph.add(vertex)
    for pred, succ in sorted(edges):
        graph.add(succ, pred)
    try:
        return list(graph.static_order())
    except CycleError as exc:
        raise ValueError("Cyclic scheduling constraints") from exc


def _incoming(order, edges):
    preds = {task: [] for task in order}
    for pred, succ in edges:
        preds[succ].append(pred)
    return preds


def _check_observed_dependencies(problem):
    preds = _incoming(problem["order"], problem["edges"])
    finishes = {}
    for task in problem["order"]:
        due = max((finishes[pred] for pred in preds[task]), default=0)
        units = problem["members"][task]
        if units and min(unit.start_cycles for unit in units) < due:
            raise ValueError(f"Captured task {task} starts before a completion dependency finishes")
        finishes[task] = max((unit.end_cycles for unit in units), default=due)


def read_problem(path, case):
    """Construct a checked task-completion model from an already verified L2 capture."""
    deps = read_json(path.parents[2] / "deps.json")
    try:
        stages, allowed, expected_edges = _source_plan(path, case)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        known = {int(node["task_id"]) for node in deps["tasks"]}
        endpoints = {int(edge[key]) for edge in deps["edges"] for key in ("pred", "succ")}
        if unknown := endpoints - known:
            raise UnknownDependencyTasks(unknown, deps["edges"], str(exc)) from exc
        raise
    raw = read_json(path)
    tasks, edges, allocations = _read_dag(path, case, raw, deps, stages, allowed, expected_edges)
    meta = raw["metadata"]
    hz, kinds = meta["clock_freq_hz"], meta["core_types"]
    if type(hz) is not int or hz <= 0 or Counter(kinds) != CAPACITY:
        raise ValueError("The trace does not identify the expected A6 clock and worker capacities")
    members = {task: [] for task in sorted(tasks)}
    seen = set()
    for worker, task, _, start, end, _, block, count in raw["aicore_tasks"]:
        ident = (task, block, worker)
        if (
            task not in stages
            or not 0 <= worker < len(kinds)
            or not 0 < start < end
            or count != stages[task][0]
            or not 0 <= block < count
            or ident in seen
        ):
            raise ValueError(f"Invalid or duplicate AICore member {ident}")
        seen.add(ident)
        # The HBG calendar's AICore rows carry start and business-kernel end.
        ticks = (end - start) * (1_000_000_000 // QUANTUM_NS) // hz
        members[task].append(Member(task, block, worker, kinds[worker], start, end, ticks))
    for task, (blocks, kernels, _) in stages.items():
        roles = [kind for kind, kernel in zip(("aic", "aiv", "aiv"), kernels) if _active(kernel)]
        if Counter((unit.block, unit.kind) for unit in members[task]) != Counter(
            (block, role) for block in range(blocks) for role in roles
        ):
            raise ValueError(f"Trace has incomplete member roles or blocks for task {task}")
    problem = {
        "members": members,
        "sync": {task for task, (_, _, enabled) in stages.items() if enabled},
        "edges": edges,
        "inline_allocations": allocations,
        "order": _topological(tasks, edges),
        "cap": dict(CAPACITY),
    }
    _check_observed_dependencies(problem)
    return problem


def _group(problem, unit):
    return (unit.task, -1 if unit.task in problem["sync"] else unit.block)


def _groups(problem, task):
    groups = defaultdict(list)
    for unit in problem["members"][task]:
        groups[_group(problem, unit)].append(unit)
    return dict(groups)


def _check_group_demands(problem):
    for task in problem["order"]:
        for members in _groups(problem, task).values():
            counts = Counter(unit.kind for unit in members)
            if any(count > problem["cap"][kind] for kind, count in counts.items()):
                raise ValueError(f"Common-start group in task {task} exceeds typed worker capacity")


def fixed_worker_model(problem):
    """Earliest schedule under the observed local order and common-start constraints."""
    _check_group_demands(problem)
    links = {}
    nodes = {(task, -2) for task in problem["order"]}  # Each task has a completion vertex.
    worker_rows = defaultdict(list)
    inline_allocations = problem.get("inline_allocations", {})

    def link(pred, succ, weight):
        links[(pred, succ)] = max(links.get((pred, succ), 0), weight)

    for task, members in problem["members"].items():
        for unit in members:
            release = _group(problem, unit)
            nodes.add(release)
            link(release, (task, -2), unit.ticks)
            worker_rows[unit.worker].append(unit)
    for pred, succ in problem["edges"]:
        groups = _groups(problem, succ)
        for release in groups:
            # Allocation completes on the Host before the device scheduling window.
            link((pred, -2), release, 0 if pred in inline_allocations else ONE_US)
        if not groups:
            link((pred, -2), (succ, -2), 0)
    for worker, rows in worker_rows.items():
        rows.sort(key=lambda unit: unit.start_cycles)
        for before, after in zip(rows, rows[1:]):
            if after.start_cycles < before.end_cycles:
                raise ValueError(f"Captured execution overlaps on worker {worker}")
            link(_group(problem, before), _group(problem, after), before.ticks + ONE_US)
    incoming = _incoming(nodes, links)
    times = {}
    for vertex in _topological(nodes, links):
        times[vertex] = max((times[pred] + links[pred, vertex] for pred in incoming[vertex]), default=0)
    return {
        "status": "computed",
        "ticks": max(times.values()),
        "schedule": _schedule(problem, lambda unit: times[_group(problem, unit)]),
    }


def _identity(unit):
    return unit.task, unit.block, unit.worker


def _schedule(problem, starts):
    result = []
    for task in problem["order"]:
        for unit in problem["members"][task]:
            start = starts(unit)
            result.append(
                {"task": task, "block": unit.block, "worker": unit.worker, "start": start, "end": start + unit.ticks}
            )
    return result


def verify_schedule(problem, schedule):
    """Independently validate members, durations, co-starts, capacity and dependencies."""
    units = {_identity(unit): unit for rows in problem["members"].values() for unit in rows}
    starts = {}
    events = defaultdict(list)
    for row in schedule:
        key = (row["task"], row["block"], row["worker"])
        if key in starts or key not in units:
            raise ValueError("Candidate schedule has duplicate or extra members")
        unit = units[key]
        start, end = row["start"], row["end"]
        if start < 0 or end - start != unit.ticks:
            raise ValueError("Candidate schedule changes a measured grid duration")
        starts[key] = start
        if end > start:
            events[unit.kind].extend(((start, 1), (end, -1)))
    if starts.keys() != units.keys():
        raise ValueError("Candidate schedule omits members")
    finishes = {}
    preds = _incoming(problem["order"], problem["edges"])
    for task in problem["order"]:
        due = max((finishes[pred] for pred in preds[task]), default=0)
        finish = due
        for group in _groups(problem, task).values():
            values = {starts[_identity(unit)] for unit in group}
            if len(values) != 1 or min(values) < due:
                raise ValueError("Candidate schedule violates common-start or dependency ordering")
            group_finish = max(starts[_identity(unit)] + unit.ticks for unit in group)
            finish = max(finish, group_finish)
        finishes[task] = finish
    for kind, values in events.items():
        active = 0
        for _, delta in sorted(values):
            active += delta
            if not 0 <= active <= problem["cap"][kind]:
                raise ValueError("Candidate schedule exceeds typed capacity")
    return max(finishes.values(), default=0)


def _asap(problem):
    preds = _incoming(problem["order"], problem["edges"])
    starts, finishes = {}, {}
    for task in problem["order"]:
        starts[task] = max((finishes[pred] for pred in preds[task]), default=0)
        finishes[task] = starts[task] + max((unit.ticks for unit in problem["members"][task]), default=0)
    return max(finishes.values()), _schedule(problem, lambda unit: starts[unit.task])


def _serial_schedule(problem):
    starts = {}
    cursor = 0
    for task in problem["order"]:
        for group, units in _groups(problem, task).items():
            starts[group] = cursor
            cursor += max(unit.ticks for unit in units)
    schedule = _schedule(problem, lambda unit: starts[_group(problem, unit)])
    return verify_schedule(problem, schedule), schedule


def _zero_result(status, lower, upper=None, schedule=None):
    if upper is not None and lower > upper:
        raise ValueError("Solver bound exceeds the independently verified feasible schedule")
    return {
        "status": status,
        "lower_ticks": lower,
        "feasible_ticks": upper,
        "optimal": upper is not None and lower == upper,
        "schedule": schedule if schedule is not None else [],
    }


def _optional_solver():
    try:
        import ortools  # noqa: PLC0415
        from ortools.sat.python import cp_model  # noqa: PLC0415
    except ImportError:
        return None
    return cp_model if ortools.__version__ == SOLVER_VERSION else None


def _solve_cp(problem, seconds, cp, lower):
    serial_upper, serial_schedule = _serial_schedule(problem)
    if lower == serial_upper:
        return _zero_result("verified_equal_bounds", lower, serial_upper, serial_schedule)
    model = cp.CpModel()
    releases, finishes, group_vars, intervals = {}, {}, {}, defaultdict(list)
    for task in problem["order"]:
        release = model.new_int_var(0, serial_upper, f"release_{task}")
        finish = model.new_int_var(0, serial_upper, f"finish_{task}")
        releases[task], finishes[task] = release, finish
        ends = []
        for group, units in _groups(problem, task).items():
            start = model.new_int_var(0, serial_upper, f"start_{group}")
            group_vars[group] = start
            model.add(start >= release)
            for unit in units:
                end = model.new_int_var(0, serial_upper, f"end_{_identity(unit)}")
                intervals[unit.kind].append(model.new_interval_var(start, unit.ticks, end, f"lane_{_identity(unit)}"))
                ends.append(end)
        if ends:
            model.add_max_equality(finish, ends)
        else:
            model.add(finish == release)
    for pred, succ in problem["edges"]:
        model.add(releases[succ] >= finishes[pred])
    for kind, items in intervals.items():
        model.add_cumulative(items, [1] * len(items), problem["cap"][kind])
    objective = model.new_int_var(lower, serial_upper, "makespan")
    model.add_max_equality(objective, list(finishes.values()))
    model.minimize(objective)
    solver = cp.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = 2
    solver.parameters.random_seed = 17
    status = solver.solve(model)
    if status in (cp.INFEASIBLE, cp.MODEL_INVALID):
        raise ValueError(f"CP-SAT could not model an independently feasible schedule: {solver.status_name(status)}")
    solved_lower = max(lower, math.floor(solver.best_objective_bound))
    if status in (cp.FEASIBLE, cp.OPTIMAL):
        schedule = _schedule(problem, lambda unit: solver.value(group_vars[_group(problem, unit)]))
        feasible = verify_schedule(problem, schedule)
        if feasible != round(solver.objective_value) or (status == cp.OPTIMAL and solved_lower != feasible):
            raise ValueError("CP-SAT objective differs from the verified certificate")
        return _zero_result(solver.status_name(status), solved_lower, feasible, schedule)
    return _zero_result(solver.status_name(status), solved_lower, serial_upper, serial_schedule)


def zero_gap_model(problem, case_name, seconds):
    _check_group_demands(problem)
    lower, asap = _asap(problem)
    if case_name in (CHAIN, DIAMOND):
        return _zero_result("analytic_optimal", lower, verify_schedule(problem, asap), asap)
    cp = _optional_solver()
    if cp is None:
        return {"status": "solver_unavailable", "required_ortools": SOLVER_VERSION, "optimal": False}
    work = Counter()
    for rows in problem["members"].values():
        for unit in rows:
            work[unit.kind] += unit.ticks
    lower = max(lower, *(math.ceil(work[key] / cap) for key, cap in problem["cap"].items()))
    result = _solve_cp(problem, seconds, cp, lower)
    result["solver_seconds"] = seconds
    result["ortools_version"] = SOLVER_VERSION
    return result


def _problem_json(problem):
    return {
        "capacity": problem["cap"],
        "dependencies": problem["edges"],
        "inline_allocations": problem["inline_allocations"],
        "tasks": {
            task: {"sync_start": task in problem["sync"], "members": [asdict(unit) for unit in units]}
            for task, units in problem["members"].items()
        },
    }


def analyze_round(path, case, seconds):
    try:
        problem = read_problem(path, case)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        skip = {"status": "unavailable", "reason": str(exc)}
        if isinstance(exc, UnknownDependencyTasks):
            return {"fixed_worker_1us": skip, "zero_gap": skip, "unattributed_dependencies": exc.details}
        return {"fixed_worker_1us": skip, "zero_gap": skip}
    geometry = _problem_json(problem)
    result = {
        "geometry": geometry,
        "model_input_sha256": hashlib.sha256(json.dumps(geometry, sort_keys=True).encode()).hexdigest(),
    }
    for name, model in (
        ("fixed_worker_1us", lambda: fixed_worker_model(problem)),
        ("zero_gap", lambda: zero_gap_model(problem, case["case"], seconds)),
    ):
        try:
            result[name] = model()
        except ValueError as exc:
            result[name] = {"status": "unavailable", "reason": str(exc)}
    return result


def summarize(output, measured, seconds):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Solver seconds must be a positive finite time limit per L2 round")
    case = measured["case"]
    rounds = [
        {"run": row["run"], "trace": row["trace"], **analyze_round(output / row["trace"], case, seconds)}
        for row in measured["L2_profiled"]["samples"]
    ]
    summary = {
        "quantum_ns": QUANTUM_NS,
        "case": case["case"],
        "samples": rounds,
        "source_passes": measured["passes"],
        "models": {
            "fixed_worker_1us": "Observed workers and local order. A handoff or dependency launch costs 1 µs.",
            "zero_gap": "Typed capacity. Original worker IDs identify members. Placement is unconstrained.",
            "both": "Non-preemptive member intervals. MIX block and sync_start cohort starts are shared.",
        },
    }
    for label, key in (("fixed_worker_1us", "ticks"), ("zero_gap", "lower_ticks"), ("zero_gap", "feasible_ticks")):
        values = [row[label].get(key) for row in rounds]
        if values and all(value is not None for value in values):
            summary[f"{label}_{key}_time_us"] = {
                "mean": mean(values) * QUANTUM_NS / 1000,
                "median": median(values) * QUANTUM_NS / 1000,
            }
    summary["zero_gap_all_optimal"] = bool(rounds) and all(row["zero_gap"].get("optimal") for row in rounds)
    if "L0_mean_actual_aicore_us" in measured:
        actual = measured["L0_mean_actual_aicore_us"]
        summary["L0_mean_actual_aicore_us"] = actual
        fixed = summary.get("fixed_worker_1us_ticks_time_us")
        if fixed and fixed["mean"]:
            model = fixed["mean"]
            summary["L0_signed_percent_of_mean_fixed_worker_1us"] = 100 * (actual - model) / model
    return summary
