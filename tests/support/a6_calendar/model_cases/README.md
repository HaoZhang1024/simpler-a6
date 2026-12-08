# A6 native model replay inputs

Prepare a case on a Linux build host with CANN 9.3 and the checkout's pinned PTO-ISA.
The command compiles the native runner, replay orchestration, and A6 business kernels.
It does not open an NPU.

~~~bash
source /path/to/ascend/set_env.sh
python3 tests/support/a6_calendar/model_cases/prepare.py c2a_full \
  --pto-isa build/pto-isa --output build/a6-hscb-c2a-full
~~~

Use a new output directory for each case. The directory contains **host/native-runner**,
**bundle/**, and **build.json**. The receipt identifies the frozen source, the runner,
the prepared files, and the synchronous callable children. **bundle/case.json** lists
the expected executable stages, worker executions, and writable buffers checked by
the native runner. The C2A task count includes a control task with no worker execution.
Pass **all** in place of the case name to prepare one subdirectory per case, with
one host build and reuse of business kernel binaries compiled from the same source
and core type in that invocation.

| Case | Source tasks | A6 executions | Reference buffers |
| ---- | -----------: | ------------: | ----------------: |
| `swa` | 15 | 645 | 25 |
| `c2a_full` | 26 | 654 | 39 |
| `c1a_reindex` | 19 | 615 | 33 |
| `c1a_reuse` | 15 | 466 | 26 |
| `engram` | 3 | 160 | 17 |
| `mpmd_diamond` | 4 | 4 | 4 |

For an offline checksum and reference-coverage check, pass the case name and
`--verify-only`. The model replays preserve frozen forward outputs. The balanced
diamond uses the pinned seed and analytical outputs, including untouched padding.
The build does not certify device output or routing. The field runner must verify
the outputs and actual HSCB binding. The runtime can use GM for a completion slot
that is ineligible for a hardware group, despite synchronous kernels.

## Source attribution

- The four additional frozen model inputs, task tables, and A6 kernel source come
  from the public [A6 port commit](https://github.com/mihudaner/simpler/commit/77955e9a1eb9ab13c975b319e9444d13c92cf978).
  The SWA fixture and byte-identical shared sources are reused from the adjacent
  SWA directory. `sources.json` pins the upstream path, revision, and SHA-256 for
  each harvested file.
- The model compiler uses the same A6 C++ replacements and single-vector partition
  rules as the port. The C2A full and C1A reindex top-k wait at a chip-wide
  rendezvous, so their 54 blocks preserve the original 32 working shards. The
  synchronous contract covers the selected source closure. The frozen task tables
  have no deferred tasks, the selected kernels use no deferred registration, and
  the assembler checks the return declarations and compiled instruction bytes.
- The diamond kernel body, task shape, seed, and reference calculation originate
  in the fixed [FDWIC diamond implementation](https://github.com/hw-native-sys/simpler/tree/292e3d1532fcf2ed67e111f80f289619375b7460/tests/fdwic/dsv41_scheduler).
  Each kernel completes its stores before returning. The orchestration records
  the actual task IDs assigned by the current native runtime.
