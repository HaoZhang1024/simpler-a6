# A6 日历调度交接 · 1C1V MIX 修复验证

## 本轮回填
## 1. 任务与结论

- **任务**：蓝区 `f3a254a78`（Fix: decode inline MIX arrivals on A6 calendar lanes）+ `5399f8ecb`（README）。验证上一批 `a4b23a4e1` 的 6/8 用例启动回归是否修复，六段链金丝雀先行，通过后同批完成八用例全套采集。
- **结论**：**修复生效，8/8 用例全部通过，24 趟零失败零重查**。上一批挂死的 swa/c2a_full/c1a_reindex/c1a_reuse/六段链/Lowlat 本批全部正常执行，签名（SCHEDULER_TIMEOUT / ready_queue_plus_one=1 observed=0 / 108 核不释放）完全消失。
- **遗留**：小图（链/菱形）存在 **~2–8 µs 固定启动开销回归**（本批未修复，见 §6），mpmd L0 对 12-08 +85%。

## 2. 执行记录

| 步骤                                                | 时间           | 结果                                                         |
| --------------------------------------------------- | -------------- | ------------------------------------------------------------ |
| 第 1 步 checkout+链 prepare                         | 16:47–16:55    | `simpler-a6-suite.HJj28fFz` @f3a254a78 零补丁；UT 标记 `MixLeaderWaitsForPeerOrdinalInInlineAndTableRows` 命中；PTO-ISA `b226bae3f` 自缓存命中；`full_wave_mix_chain: 6 references, prepared` |
| 六段链金丝雀 collect l0+l2                          | 16:57–16:59    | 2 趟过，HSCB 五阈值 + 终点 434/434 + 10 轮 L2 全过           |
| 全套 prepare                                        | 16:59–17:01    | 7 例 + Lowlat 就绪                                           |
| 全套 collect（21 趟标准 + Lowlat normal/l2×3/drop） | 17:01–17:07:49 | 全部 completed，无失败尝试、无重查                           |
| report（OR-Tools 9.15.6755）                        | 17:08:48       | feedback.md 生成                                             |

## 3. feedback.md 全文（回填正文）

本轮实测 `f3a254a780d592618947d9501cf98aceb1d361a3`

# A6 HSCB 日历调度七例

单位 µs，采用正式轮均值。

| 固定切片            | PGO L0 实测 | 零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| ------------------- | ----------: | -------------: | ------------: | -----------------: |
| swa                 |     213.415 |        201.740 |       212.060 |             +0.64% |
| c2a_full            |     357.750 |        337.420 |       354.820 |             +0.83% |
| c1a_reindex         |     366.695 |        352.980 |       365.740 |             +0.26% |
| c1a_reuse           |     327.006 |        309.400 |       321.480 |             +1.72% |
| engram              |     130.454 |        122.620 |       127.360 |             +2.43% |
| full_wave_mix_chain |      13.486 |          3.180 |         8.180 |            +64.86% |
| mpmd_diamond        |       7.406 |          1.700 |         3.700 |           +100.17% |

- c1a_reuse 的零间隙列取已证明下界，可执行上界均值为 310.900 µs，已证明最优 4/5 轮。

| 用例                | Device L0 µs | L2 首核至末核 µs | HSCB 组数 | L0 / L2 正式轮 | 状态     |
| ------------------- | -----------: | ---------------: | --------: | -------------: | -------- |
| swa                 |      243.926 |          217.698 |         3 |         10 / 5 | complete |
| c2a_full            |      389.529 |          364.283 |         7 |         10 / 5 | complete |
| c1a_reindex         |      396.819 |          373.303 |         5 |         10 / 5 | complete |
| c1a_reuse           |      357.423 |          327.890 |         4 |         10 / 5 | complete |
| engram              |      159.951 |          128.256 |         1 |         10 / 5 | complete |
| full_wave_mix_chain |       45.671 |           14.907 |         1 |        10 / 10 | complete |
| mpmd_diamond        |       37.387 |            7.619 |         2 |         10 / 5 | complete |

六段链各处平均间隔（µs） t0->t1 1.176、t1->t2 1.821、t2->t3 0.584、t3->t4 1.016、t4->t5 0.298

## Lowlat 单卡占时回放

