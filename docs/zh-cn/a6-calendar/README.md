# A6 HSCB 日历调度 · 六段链 L2 黄区交接
## 1. 执行条件

- 实测 checkout `6c1a7e3a108956de382922ee3f222de70dc1d619`（= README pin，origin/calendar-cntnotify 已 fetch 到 fd825d17a），独立目录 `src/simpler-a6-hscb-dec11-l2`。
- PTO-ISA `b226bae3f4908b808f460882563df14c4d11b01f`，复用上轮本地 Git 仓按 pin 播种，未走外网。
- 环境：CANN 9.3.0（1022）set_env；venv Python 3.11 + venv 自带 CMake 4.4.5 / Ninja 1.13.2；设备 0 独占终端（TASK_DEVICE=0）；`ASCEND_GLOBAL_LOG_LEVEL=2`（WARNING）。
- `field_hscb.py prepare "$batch" --six-stage-only` 一次通过：`full_wave_mix_chain: 6 references, prepared`。
- `collect --device 0 --case full_wave_mix_chain --pass l2`：预热 1 + 正式 10 轮全部完成；`report-chain --handoffs` 完成。

## 2. 适配检查结论（本轮重点核对）

1. **上轮两处构建缺口（ff4f1003c 修复）在 6c1a7e3a1 均存活且生效**，本轮 prepare → collect → report 全链路无需任何本地构建补丁：
   - `simpler_setup/runtime_builder.py` `_resolve_target_dirs`：`self._arch in ("a5", "a6")` 与 `aicpu onboard` 条件在，aicore/aicpu/host 三目标构建全过；
   - `tests/support/a6_calendar/swa/CMakeLists.txt`：ccu 源在 `src/a5/platform/shared/host/ccu/`，include 根 `src/a5/platform/include` 在；
   - `tests/ut/py/test_a6_build_reuse.py` 存在；全树无 `platform_comm/ccu` 过期引用。
2. **新缺口（导出侧，请蓝区修复）**：`simpler_setup/tools/hbg/calendar/scheduler_view.py` 的 `_LABELS` 校验白名单缺少 A6 运行库发射的 `hscb_wait_satisfied` 事件 kind（`src/a5/runtime/host_build_graph/host/profiling.cpp` 的 `PercounterTaskEventKind::HscbWaitSatisfied`，每轮 217 条、携带 `group`/`threshold` 字段，即 HSCB 组等待证据）。
   - 现象：collect 的泳道导出在每轮 records 校验处抛 `invalid calendar task event kind`（run0–run10 全部失败）；`rebase-summary.md` 数值本体已产出，但 `swimlane-L2-run*.json` 与 `l2-handoffs.json` 无法导出。
   - 本地一行补丁解锁（附 `scheduler-view-hscb-kind.patch`）：`_LABELS` 增加 `"hscb_wait_satisfied": "HSCB wait satisfied"`。渲染路径 `_HANDOFF_CLASSES.get()` 对该 kind 优雅降级为无类标注；#3540 分项归因不依赖该 kind，补丁后代表泳道与逐条交接明细导出正常。
   - 建议：蓝区正式合入该白名单条目（顺带可考虑在 `_HANDOFF_CLASSES` 给它一个类名以便泳道分组显示）。
3. **环境注记**：README"沿用 CMake"需确保 venv 的 CMake（4.4.5）位于 PATH——系统 `/usr/bin/cmake` 为 3.16.3，低于 aicore CMakeLists 的 `cmake_minimum_required(VERSION 3.20)`（019cbf428 与 6c1a7e3a1 两版一致，非本轮回归）。本轮 prepare 首跑曾因此失败，修正 PATH 后一次通过。
4. 补录：12-08 轮冷路径扫描（gm/run.sh、compare_hscb_a0.py 等未被七例 exercised 的路径）无 `src/` 过期引用、无 `platform_comm` 残留，结论干净。

## 3. 真机验收（README 表 1）

- 每轮 434 次成员执行 × 10 正式轮；HSCB 五个阈值、终点 434/434、正常返回均通过 10 轮 L2 检查；本批记录到 1 种实际落核形状。
- L2 核窗口 **13.420 / 13.480 µs**（均值 / P50）。
- L2 事件合计：HSCB 等待满足 2170（= 217 × 10）；HWTS 前驱完成等待 0；HWTS 后继输入 barrier 0。

