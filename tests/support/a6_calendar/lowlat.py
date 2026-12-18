# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Build and check the single-card DS4.1 Lowlat replay on the A6 HSCB calendar."""

import argparse
import csv
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
from array import array
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from hscb_limits import _check_board, _clock, _member_timings, _read_prepared, _round_trace
from hscb_pair import l0_samples
from hscb_smoke import NATIVE_RUNNER, device_lock, native_host_arch, verify_host_elf
from peer_ipc0 import fingerprint, identify_board, read_json, run_native
from run_full_wave import HERE, REPO, RUNTIME

SOURCE = HERE / "lowlat_1card"
EXECUTIONS = 30171
MESH, ENGRAM, HEAD = 88, 2, 2
EXCHANGES = MESH + ENGRAM + HEAD
SNAPSHOT = 9 * 32
PACKETS = SNAPSHOT + 32
WORDS = PACKETS + EXCHANGES * 8 * 2 * 32
OPERATIONS = {
    "mesh_reduce": 1,
    "engram_publish": 2,
    "engram_allgather": 3,
    "lm_head_publish": 4,
    "lm_head_gather": 5,
    "clear_mesh_signals": 6,
    "clear_mesh_signals_0": 7,
    "clear_lm_head_signals": 8,
}
COMM_BLOCKS = ((), (40, 60), (7,), (8,), (8,), (64,), (1,), (1,), (1,))
PASSES = {"normal": (0, 10), "l2": (2, 3), "drop": (0, 1)}
WARMUP = {"normal": 1, "l2": 0, "drop": 0}
BACKENDS = (
    "cntnotify",
    "hscb",
    "hscb-mixed-waitspr",
    "hscb-hwts-entry",
    "hscb-hwts-pipe",
    "hscb-hwts-early",
    "hscb-direct",
    "hscb-direct-hwts",
)


class Row(NamedTuple):
    kind: int
    blocks: int
    sync: int
    early: int
    cube: int
    v0: int
    v1: int
    base: int
    epoch: int
    op: int
    deps: tuple[int, ...]

    @property
    def members(self):
        return self.blocks * (2 if self.kind == 2 else 1)


def schedule():
    with (SOURCE / "schedule.csv").open(encoding="utf-8", newline="") as source:
        records = list(csv.DictReader(source))
    rows, indices, edges = [], {}, set()
    epochs = [0] * 9
    base = 0
    for i, entry in enumerate(records):
        deps = tuple(indices[pred] for pred in entry["predecessors"].split())
        if len(deps) > 8 or len(set(deps)) != len(deps) or entry["task"] in indices:
            raise ValueError(f"Invalid Lowlat graph at row {i}")
        indices[entry["task"]] = i
        edges.update((pred, i) for pred in deps)
        name = entry["name"]
        op = OPERATIONS.get("mesh_reduce" if name.startswith("mesh_reduce") else name, 0)
        epochs[op] += 1
        kind = ("C", "V", "MIX").index(entry["kind"])
        fields = ("blocks", "sync_start", "early_dispatch", "aic_ns", "aiv0_ns", "aiv1_ns")
        row = Row(kind, *(int(entry[key]) for key in fields), base, epochs[op], op, deps)
        if row.sync and row.blocks > 54:
            raise ValueError(f"Cannot start {row.blocks} blocks together on A6")
        if op and (kind != 1 or row.blocks not in COMM_BLOCKS[op] or (op in (3, 5) and epochs[op] != epochs[op - 1])):
            raise ValueError(f"Invalid communication task {name} at row {i}")
        rows.append(row)
        base += row.members
    links = [
        (a, b) for a, b in sorted(edges) if records[a]["name"] == "proj_o_a_quant" and records[b]["name"] == "proj_o_b"
    ]
    if (len(rows), len(edges), len(links), base) != (1159, 2233, 43, EXECUTIONS):
        raise ValueError("Unexpected DS4.1 single-card task graph")
    if epochs[1:] != [MESH, ENGRAM, ENGRAM, HEAD, HEAD, 1, 1, 1]:
        raise ValueError("Unexpected communication counts")
    return rows, edges, links