- DS4.1 Lowlat · f3a254a780d · Ascend960DT_966B7 · device 0 · PGO off
- 正常 10 轮通过，每轮 30171 条记录、646 包
- L0 AICore / Device 均值 7198.671 / 7235.265 µs
- L2 3 轮，窗口均值 7327.543 µs，每轮 30171 个成员、2233 条依赖，整图 HSCB [8, 8, 8] 组、[3100, 3100, 3100] 条等待满足事件
- O-A → O-B 均值 / P50 / P95 为 0.437 / 0.429 / 0.687 µs，O-B 中观察到 HSCB 等待的交接为 129/129
- O-B 成员 HSCB 等待覆盖 2580/2580，全图等待标签 {"direct_cnt_notify": 50583, "initial_ready": 694, "none": 5022, "periodic_counter": 12497, "ssbuf_mix_release": 21717}
- O-B 各等待标签的成员数 {"direct_cnt_notify": 2580}
- 丢通知通过，来源 1 计数 87/88，缺 5240 条执行记录，8 个块报告超时，末尾清理戳 1030170

## 4. 六段链金丝雀明细（修复验证）

- HSCB 阈值 t1/g0=54、t2/g0=162、t3/g0=216、t4/g0=324、t5/g0=326；**终点 434/434 十轮全过**；正常返回全过；1 种落核形状。
- L2 窗口 14.907 / 14.108；零间隙 3.180；段内错峰 6.444；段间空白合计 4.895（0.816/1.663/0.441/0.881/0.298 P50 逐边）。
- 段跨度：t0 1.865（54 成员）、t1 1.924（108）、t2 1.895（54）、t3 2.149（108）、t4 0.472（2）、t5 1.707（108）。

## 5. 七例 vs 12-08 基线（L0 AICore 均值）

| 用例        |   12-08 |    本批 |          Δ | vs 1µs 模型（12-08 → 本批） |
| ----------- | ------: | ------: | ---------: | --------------------------- |
| swa         | 208.773 | 213.415 |      +2.2% | −0.74% → +0.64%             |
| c2a_full    | 355.058 | 357.750 |      +0.8% | −0.35% → +0.83%             |
| c1a_reindex | 356.305 | 366.695 |      +2.9% | +0.26% → +0.26%             |
| c1a_reuse   | 318.922 | 327.006 |      +2.5% | −0.27% → +1.72%             |
| engram      | 129.540 | 130.454 |      +0.7% | +0.62% → +2.43%             |
| 六段链      |   9.065 |  13.486 | **+48.7%** | +4.92% → +64.86%            |
| mpmd        |   3.993 |   7.406 | **+85.5%** | +10.91% → +100.17%          |

- 四大业务图批间 +0.7%~+2.9%，vs 1µs 模型整体右移 ~1pp 但仍在 ±2% 内；c1a_reindex 模型相对偏差不变（+0.26%）说明是常数项平移。
- **链/菱形（启动占比最大的两例）显著走高**：链 L2 窗口 12.658→14.907（+2.25 µs），mpmd L0 +3.41 µs。回归窗口同上午判断——主线合并（#3588/#3600/#3620）的新启动机制，与 MIX 挂死修复无关（那是另一处 bug）。

## 6. 遗留问题：小图固定启动开销（供蓝区定位）

- mpmd **冷 Host 候选 4.013 ≈ 12-08 L0 3.993**，而本批进程内 L0 = 7.406（冷候选比 L0 快 84.6%）；链冷候选 5.134 比 L0 13.486 快 162.7%。**冷进程单外层日历路径没回归，进程内多日历提交路径加了 ~3–8 µs 固定开销**（mpmd +3.4、链 +8.4 µs 对冷候选）。
- 与上午 a4b23a4e1 部分数据的推断一致（当时 mpmd 6.795、冷候选 3.837）。上午嫌疑（#3588 staged 启动窗口、AICPU 多线程握手分区）仍然成立，建议蓝区对链/mpmd 做一次提交路径的分项计时。
- 四大业务图受同一开销影响但被图长掩盖（+0.7%~+2.9% 批间差与之同量级）。

## 7. Lowlat：通用选链 vs 上午三策略（同卡同 PTO，PGO off，各 3 轮 L2）

| 配置                          |  O-A→O-B 均值 / P50 / P95 | 整图 L2 窗口 |   HSCB 组 | O-B 覆盖                                    |
| ----------------------------- | ------------------------: | -----------: | --------: | ------------------------------------------- |
| 原版 38241575a（GM 路由）     |     1.297 / 1.133 / 2.249 |            — | 7（预测） | 0/43 对观察 HSCB                            |
| B 独立 HSCB（d44da1294）      | **0.318** / 0.304 / 0.408 |       7483.6 |         7 | 43 对                                       |
| C 硬件屏障                    |     1.636 / 1.714 / 1.933 |       7528.1 |         — | —                                           |
| D 组合                        |     1.601 / 1.724 / 1.960 |       7516.4 |         — | —                                           |
| **本批通用选链（f3a254a78）** |     0.437 / 0.429 / 0.687 |   **7327.5** |         8 | **2580/2580 全覆盖**（129/129 对观察 HSCB） |