## 4. 六段与五条依赖边（README 表 2，正式轮均值 / P50，µs）

| 指标               |            时间 |
| ------------------ | --------------: |
| L2 核窗口          | 13.420 / 13.480 |
| 零间隙模型         |   3.380 / 3.400 |
| 固定 1 µs 交接模型 |   8.380 / 8.400 |
| 段内错峰           |   5.639 / 5.757 |
| 五处段间空白之和   |   4.083 / 3.985 |

| 交接   | 前段末次业务返回到后段首核 | 后段成员延迟 P50 | 后段成员延迟 P95 |
| ------ | -------------------------: | ---------------: | ---------------: |
| t0->t1 |              1.117 / 1.161 |    1.677 / 1.739 |    2.144 / 2.179 |
| t1->t2 |              1.045 / 0.988 |    1.728 / 1.716 |    2.275 / 2.237 |
| t2->t3 |              0.447 / 0.395 |    0.792 / 0.760 |    1.390 / 1.354 |
| t3->t4 |              1.087 / 1.160 |    1.125 / 1.201 |    1.159 / 1.237 |
| t4->t5 |              0.386 / 0.382 |    0.536 / 0.512 |    0.676 / 0.646 |

| 阶段 | 执行成员 |      最慢成员 |      阶段跨度 |      段内错峰 |
| ---- | -------: | ------------: | ------------: | ------------: |
| t0   |       54 | 0.582 / 0.574 | 1.671 / 1.679 | 1.089 / 1.068 |
| t1   |      108 | 0.695 / 0.688 | 1.743 / 1.761 | 1.048 / 1.077 |
| t2   |       54 | 0.730 / 0.729 | 1.954 / 1.967 | 1.224 / 1.240 |
| t3   |      108 | 0.653 / 0.653 | 1.643 / 1.667 | 0.989 / 1.010 |
| t4   |        2 | 0.361 / 0.361 | 0.429 / 0.427 | 0.068 / 0.066 |
| t5   |      108 | 0.677 / 0.659 | 1.899 / 1.825 | 1.222 / 1.182 |

## 5. 与 12-08 轮（019cbf428）对比

| 指标                  |              12-08 @019cbf428 |              12-11 @6c1a7e3a1 |                                  Δ |
| --------------------- | ----------------------------: | ----------------------------: | ---------------------------------: |
| L2 核窗口             |                        12.658 |                        13.420 |                         **+0.762** |
| 零间隙模型            |                         3.640 |                         3.380 |                             −0.260 |
| 段内错峰              |                         5.183 |                         5.639 |                         **+0.456** |
| 五处段间空白之和      |                         3.548 |                         4.083 |                         **+0.535** |
| 逐边（t0→t1 … t4→t5） | 0.916/0.938/0.428/0.841/0.423 | 1.117/1.045/0.447/1.087/0.386 | +0.201/+0.107/+0.019/+0.246/−0.037 |

注：12-08 数据出自 019cbf428 + 现场两处构建补丁。本轮含 #3490/#3506/#3510/#3526（lane 内直调、预取、本地任务元数据）、#3446/#3514（表打包执行镜像、START 前展开）、默认 PGO 等行为面变化；窗口、错峰、段间空白三项较上轮走高超批间波动范围（12-07 INFO↔WARNING 批间差 ≤1.4%），供蓝区定位来源。

## 6. #3540 同核交接分项（README 表 3，10 轮 4340 样本，3260 有同核前驱）

沿用主线 Scheduler View 互斥归属，组内均值 µs（三分项样本级精确加和=间隔，4340/4340 无例外）：