def pack(rows):
    words = array("i")
    for row in rows:
        words.extend((*row[:-1], len(row.deps), *row.deps, *([0] * (8 - len(row.deps)))))
    if words.itemsize != 4 or sys.byteorder != "little":
        raise ValueError("Lowlat requires little-endian int32")
    return words.tobytes()


def buffers(rows, iteration, drop):
    tag = (iteration + 1) * 1_000_000
    stamps = array("i", range(tag, tag + EXECUTIONS))
    if drop:
        for row in rows:
            if row.op == OPERATIONS["mesh_reduce"]:
                stamps[row.base : row.base + row.blocks] = array("i", [0]) * row.blocks
    window = array("i", [0]) * WORDS
    window[2] = int(drop)
    for slot in range(EXCHANGES * 8):
        i = PACKETS + slot * 64
        start = tag + slot * 32
        window[i : i + 32] = array("i", range(start, start + 32))
    expected = window[:]
    expected[SNAPSHOT:PACKETS] = array("i", [0] + [MESH] * 7 + [0] + [ENGRAM] * 7 + [1] * 16)
    expected[SNAPSHOT + 1] -= int(drop)
    for slot in range(EXCHANGES * 8):
        if slot % 8 or slot >= (MESH + ENGRAM) * 8:
            i = PACKETS + slot * 64
            expected[i + 32 : i + 64] = window[i : i + 32]
    return window, stamps, expected


def observe(stamps, window, iteration, drop):
    missing = stamps.count(0)
    tag = (iteration + 1) * 1_000_000
    if len(stamps) != EXECUTIONS or stamps[-1] != tag + EXECUTIONS - 1 or missing != (5240 if drop else 0):
        raise ValueError("Unexpected missing stamps or final cleanup stamp")
    if window[SNAPSHOT + 1] != MESH - int(drop) or window[2] != int(drop):
        raise ValueError("Wrong Mesh notification snapshot")
    if not (1 <= window[1] <= 40 if drop else window[1] == 0):
        raise ValueError("Wrong first-Mesh timeout count")
    received = 0
    for slot in range(EXCHANGES * 8):
        if slot % 8 or slot >= (MESH + ENGRAM) * 8:
            i = PACKETS + slot * 64
            if window[i : i + 32] != window[i + 32 : i + 64] or window[i] != tag + slot * 32:
                raise ValueError(f"Wrong local packet at slot {slot}")
            received += 1
    return {
        "stamps_checked": len(stamps),
        "missing_stamps": missing,
        "cleanup_stamp": stamps[-1],
        "packets_checked": received,
        "mesh_source_1": window[SNAPSHOT + 1],
        "first_mesh_timeouts": window[1],
    }