- **整图窗口 7327.5 优于全部三策略**（对 B −156 µs/−2.1%，对 C −200.6，对 D −188.9）——通用选链虽然投影间隔（0.437）比 B 策略（0.318）慢 37%，但 O-B 全覆盖 + 8 组共享带来了更好的全图流水。
- 对原版 GM 路由：投影间隔 −66%，等待标签从 ssbuf 7,239/periodic 6,345 变为 ssbuf_mix_release 21,717/periodic 12,497，O-B 2,580 成员全部 direct_cnt_notify。
- 对 A5 基准 0.192：投影间隔 2.28×（B 策略 1.65×）。
- 丢通知轮通过（87/88、缺 5,240 条=预期、8 块超时、清理戳 1030170）。

## 8. 环境

- 设备：Ascend960DT_966B7 · device 0（独占，TASK_DEVICE=0），54 AIC + 54 AIV
- CANN 9.3.0（1022）；日志等级 L2=WARNING（ASCEND_GLOBAL_LOG_LEVEL=2，其余日志变量 unset）
- 代码：`f3a254a780d592618947d9501cf98aceb1d361a3`（零补丁）；PTO-ISA `b226bae3f4908b808f460882563df14c4d11b01f`（缓存命中）；OR-Tools 9.15.6755
- checkout：`src/simpler-a6-suite.HJj28fFz`，batch=`build/calendar-mix-check`

## 9. 工件

- 本地：`hscb-suite-20261215-f3a254a78/`（feedback.md、summary.md、rebase-summary.md、comparison.md、collect.log、collect-chain.log、mixfix-artifacts.tar.gz）
- 服务器（保留）：`simpler-a6-suite.HJj28fFz/build/calendar-mix-check/`（全部 attempt feedback.json、grid.json、lowlat 三项）
- 复现：README 第 1/2 段（field_hscb.py prepare --six-stage-only → collect --case full_wave_mix_chain --pass l0 --pass l2 → report-chain → run_suite.py prepare/collect/report）
按下面两段 Bash 执行。先验证六段链 L0、L2 和 HSCB 终点。通过后，同一段命令会接着跑完七个标准用例和 Lowlat，复用已采集的六段链数据。

- 跑完后把 `$batch/feedback.md` 贴在这里，注明设备号、型号、CANN 版本和日志等级。
- 如果六段链失败，就在这里贴版本、失败阶段、第一条报错及前后 5 行。若有 `A6 HSCB:`、`lane reported` 或 `retirement`，各附第一行。脚本在失败处停止，保留采集目录。
- 旧批次 `a4b23a4e1` 的二进制包含错误的 MIX 读取逻辑。本次从第 1 步开始，沿用 CANN、venv 和 PTO-ISA 缓存，使用新的运行库和输出目录。

<!-- 本轮实测从这里开始 -->

等待 A6 实测。

<!-- 本轮实测到这里结束 -->

[故障定位与性能对比](comparison.md) · [a4b23a4e1 黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/5399f8ecbb30f98bd1bf125cc80179fe05f54061/docs/zh-cn/a6-calendar/README.md)

## 测试内容

本批采用 Simpler 主线 `aa7273519` 的日历 runtime 和 A6 54C + 54V 适配。所有用例共用一套 HSCB runtime 和 native runner。Host 根据任务依赖分配计数槽。黄区直接执行，保留现有 CANN、工具链和 Python 环境。

| 用例 | PGO | L0 预热 + 正式 | L2 预热 + 正式 | 额外采集 |
| --- | --- | --- | --- | --- |
| SWA、C2A full、C1A reindex、C1A reuse、Engram、MPMD 菱形 | 开 | 2 + 10 | 2 + 5 | 每例单独启动进程跑 2 轮，记录 Host 候选模型 |
| 六段 MIX 链 | 开 | 1 + 10 | 1 + 10 | 同上，另从 L2 提取五处交接间隔 |
| DS4.1 Lowlat 单卡占时回放 | 关 | 1 + 10 | 0 + 3 | 1 轮漏通知，核验超时和清理 |