| 同一 worker | 样本 |  间隔均值 / P50 / P95 | 前驱收尾 | 后继准备 | 等输入 | 其他及未归属 |
| ----------- | ---: | --------------------: | -------: | -------: | -----: | -----------: |
| 首行 → t0   |  540 | 0.766 / 0.702 / 1.059 |    0.000 |    0.766 |  0.000 |        0.000 |
| 首行 → t1   |  540 | 3.040 / 3.104 / 3.924 |    0.000 |    1.688 |  1.352 |        0.000 |
| t0 → t1     |  540 | 2.097 / 2.067 / 2.402 |    0.578 |    1.023 |  0.495 |        0.000 |
| t1 → t2     |  540 | 2.312 / 2.279 / 2.719 |    0.640 |    0.691 |  0.981 |        0.000 |
| t1 → t3     |  540 | 4.662 / 4.655 / 5.149 |    0.539 |    3.604 |  0.520 |        0.000 |
| t2 → t3     |  540 | 1.555 / 1.470 / 2.001 |    0.542 |    0.818 |  0.195 |        0.000 |
| t3 → t4     |   20 | 2.113 / 2.064 / 2.493 |    0.567 |    0.916 |  0.630 |        0.000 |
| t3 → t5     | 1060 | 2.790 / 2.846 / 3.333 |    0.524 |    0.709 |  1.556 |        0.000 |
| t4 → t5     |   20 | 1.921 / 1.844 / 2.218 |    0.549 |    0.774 |  0.597 |        0.000 |

- 全体：均值 2.496，P50 2.346，P95 4.733 µs。
- 最长样本：第 7 轮 worker 38，t1[38] → t3[38]，5.410 µs = Prepare t3 4.406 + Wait t3 0.439 + Finish t1 0.565（未括号区中 row setup to dispatch 占 3.986）。
- 同核等待来源：t0→t1、t1→t2、t1→t3 为 direct_cnt_notify；t2→t3 为 ssbuf_mix_release；t3→t4/t3→t5/t4→t5 混合两种。
- 代表泳道 `swimlane-L2-run6.json`（最接近核窗口中位数的正式轮，6231 事件）；逐条明细在 `l2-handoffs.json`（4340 条）。

## 7. 归档