def audit(raw, dependencies, backend="hscb"):
    rows, edges, links = schedule()
    if dependencies != edges:
        raise ValueError("Lowlat dependency graph differs from schedule.csv")
    meta = raw["metadata"]
    events = raw["calendar_task_events"]
    records = events["records"]
    if (raw["chip_swimlane_level"], meta["platform"], meta["runtime"], meta["scheduler_model"]) != (
        2,
        "a6",
        RUNTIME,
        "calendar",
    ) or Counter(meta["core_types"]) != {"aic": 54, "aiv": 54}:
        raise ValueError("Expected the 54C + 54V A6 L2 calendar")
    if events["dropped"] or events["unmatched_deferred_updates"] or not records:
        raise ValueError("Incomplete Lowlat L2 events")
    timings = _member_timings(raw)
    if set(timings) != set(range(len(rows))) or len(raw["aicore_tasks"]) != EXECUTIONS:
        raise ValueError("Incomplete Lowlat execution set")
    members = defaultdict(list)
    for worker, task, _, _, _, _, block, count in raw["aicore_tasks"]:
        if not 0 <= worker < 108 or count != rows[task].blocks:
            raise ValueError("Worker or block count mismatch")
        members[task].append((block, worker))
    for task, row in enumerate(rows):
        actual = Counter((b, meta["core_types"][w]) for b, w in members[task])
        kinds = (("aic",), ("aiv",), ("aic", "aiv"))[row.kind]
        if actual != Counter((b, kind) for b in range(row.blocks) for kind in kinds):
            raise ValueError(f"Missing or duplicate member at task {task}")
        if row.sync and len({w for _, w in members[task]}) != row.members:
            raise ValueError(f"sync_start reuses a worker at task {task}")
    starts = {i: min(t[0] for t in values) for i, values in timings.items()}
    ends = {i: max(t[1] for t in values) for i, values in timings.items()}
    if any(ends[a] > starts[b] for a, b in edges):
        raise ValueError("A consumer started before producer completion")
    waits = hscb_waits(events, members, backend)
    if not any(r.get("sinks_observed_cycles", 0) > 0 for r in raw["aicpu_lifecycle_records"]):
        raise ValueError("Missing sink observation")
    us = 1e6 / _clock(raw)
    gaps = [(starts[b] - ends[a]) * us for a, b in links]
    projections = {b for _, b in links}
    ends_only = [e for e in records if e["kind"] == "kernel_end"]
    return {
        "executions": EXECUTIONS,
        "dependencies": len(edges),
        "hscb_groups": events.get("hscb_group_count", 0),
        "hscb_waits": sum(map(len, waits.values())),
        "hscb_terminal": events.get("hscb_terminal", []),
        "targets": _identity_digest((task, *wait) for task in projections for wait in waits.get(task, ())),
        "placement": _identity_digest(
            (task, worker, block) for task, values in members.items() for block, worker in values
        ),
        "wait_sources": Counter(e.get("wait_source", "none") for e in ends_only),
        "projection_wait_sources": Counter(
            e.get("wait_source", "none") for e in ends_only if e["task_id"] in projections
        ),
        "projection_hscb_pairs": sum(b in waits for _, b in links),
        "projection_hscb_members": len(
            {
                (e["task_id"], e["worker_id"], e["block_index"])
                for e in records
                if e["kind"] == "hscb_wait_satisfied" and e["task_id"] in projections
            }
        ),
        "projection_members": sum(len(timings[b]) for b in projections),
        "kernel_window_us": (max(ends.values()) - min(starts.values())) * us,
        "projection_first_start_mean_us": statistics.mean(gaps),
        "projection_first_start_p50_us": statistics.median(gaps),
        "projection_first_start_p95_us": sorted(gaps)[(95 * len(gaps) - 1) // 100],
        "projection_links": [
            {"producer": a, "consumer": b, "gap_us": gap, "waits": sorted({wait[2:] for wait in waits.get(b, ())})}
            for (a, b), gap in zip(links, gaps)
        ],
    }


def _identity_digest(rows):
    return sha256(json.dumps(sorted(rows), separators=(",", ":")).encode()).hexdigest()


def hscb_waits(events, members, backend):
    groups = events.get("hscb_group_count", 0)
    terminal = events.get("hscb_terminal", [])
    if backend == "cntnotify":
        if groups or terminal or any(e["kind"].startswith("hscb_") for e in events["records"]):
            raise ValueError("Unexpected HSCB evidence in CntNotify trace")
        return {}
    if backend not in BACKENDS:
        raise ValueError(f"Unsupported Lowlat backend: {backend}")
    waits = defaultdict(list)
    for event in events["records"]:
        if event["kind"] == "hscb_wait_satisfied":
            task = event["task_id"]
            member = (event["block_index"], event["worker_id"])
            if member not in members.get(task, ()) or not 0 <= event["group"] < groups or event["threshold"] <= 0:
                raise ValueError("Invalid HSCB wait evidence")
            waits[task].append((event["worker_id"], event["block_index"], event["group"], event["threshold"]))
    limit = 32 if backend in ("hscb-direct", "hscb-direct-hwts") else 8
    if not waits or not 0 < groups <= limit:
        raise ValueError("No corroborated HSCB waits in this calendar")
    if any(not 0 <= t["group"] < groups or not 0 < t["target"] <= t["observed"] for t in terminal):
        raise ValueError("Invalid HSCB terminal watermark")
    return waits


def compile_case(bundle, runner):
    from simpler_setup import KernelCompiler, extract_text_section  # noqa: PLC0415

    bundle.mkdir()
    compiler = KernelCompiler("a6")
    includes = compiler.get_orchestration_include_dirs(RUNTIME)
    host = bundle / "orchestration.so"
    host.write_bytes(compiler.compile_orchestration(RUNTIME, str(SOURCE / "schedule.cpp")))
    verify_host_elf(host, native_host_arch())
    spec = ["6 1 3 3 0 0 0", "2"]
    for kid, (source, core) in enumerate((("cube.cpp", "aic"), ("vector.cpp", "aiv"))):
        elf = compiler.compile_incore(
            str(SOURCE / source), core_type=core, pto_isa_root=str(REPO / "build/pto-isa"), extra_include_dirs=includes
        )
        code = extract_text_section(elf)
        (bundle / f"{core}.bin").write_bytes(code)
        spec.append(f'{kid} 2 3 3 "{core}.bin" align {code.alignment} on_return')
    (bundle / "kernels.txt").write_text("\n".join(spec) + "\n")
    subprocess.run(
        [runner, "--assemble-orchestration", "kernels.txt", host.name, "callable.bin"], cwd=bundle, check=True
    )
    layout = json.loads(subprocess.check_output([runner, "--describe-layout", bundle / "callable.bin"]))
    if layout["signature"] != [1, 3, 3, 0, 0, 0] or len(layout["kernels"]) != 2:
        raise ValueError("Invalid Lowlat callable")
    image = (bundle / "callable.bin").read_bytes()
    for kid, core in enumerate(("aic", "aiv")):
        child = layout["kernels"][kid]
        code = (bundle / f"{core}.bin").read_bytes()
        start = child["binary_offset"]
        if (child["id"], child["signature"], child["completes_on_return"]) != (kid, [3, 3], True) or (
            not code or child["binary_size"] != len(code) or image[start : start + len(code)] != code
        ):
            raise ValueError(f"Wrong executable or completion contract for {core}")


def write_inputs(bundle, rows, rounds, drop):
    data = pack(rows)
    (bundle / "schedule.bin").write_bytes(data)
    (bundle / "zero.bin").write_bytes(b"\x00")
    (bundle / "rank0.txt").write_text(
        "\n".join(
            [
                "DSV41_LOWLAT_V1",
                "1 0",
                "3",
                f"HOST 2 {len(data)} 1 {len(data) // 4} RAW schedule.bin",
                f"DEVICE 2 {EXECUTIONS * 4} 1 {EXECUTIONS} REPEAT zero.bin",
                f"DEVICE 2 {WORDS * 4} 1 {WORDS} RAW run0/window.bin",
                "3",
                f"VALUE {len(rows)}",
                "VALUE 0",
                "VALUE 0",
                "VALIDATE_ZERO 0",
                "",
            ]
        )
    )
    for i in range(rounds):
        folder = bundle / f"run{i}"
        folder.mkdir()
        initial, stamps, expected = buffers(rows, i, drop)
        for name, values in (("window", initial), ("1", stamps), ("2", expected)):
            (folder / f"{name}.bin").write_bytes(values.tobytes())


def files(root):
    return {
        p.relative_to(root).as_posix(): fingerprint(p)
        for p in root.rglob("*")
        if p.is_file() and p != root / "build.json"
    }


def prepare(root, shared=None):
    from source_python import select_checkout  # noqa: PLC0415

    select_checkout()
    from make_hscb_smoke import build_tools  # noqa: PLC0415

    from simpler_setup.pto_isa import ensure_pto_isa_root  # noqa: PLC0415

    ensure_pto_isa_root(verbose=True)
    rows, _, _ = schedule()
    root.mkdir(parents=True, exist_ok=True)
    target = root / "prepared"
    if target.exists():
        verify(target)
        print("Verified existing Lowlat package", target)
        return
    if shared is None:
        _, receipt, tools = build_tools(native_host_arch())
    else:
        record = _read_prepared(shared)
        if record["checkout_revision"] != revision():
            raise ValueError("The shared runner comes from a different checkout")
        receipt = record["runtime_receipt"]
        tools = {k: shared / k for k in record["files"] if k.startswith(("bin/", "lib/"))}
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "prepared"
        for name, path in tools.items():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        compile_case(stage / "local", stage / NATIVE_RUNNER)
        for name, (_, rounds) in PASSES.items():
            bundle = stage / name
            shutil.copytree(stage / "local", bundle)
            write_inputs(bundle, rows, WARMUP[name] + rounds, name == "drop")
        build = {"runtime": receipt, "revision": revision(), "inputs": files(SOURCE), "files": files(stage)}
        (stage / "build.json").write_text(json.dumps(build, indent=2))
        stage.rename(target)
    verify(target)
    print(f"Ready {target}: HSCB, 1159 tasks, {EXECUTIONS} executions, 43 projection pairs")


def revision():
    return subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()


def verify(target, backend="hscb"):
    if backend not in BACKENDS:
        raise ValueError(f"Unsupported Lowlat backend: {backend}")
    build = read_json(target / "build.json")
    if build["runtime"]["backend"] != backend or build["revision"] != revision() or files(SOURCE) != build["inputs"]:
        raise ValueError("Select a fresh Lowlat output root for this checkout")
    if files(target) != build["files"] or any(
        build["files"][f"lib/{key}"] != digest for key, digest in build["runtime"]["runtime_sha256"].items()
    ):
        raise ValueError("The Lowlat inputs or runtime binaries have changed")
    return build


def report_l2(folder, backend="hscb"):
    captures = []
    for i in range(PASSES["l2"][1]):
        path = _round_trace(folder / "rank0", i)
        graph = read_json(path.parents[2] / "deps.json")
        edges = {(int(e["pred"]), int(e["succ"])) for e in graph["edges"]}
        captures.append(audit(read_json(path), edges, backend))
    (folder / "handoffs.json").write_text(json.dumps(captures, indent=2) + "\n")
    gaps = [link["gap_us"] for c in captures for link in c["projection_links"]]
    return {
        "executions": captures[0]["executions"],
        "dependencies": captures[0]["dependencies"],
        "hscb_groups": [c["hscb_groups"] for c in captures],
        "hscb_waits": [c["hscb_waits"] for c in captures],
        "targets": [c["targets"] for c in captures],
        "placement": [c["placement"] for c in captures],
        "kernel_window_us": statistics.mean(c["kernel_window_us"] for c in captures),
        "projection_pairs": len(gaps),
        "projection_hscb_pairs": sum(c["projection_hscb_pairs"] for c in captures),
        "projection_members": sum(c["projection_members"] for c in captures),
        "projection_hscb_members": sum(c["projection_hscb_members"] for c in captures),
        "projection_first_start_mean_us": statistics.mean(gaps),
        "projection_first_start_p50_us": statistics.median(gaps),
        "projection_first_start_p95_us": sorted(gaps)[(95 * len(gaps) - 1) // 100],
        "projection_wait_sources": sum((c["projection_wait_sources"] for c in captures), Counter()),
        "wait_sources": sum((c["wait_sources"] for c in captures), Counter()),
    }


def run(root, name, feedback, backend="hscb", *, output=None):
    target = root / "prepared"
    build = verify(target, backend)
    folder = output if output is not None else root / name
    level, rounds = PASSES[name]
    warmup = WARMUP[name]
    feedback.update(
        revision=build["revision"],
        backend=backend,
        action=name,
        rounds=rounds,
        warmup=warmup,
        package=fingerprint(target / "build.json"),
    )
    with device_lock():
        board = identify_board(target / "bin/cntnotify_probe")
        _check_board(board)
        feedback["board"] = board
        result = run_native(
            target / NATIVE_RUNNER,
            target / name,
            target / "lib/a6/onboard",
            RUNTIME,
            board["device"],
            folder,
            level=level,
            warmup=warmup,
            pgo="disabled",
            rounds=rounds,
        )
    if (
        result["execution"] != "lowlat"
        or result["rounds"] != rounds
        or result["warmup"] != warmup
        or result["pgo_enabled"] is not False
    ):
        raise ValueError("Missing Lowlat PGO bypass or round count")
    feedback.update(pgo=False, checks=[])
    for i in range(warmup + rounds):
        captured = folder / "rank0" / f"run{i}"
        stamps, window = (array("i", (captured / f"{index}.bin").read_bytes()) for index in (1, 2))
        checked = observe(stamps, window, i, name == "drop")
        if i >= warmup:
            feedback["checks"].append(checked)
    if name == "normal":
        samples = l0_samples(folder / "rank0", warmup, rounds)
        feedback["l0_us"] = {key: statistics.mean(row[key] for row in samples) for key in ("aicore_us", "device_us")}
        feedback["samples"] = samples
    if name == "l2":
        feedback.update(report_l2(folder, backend))


def summary(root):
    reports = {name: read_json(root / name / "feedback.json") for name in PASSES}
    for name, data in reports.items():
        if not data["passed"] or data["action"] != name or data["rounds"] != PASSES[name][1]:
            raise ValueError(f"Check {name}/feedback.json before reporting")
        if data["warmup"] != WARMUP[name] or data["pgo"] or len(data["checks"]) != data["rounds"]:
            raise ValueError(f"Unexpected PGO setting or incomplete round checks for {name}")
    if len({(r["revision"], r["package"], r["board"]["soc"], r["board"]["device"]) for r in reports.values()}) != 1:
        raise ValueError("The three passes must use the same device and revision")
    normal, l2, drop = reports["normal"], reports["l2"], reports["drop"]["checks"][0]
    first = normal["checks"][0]
    board = normal["board"]
    return "\n".join(
        [
            f"- DS4.1 Lowlat · {normal['revision'][:10]} · {board['soc']} · device {board['device']} · PGO off",
            f"- 正常 {normal['rounds']} 轮通过，每轮 {first['stamps_checked']} 条记录、{first['packets_checked']} 包",
            f"- L0 AICore / Device 均值 {normal['l0_us']['aicore_us']:.3f} / {normal['l0_us']['device_us']:.3f} µs",
            f"- L2 {l2['rounds']} 轮，窗口均值 {l2['kernel_window_us']:.3f} µs，"
            f"每轮 {l2['executions']} 个成员、{l2['dependencies']} 条依赖，"
            f"整图 HSCB {l2['hscb_groups']} 组、{l2['hscb_waits']} 条等待满足事件",
            f"- O-A → O-B 均值 / P50 / P95 为 {l2['projection_first_start_mean_us']:.3f} / "
            f"{l2['projection_first_start_p50_us']:.3f} / {l2['projection_first_start_p95_us']:.3f} µs，"
            f"O-B 中观察到 HSCB 等待的交接为 {l2['projection_hscb_pairs']}/{l2['projection_pairs']}",
            f"- O-B 成员 HSCB 等待覆盖 {l2['projection_hscb_members']}/{l2['projection_members']}，"
            f"全图等待标签 {json.dumps(l2['wait_sources'], sort_keys=True)}",
            f"- O-B 各等待标签的成员数 {json.dumps(l2['projection_wait_sources'], sort_keys=True)}",
            f"- 丢通知通过，来源 1 计数 {drop['mesh_source_1']}/88，缺 {drop['missing_stamps']} 条执行记录，"
            f"{drop['first_mesh_timeouts']} 个块报告超时，末尾清理戳 {drop['cleanup_stamp']}",
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", *PASSES, "report"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "prepare":
        prepare(root)
        return
    if args.action == "report":
        result = summary(root)
        (root / "feedback.md").write_text(result + "\n", encoding="utf-8")
        print(result)
        return
    folder = root / args.action
    folder.mkdir()
    feedback = {"passed": False}
    try:
        run(root, args.action, feedback)
        feedback["passed"] = True
    except Exception as exc:
        feedback["error"] = str(exc)
        raise
    finally:
        text = json.dumps(feedback, indent=2)
        (folder / "feedback.json").write_text(text + "\n")
        print(text)


if __name__ == "__main__":
    main()