七例保持原有 A6 输入、分块和数值校验。Lowlat 沿用 [#3605](https://github.com/hw-native-sys/simpler/pull/3605) 的任务图和占时回放，方便对照上轮。它保留 1,159 个任务、2,233 条依赖、95 个 `sync_start` 和 1,005 个提前派发标记。三轮 L2 都采全图，43 对投影交接只在汇总时筛选。[#3617 的真实模型 kernel](../../../tests/st/a5/host_build_graph/ds4_1_lowlat_1card/README.md) 属于另一套 A5 测试。

## 1. 下载修复版，先构建运行库和六段链

在上次跑通的 A6 checkout 里打开 Bash，加载 CANN 9.3 和原 venv。命令在相邻目录下载 `calendar-cntnotify`，复用已有 PTO-ISA 缓存。新入口会重新生成当前 ABI 的 callable，检查每个 kernel 的指令对齐和签名。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-suite.XXXXXXXX") || exit 1
export a6_checkout
export batch="$a6_checkout/build/calendar-mix-check"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  git rev-parse HEAD
  git grep -q 'MixLeaderWaitsForPeerOrdinalInInlineAndTableRows' -- tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar.cpp
  export PYTHONPATH="$PWD/python:$PWD"
  mkdir -p "$batch/tmp"
  export TMPDIR="$batch/tmp"
  pin=$(cat pto_isa.pin)
  if git -C "$A6_PTO_CACHE" cat-file -e "$pin^{commit}" 2>/dev/null; then
    git init -q build/pto-isa
    git -C build/pto-isa fetch --no-tags --depth 1 "$A6_PTO_CACHE" "$pin"
    git -C build/pto-isa switch --detach FETCH_HEAD
  fi
  python3 -c 'import ortools; print("OR-Tools", ortools.__version__)' || true
  python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --host-arch "$(uname -m)" \
    --six-stage-only --jobs 4 2>&1 | tee "$batch/prepare-chain.log"
)
~~~

看到 `full_wave_mix_chain: 6 references, prepared` 后执行下一段。零间隙求解使用 OR-Tools `9.15.6755`。环境缺少该版本时先采集，之后在装有该版本的环境里运行 `report` 即可补表。

## 2. 验证六段链，通过后自动完成全套采集

保持同一终端。排队执行时默认设备 0，已有独占分配时沿用 `TASK_DEVICE`。有 `task-submit` 的环境先核对下方帮助和设备参数。脚本按用例和采集等级分别提交，合计 24 趟，求解在卡外完成。

~~~bash
(
  set -eo pipefail
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD" TMPDIR="$batch/tmp"
  tool=tests/support/a6_calendar/run_suite.py
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  chain=tests/support/a6_calendar/field_hscb.py
  python3 "$chain" collect "$batch" --device "$device" --case full_wave_mix_chain \
    --pass l0 --pass l2 2>&1 | tee -a "$batch/collect-chain.log"
  python3 "$chain" report-chain "$batch" 2>&1 | tee "$batch/report-chain.log"
  cat "$batch/results/full_wave_mix_chain/rebase-summary.md"
  python3 "$tool" prepare "$batch" --jobs 4 2>&1 | tee "$batch/prepare.log"
  rc=0
  python3 "$tool" collect "$batch" --device "$device" 2>&1 | tee -a "$batch/collect.log" || rc=1
  python3 "$tool" report "$batch" --solver-seconds 20 2>&1 | tee "$batch/report.log" || rc=1
  exit "$rc"
)
~~~

- **完成或部分完成**。回填 `$batch/feedback.md`。某项缺失时，在下方附用例、阶段、第一条错误及前后各 5 行。队列中断时，重复第 2 步会跳过已通过且同版本同卡的采集。设备超时则先回填。
- **只补表**。同一终端执行 `(cd "$a6_checkout" && PYTHONPATH="$PWD/python:$PWD" python3 tests/support/a6_calendar/run_suite.py report "$batch" --solver-seconds 20)`，复用已采集的数据。
- **日志位置**。七例详表在 `$batch/results/summary.md`，逐轮模型在 `$batch/results/<case>/grid.json`。Lowlat 三轮逐对间隔在 `$batch/lowlat/l2/handoffs.json`，各阶段日志在 `$batch/lowlat/{normal,l2,drop}/`。

## 蓝区检查

- 在 1C1V CPU 运行测试中复现了旧版首次 MIX 汇合读取空指针的问题。修正后原测试和序号边界测试通过，覆盖默认计数和两种 GM 读取方式。
- Linux aarch64、CANN 9.3.0 下重新编译 A5、A6，核对 A6 L0 和 L2 产物都含 `ST_HSCB`，六段链脱卡打包通过。333 项 Python 测试及 33 个子测试通过。
- [执行入口](../../../tests/support/a6_calendar/run_suite.py) 会核验同一版本、同一运行库和设备。任一采集失败即停止后续派发。[回归测试](../../../tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar.cpp) 覆盖行内和查表两种同步序号。