- 本地：`D:\A6-PORT\bluezone-1203\hscb-suite-dec11-l2\`（rebase-summary.md、l2-handoffs.json、swimlane-L2-run6.json、result.json、feedback.json、scheduler-view-hscb-kind.patch）。
- 服务器原始结果：`src/simpler-a6-hscb-dec11-l2/build/hscb-dec11-l2/results/full_wave_mix_chain/`（逐轮 trace 在 `l2/attempt-1796979691112401062-5w9dclqd/native/rank0/run0..run10`）。
- rebase-summary.md 全文见归档（内容已收录于本回执 §3–§4、§6）。
12 月 11 日本轮实测代码固定为 **`6c1a7e3a1`**，已合入主线 `95686e481`。A6 继续采用 54C+54V、HSCB 任务交接和 CntNotify 启停。PTO-ISA 仍固定为 `b226bae3f`。蓝区已用原 CANN 9.3 和 Python 环境脱卡编译运行库、native-runner 和六段链。12 月 8 日的七例验收表和原始回执仍可查看。[六段链与七例历史结果](comparison.md) · [上一轮黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

## 本轮同步的相关主线改动

| 主线改动 | 这轮关注的行为 |
| -------- | -------------- |
| #3490、#3506、#3510、#3526 | 日历 lane 内调用业务核，复用预取的函数入口和 Host 已知的 wait/MIX 信息，减少后继封装过程中的 GM 读取 |
| #3446、#3514 | 表打包到执行镜像，Graph 在 START 前展开为连续 lane，执行镜像与 profiling 区域各自持有 |
| #3440、#3536 | eager Calendar 可以在普通执行中训练 PGO，Worker 有单独的 PGO 开关。本轮使用默认 PGO |
| #3518、#3519、#3467 | callable 尊重 ELF .text 对齐，寄存器初始化重构，平台通信默认构建项调整 |
| #3540 | Scheduler View 按前驱收尾、后继准备和等待输入归属同核交接，互斥分项之和与交接时长对应 |

A6 随主线更新了 1C1V 落核和簇内 MIX 汇合、HSCB 分组和 GM 回退，并从独立的执行区读取终点水位。重建的 callable 保留 ELF 对齐和同步返回声明。A6 RDMA 能力按原平台配置，Host 构建沿用原 CANN 环境。[上游同步范围](https://github.com/hw-native-sys/simpler/compare/d99a2dcfa...95686e481de4877a76174f8b1523453d7844ce17) · [Scheduler View 分项说明](https://github.com/hw-native-sys/simpler/pull/3540) · [A6 合入提交](https://github.com/HaoZhang1024/simpler-a6/commit/6c1a7e3a108956de382922ee3f222de70dc1d619)

## 1. 在已有环境准备六段链

从上一轮已经能跑 A6 的终端和 checkout 执行，沿用 CANN、Python/venv、CMake 和 Ninja。PTO-ISA 使用上一轮同 pin 的本地 Git 仓，其他现成镜像可通过 `A6_PTO_CACHE` 传入。若本地没有该 pin，准备入口按 pin 获取。命令在旧 checkout 旁保留本次源码和构建。

~~~bash
a6_old=$(git rev-parse --show-toplevel) || exit 1
a6_rev=6c1a7e3a108956de382922ee3f222de70dc1d619
a6_checkout="$(dirname "$a6_old")/simpler-a6-hscb-dec11-l2"
if [ "$(git -C "$a6_old" rev-parse HEAD)" = "$a6_rev" ]; then
  a6_checkout="$a6_old"
else
  if [ ! -e "$a6_checkout" ]; then
    git init -q "$a6_checkout" || exit 1
  fi
  if [ "$(git -C "$a6_checkout" rev-parse --show-toplevel 2>/dev/null)" = "$a6_checkout" ] &&
     ! git -C "$a6_checkout" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$a6_checkout" fetch --no-tags --depth 1       https://github.com/HaoZhang1024/simpler-a6.git "$a6_rev" || exit 1
    git -C "$a6_checkout" switch --detach FETCH_HEAD || exit 1
  fi
fi
cd "$a6_checkout" || exit 1
test "$(git rev-parse --show-toplevel)" = "$a6_checkout" && test "$(git rev-parse HEAD)" = "$a6_rev" || exit 1
export PYTHONPATH="$PWD/python:$PWD"
export batch="$PWD/build/hscb-dec11-l2"
mkdir -p "$batch/tmp" || exit 1
export TMPDIR="$batch/tmp"
a6_pin=$(cat pto_isa.pin)
a6_cache="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
if [ ! -e build/pto-isa ] && git -C "$a6_cache" cat-file -e "$a6_pin^{commit}" 2>/dev/null; then
  a6_stage=$(mktemp -d "$TMPDIR/pto-isa.XXXXXX") || exit 1
  git init -q "$a6_stage" || exit 1
  git -C "$a6_stage" fetch --no-tags --depth 1 "$a6_cache" "$a6_pin" || exit 1
  git -C "$a6_stage" switch --detach FETCH_HEAD || exit 1
  mv "$a6_stage" build/pto-isa || exit 1
fi
python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --six-stage-only
~~~

看到 `full_wave_mix_chain: 6 references, prepared` 后，进入上卡步骤。

## 2. 跑一趟六段链 L2

设备 0，WARNING，预热 1 轮、正式 10 轮。机器有 `task-submit` 时在提交端执行。现场使用独占终端时，由终端提供 `TASK_DEVICE=0`。统计和泳道导出在占卡结束后执行。

~~~bash
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0   --case full_wave_mix_chain --pass l2
python3 tests/support/a6_calendar/field_hscb.py report-chain "$batch" --handoffs
cat "$batch/results/full_wave_mix_chain/rebase-summary.md"
~~~

## 本轮回填

贴 `rebase-summary.md` 全文，给出代表泳道和原始结果目录。报告覆盖以下内容。

| 统计表 | 字段 |
| ------ | ---- |
| 真机验收 | 数值、每轮 434 次成员执行、五个 HSCB 阈值、434/434 终点、落核形状 |
| 六段与五条依赖边 | 最慢成员、阶段跨度、段内错峰、前段末次返回到后段首核、后继各成员放行延迟 P50/P95、五处空白合计 |
| #3540 同核交接分项 | 按同核前后任务分组，统计样本数、间隔均值/P50/P95、前驱收尾、后继准备、等输入、其他及未归属。另给最长样本的 task/block、worker 和事件数 |

报告从正式轮中选择最接近核窗口中位数的一轮生成 `swimlane-L2-run*.json`。全部同核交接明细在 `l2-handoffs.json`，原始 trace 留在批次目录。若采集或导出失败，贴 `feedback.json` 的首个错误或转换报错，以及已有摘要。上轮基准五处段间空白合计 **3.548 µs**，段内错峰 **5.183 µs**，L2 核窗口 **12.658 µs**。[12 月 8 日逐边回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md#6-六段链分解对比前版与-011)
