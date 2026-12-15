# A6 日历调度 · DS4.1 Lowlat 单卡回放

本轮在同一张 A6 上运行三项检查，回填本页顶部。重点是 43 次 `proj_o_a_quant → proj_o_b` 交接的实测时间，以及其中有多少次观察到了 HSCB 等待。[A5/A6 调度对比](comparison.md) · [上游 #3605 合入版](https://github.com/hw-native-sys/simpler/commit/f979c1c8b221524588b5d4356a5c17cc39cf9cec)

## 黄区回填区
设备 0（Ascend960DT_966B7，54 AIC + 54 AIV），CANN 9.3.0（1022），WARNING（ASCEND_GLOBAL_LOG_LEVEL=2），PGO 默认（Lowlat 除外）。µs，除注明外为正式轮均值 / P50。

## 0. 批次与代码基线

| 批次            | 日期  | 代码                            | 范围                        | 备注                                                         |
| --------------- | ----- | ------------------------------- | --------------------------- | ------------------------------------------------------------ |
| INFO/WARNING 批 | 12-07 | f377a7cd1（工作树 @153a28c80）  | 七例 L0+L2、格点、Host 候选 | 日志等级不敏感结论（窗口差 ≤1.4%）；格点/Host 候选用 INFO 批 |
| 重基批          | 12-08 | 019cbf428（+现场 2 处构建补丁） | 七例 L0+L2 全量（21 趟）    | 主线 d99a2dcfa 首个完整性能表；PTO-ISA b226bae3f             |
| 六段链 L2       | 12-11 | 6c1a7e3a1（+现场 1 行导出补丁） | 仅六段链 L2（1+10 轮）      | 主线再同步（#3490–#3540）；#3540 同核交接分项首测            |
| Lowlat 批       | 12-15 | 38241575a（零补丁）             | DS4.1 Lowlat 单卡回放三项   | 上游 #3605 移植；本用例 PGO off                              |

## 1. 七例矩阵 · L0/L2（12-08 @019cbf428，最新完整七例）

| 用例                | L0 AICore | L0 Device | L2 窗口 | L0 窗口外 |                  零间隙下界 | 1µs 模型 | AICore vs 1µs |
| ------------------- | --------: | --------: | ------: | --------: | --------------------------: | -------: | ------------: |
| swa                 |   208.773 |   261.209 | 213.112 |       ~50 |                     200.680 |  210.340 |        −0.74% |
| c2a_full            |   355.058 |   407.785 | 360.801 |       ~52 |                     339.840 |  356.300 |        −0.35% |
| c1a_reindex         |   356.305 |   407.869 | 359.952 |       ~52 | 342.360（下界，UB 342.860） |  355.380 |        +0.26% |
| c1a_reuse           |   318.922 |   370.497 | 324.327 |       ~52 |                     309.300 |  319.780 |        −0.27% |
| engram              |   129.540 |   180.733 | 128.981 |       ~49 |                     123.080 |  128.740 |        +0.62% |
| full_wave_mix_chain |     9.065 |    63.237 |  12.658 |       ~53 |                       3.640 |    8.640 |        +4.92% |
| mpmd_diamond        |     3.993 |    52.728 |   4.013 |       ~52 |                       1.600 |    3.600 |       +10.91% |

- 12-07 WARNING 批同口径 L0 AICore：swa 211.163、c2a 361.818、c1a_reindex 357.890、c1a_reuse 321.270、engram 131.813、链 9.873、菱形 3.814 —— 与 12-08 差均在批间波动（±5 µs，小例放大）；四大业务图两批均落在 1µs 模型 ±1% 内。
- 冷 Host 候选（独立进程，vs L0 均值）：swa 217.060（−3.82%）、c2a 389.837（−8.92%）、c1a_reindex 375.636（−5.15%）、c1a_reuse 325.922（−2.15%）、engram 152.392（−15.00%）。

## 2. 六段链 L2 分解演进（窗口 = 零间隙 + 段间空白 + 段内错峰 + 量化）

| 批次（代码）       |         L2 窗口 | 零间隙模型 | 段间空白合计 | 段内错峰 |          量化 | 对 011 Δ窗口 |
| ------------------ | --------------: | ---------: | -----------: | -------: | ------------: | -----------: |
| 011 基线           |           9.886 |      3.020 |        2.521 |    4.088 |         ~0.26 |            — |
| 12-07（f377a7cd1） | 12.183 / 12.014 |      3.740 |        4.046 |    4.087 |         0.310 |        +2.30 |
| 12-08（019cbf428） | 12.658 / 12.601 |      3.640 |    **3.548** |    5.183 |         0.287 |        +2.77 |
| 12-11（6c1a7e3a1） | 13.420 / 13.480 |      3.380 |        4.083 |    5.639 | 0.318（推算） |        +3.53 |

逐边段间空白（t0→t1 / t1→t2 / t2→t3 / t3→t4 / t4→t5）：

| 批次  |     t0→t1 |     t1→t2 |     t2→t3 |     t3→t4 |     t4→t5 |      合计 |
| ----- | --------: | --------: | --------: | --------: | --------: | --------: |
| 12-07 |     0.951 |     1.034 |     0.465 |     1.148 |     0.448 |     4.046 |
| 12-08 | **0.916** | **0.938** | **0.428** | **0.841** |     0.423 | **3.548** |
| 12-11 |     1.117 |     1.045 |     0.447 |     1.087 | **0.386** |     4.083 |

- 12-08→12-11：窗口 +0.762 = 空白 +0.535 + 错峰 +0.456 − 零间隙 0.260 + 量化 +0.031；三项走高超批间波动（≤1.4%），疑与主线 lane 内直调/表打包/默认 PGO 行为面变化相关，供蓝区定位。
- HSCB 证据：四批链均 434 成员/轮、五阈值（54/162/216/324/326）、终点 434/434；落核形状 12-08 起仅 1 种。12-11 轮 HSCB 等待满足事件 217×10=2170，HWTS 前驱/后继 0。

## 3. 六段链 #3540 同核交接分项（12-11 @6c1a7e3a1，4340 样本/10 轮）

| 同一 worker | 样本 |  间隔均值 / P50 / P95 | 前驱收尾 | 后继准备 | 等输入 |
| ----------- | ---: | --------------------: | -------: | -------: | -----: |
| 首行 → t0   |  540 | 0.766 / 0.702 / 1.059 |    0.000 |    0.766 |  0.000 |
| 首行 → t1   |  540 | 3.040 / 3.104 / 3.924 |    0.000 |    1.688 |  1.352 |
| t0 → t1     |  540 | 2.097 / 2.067 / 2.402 |    0.578 |    1.023 |  0.495 |
| t1 → t2     |  540 | 2.312 / 2.279 / 2.719 |    0.640 |    0.691 |  0.981 |
| t1 → t3     |  540 | 4.662 / 4.655 / 5.149 |    0.539 |    3.604 |  0.520 |
| t2 → t3     |  540 | 1.555 / 1.470 / 2.001 |    0.542 |    0.818 |  0.195 |
| t3 → t4     |   20 | 2.113 / 2.064 / 2.493 |    0.567 |    0.916 |  0.630 |
| t3 → t5     | 1060 | 2.790 / 2.846 / 3.333 |    0.524 |    0.709 |  1.556 |
| t4 → t5     |   20 | 1.921 / 1.844 / 2.218 |    0.549 |    0.774 |  0.597 |

- 三分项互斥、样本级精确加和=间隔（0 例外）；"其他及未归属"全为 0。最长样本：run7 worker38 t1[38]→t3[38] 5.410 µs（Prepare 4.406 主导，row setup→dispatch 未括号 3.986）。

## 4. DS4.1 Lowlat 单卡回放（12-15 @38241575a，PGO off）

| 指标                                      |                                                           值 |
| ----------------------------------------- | -----------------------------------------------------------: |
| 图规模                                    |               1,159 任务 / 2,233 依赖 / 30,171 执行 / 646 包 |
| 投影交接 43 对（O-A→O-B）均值 / P50 / P95 |                                     1.297 / 1.133 / 2.249 µs |
| 交接分布 min / max                        |                                             0.399 / 3.075 µs |
| O-B 观察 HSCB 等待的交接                  |      0/43（860 成员：periodic 832 / direct 15 / initial 13） |
| 整图 HSCB                                 |                  7 组 / 282 等待满足 / 终点 hscb_terminal=[] |
| 整图等待标签                              | direct_cnt_notify 14,684 / ssbuf 7,239 / periodic 6,345 / none 1,600 / initial 303 |
| normal 3 轮                               |                       每轮 30,171 记录 0 缺失、88/88、0 超时 |
| drop 漏通知                               | 87/88、缺 5,240 条（=预期）、19 块超时（首批 1–40 内）、清理完成 |

## 5. 明细索引

- 12-07 批（七例 WARNING 主表+辅表）：`hscb-suite-20261207/warn-full-table.md`；L0/L2 明细 `l0-warn-level.md`、`device-wall-warn.md`；INFO 验收 `summary.md`、`a6-calendar-table.md`
- 12-08 批（七例+链分解+冷 Host）：`hscb-suite-rebase-20261208/`（a6-calendar-table.md、summary.md、summary.json、rebase-summary.md）
- 12-11 批（链 L2+#3540 分项）：`hscb-suite-dec11-l2/`（rebase-summary.md、l2-handoffs.json、swimlane-L2-run6.json）
- 12-15 批（Lowlat）：`hscb-lowlat-20261215/`（lowlat-table.md、l2-handoffs.json、三项 feedback.json+console.log）
- 回执：`feedback-2026-12-07-hscb-suite-a6.md`、`feedback-2026-12-07-hscb-suite-followup.md`、`feedback-2026-12-08-hscb-rebase.md`、`feedback-2026-12-11-hscb-dec11-l2.md`、`feedback-2026-12-15-hscb-lowlat.md
待回填。把第 2 步生成的 `$batch/feedback.md` 六行摘要贴在这里。若有失败，填执行项、首条错误和已通过的项即可。保留黄区的 `feedback.json`、`console.log`、`l2/handoffs.json` 和原始泳道，便于离线分析。

## 1. 下载和准备

从前一次能跑 A6 的 Simpler 仓库根目录开始，使用已加载 CANN 9.3、已激活 venv 的 Bash 终端。下面的命令在旧目录旁新建本次目录，复用现有 Python、CMake、Ninja 和 PTO-ISA。它只编译 HSCB 运行库、单卡用例及辅助工具。脚本核验 54C + 54V 配置所需的编译产物，运行时再核验核数。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
export a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-lowlat.XXXXXXXX")
export batch="$a6_checkout/build/lowlat"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD"
  mkdir -p "$batch/tmp"
  export TMPDIR="$batch/tmp"
  pin=$(cat pto_isa.pin)
  if git -C "$A6_PTO_CACHE" cat-file -e "$pin^{commit}" 2>/dev/null; then
    git init -q build/pto-isa
    git -C build/pto-isa fetch --no-tags --depth 1 "$A6_PTO_CACHE" "$pin"
    git -C build/pto-isa switch --detach FETCH_HEAD
  fi
  python3 tests/support/a6_calendar/lowlat.py prepare "$batch"
)
~~~

看到 `Ready ... 1159 tasks, 30171 executions, 43 projection pairs` 后，在同一终端继续。若准备被中断，可在本次目录重用相同的 `$batch` 执行 `prepare`。

## 2. 同卡运行并汇总

| 执行项 | 内容 | 核验 |
| ------ | ---- | ---- |
| `normal` | L0 连续 3 轮，每轮换 tag 并清空计数 | 每轮 30,171 条执行记录、646 个包、计数快照和复位 |
| `l2` | 单独运行 1 轮，采集泳道和依赖 | 2,233 条边、95 个同步起跑任务、43 对投影交接和 HSCB 事件 |
| `drop` | 单独运行 1 轮，保留首包，只跳过来源 1 的第一次 Mesh 通知 | 计数 87/88，缺 5,240 条 Mesh 执行记录，首批 1 至 40 个块报告超时，末尾清理完成 |

默认设备 0。在原独占终端使用已有的 `TASK_DEVICE`。有任务队列时每项各提交一次，沿用相同设备号。三个结果都保留在本次目录中。已通过项可跳过，若需重跑某项，先在黄区给该项旧目录改名留存。

~~~bash
(
  set -eo pipefail
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD"
  export TMPDIR="$batch/tmp"
  tool="$PWD/tests/support/a6_calendar/lowlat.py"
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?use an allocated A6 device}" = "$device"
  fi
  for pass in normal l2 drop; do
    if [ -f "$batch/$pass/feedback.json" ] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["passed"] else 1)' "$batch/$pass/feedback.json"; then
      continue
    fi
    if command -v task-submit >/dev/null; then
      printf -v cmd '%q ' "$(command -v python3)" "$tool" "$pass" "$batch"
      task-submit --device "$device" --env ASCEND_HOME_PATH --env ASCEND_OPP_PATH --env LD_LIBRARY_PATH --env PYTHONPATH --env ASCEND_GLOBAL_LOG_LEVEL --run "$cmd"
    else
      python3 "$tool" "$pass" "$batch"
    fi
  done
  python3 "$tool" report "$batch"
)
~~~

## 3. 怎样看结果

[任务表](../../../tests/support/a6_calendar/lowlat_1card/schedule.csv) 与上游一致，保留 1,159 个任务、2,233 条依赖、原 block 数和 1,005 个提前派发标记。[调度入口](../../../tests/support/a6_calendar/lowlat_1card/schedule.cpp) 将 MIX 从 1C2V 映射到 1C1V，Vector 取两个原始占时预算的较大值。145 个 60 或 64 块的 Vector 任务允许分批执行。95 个 `sync_start` 任务各用 20 或 32 个 MIX 块。

[单卡通信](../../../tests/support/a6_calendar/lowlat_1card/vector.cpp) 在本卡 GM 上执行 `TPUT`、`TNOTIFY` 和 `TTEST`，模拟七个对端。丢通知时各块共享一轮的超时状态。业务计算用原始角色的时长模拟，通信计入占时。结果用于分析调度与本地同步，跨卡链路延迟和模型精度另测。

[native-runner](../../../tests/support/a6_calendar/swa/runner.cpp) 在本用例的 `ChipWorker::init` 关闭在线 PGO。[L2 统计](../../../tests/support/a6_calendar/lowlat.py) 对每对任务取 O-B 的 20 个 Cube 块中最早的开始时刻，减去 O-A 的 16 个 MIX 块共 32 个执行成员中最晚的返回时刻。均值、P50、P95 都在同一轮的 43 对上统计。P95 取升序第 41 个数。

蓝区用这份图和当前 Host 代码离线排表，得到 108 个 worker、7 个 HSCB 组。43 个 O-A 的累计槽都与多前驱汇合的生产者共用，[绑定逻辑](../../../src/a5/runtime/host_build_graph/host/calendar_bind.cpp) 将这些槽留在 GM。黄区以实际 L2 为准。`hscb_waits` 统计整图的等待满足事件，`projection_hscb_pairs` 只统计 O-B 有 `hscb_wait_satisfied` 记录的交接对数。若后者为 0，按当前排表下的交接时间记录，保留这一结果。`direct_cnt_notify` 是通用等待标签，具体通路看组号和阈值。

## 蓝区验证与历史记录

蓝区在 Linux aarch64、CANN 9.3 和 PTO-ISA `b226bae3f` 上完成脱卡编译。三项用例的 callable 都已核过两类 kernel、入口参数和同步返回声明。A6 Python 测试 110 项通过，1 项可选 OR-Tools 测试跳过。原六段链准备和 callable 组装测试通过。CPU 模拟验证了正常三轮、独立一轮和漏通知时的执行记录、数据包与计数。设备时延及 HSCB 等待数据取自黄区实测。

[12 月 11 日六段链命令与交接记录](https://github.com/HaoZhang1024/simpler-a6/blob/373f24beb68bb75b0b230a553525df480d43fe89/docs/zh-cn/a6-calendar/README.md) · [六段链 L2 原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md) · [12 月 8 日七例原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)
