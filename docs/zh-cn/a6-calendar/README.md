# A6 日历调度交接 · 七个标准用例和 Lowlat

## 本轮回填
- **任务**：README「A6 日历调度交接 · 七个标准用例和 Lowlat」（a4b23a4e1，统一入口 run_suite.py，24 趟）
- **代码**：a4b23a4e1176b5aa175ee8d26f3c14aa3262c043（零本地补丁；含主线大合并 a936a77d9/b3c5c137a，基线上游 aa7273519，**首次带入 #3588/#3600/#3620**）
- **设备**：device 0，Ascend960DT_966B7（54C+54V），CANN 9.3.0（1022），WARNING，PTO-ISA b226bae3f，OR-Tools 9.15.6755 可用
- **执行**：2026-12-15 15:44–16:20（prepare 通过；collect 24 趟中 10 趟完成、8 趟失败、6 趟因首项失败跳过；report/feedback.md 正常生成）
- **结论**：**engram、mpmd_diamond 两例完整通过；swa、c2a_full、c1a_reindex、c1a_reuse、六段链、Lowlat 六例在第一轮设备启动即失败**（AICORE 全体零进度，20 秒 watchdog 超时）。确定性复现、与采集层级无关——**疑似 merge 引入的启动路径回归**，本机上午 d44da1294 同卡同例全部正常。

## 1. 完成部分（仅 2/8 用例）

| 用例         | L0 AICore 均值/P50 | L0 Device |   L2 窗口均值/P50 | HSCB 组数 |       vs 12-08 L0 |
| ------------ | -----------------: | --------: | ----------------: | --------: | ----------------: |
| engram       |  130.486 / 130.272 |   159.513 | 129.388 / 128.909 |         1 |  +0.7%（129.540） |
| mpmd_diamond |      6.795 / 6.881 |    36.733 |     7.896 / 8.028 |         2 | **+70%（3.993）** |

- mpmd 的冷 Host 候选 outer=3.837（与 12-08 旧实测吻合）→ 设备端多出 ~2.8 µs 疑似**新启动机制的固定开销**（engram +0.95 µs 被 130 µs 图长掩盖）；供蓝区参考，非本回执主要问题。
- 两例 ideal（冷 Host 候选）均完成；零间隙求解正常（engram 下界 122.760、mpmd 1.760）。

## 2. 失败清单（全部同一签名）

| 用例                | 成员数 | 失败趟                      | supervisor 关键行                                      |
| ------------------- | -----: | --------------------------- | ------------------------------------------------------ |
| full_wave_mix_chain |    434 | l0（l2 跳过）               | `ready_queue_plus_one=1 sink=5 target=434 observed=0`  |
| c1a_reuse           |    466 | l0（l2 跳过）               | 同签名（target 各异）                                  |
| c1a_reindex         |    615 | l0（l2 跳过）               | 同签名                                                 |
| swa                 |    645 | l0 + **手动补测 l2 均失败** | `ready_queue_plus_one=1 sink=26 target=386 observed=0` |
| c2a_full            |    654 | l0（l2 跳过）               | 同签名                                                 |
| Lowlat normal       | 30,171 | normal（l2/drop 跳过）      | 同签名（--disable-pgo 也失败）                         |

**通过/失败分界**：≤160 成员过、≥434 成员挂——mpmd(4)、engram(160) 过；链(434)起全挂。

## 3. 第一条错误及前后文（链 l0，README 要求格式）

host.2957653.log（前后各 5 行摘录）：

```
[ERROR] sync_stream_pair: [device_runner_base.cpp:4573] aclrtSynchronizeStreamWithTimeout (AICPU) failed: 507018
[ERROR] sync_stream_pair: 507018 ACL_ERROR_RT_AICPU_EXCEPTION - an AICPU task raised an exception
[ERROR] sync_stream_pair: ACL error hint: ... Grep the host log for 'orch_error_code=' / 'sched_error_code=' / 'sub_class=' ...
[ERROR] sync_stream_pair: ACL recent error message: ... Execution_Error_Event_Synchronize_Timeout(EE1026):
        Event (event_id=2) synchronization timeout. ... The timeout interval is 20 ms, device_id=0.
[ERROR] log_run_failure: Run device failure: device=0 rc=507018 generation=1 dispatch_id=0
[ERROR] recover_device_or_mark_unusable: AICore error 507018: bounded device drain failed: 507015 (force reset will follow in finalize)
[ERROR] operator(): device fault reported: device_id=0 stream_id=60 task_id=13 error_code=507015
```

device-0 日志（AICPU 侧，距任务下发 ~20 秒）：

```
15:53:58.166 percounter_supervise "[supervisor.h:414] A5 HBG calendar: no progress; 0 of 1 completion credits observed, 0 deferred completions outstanding"
15:53:58.166 percounter_supervise "[supervisor.h:430] A6 HSCB: ready_queue_plus_one=1 sink=5 target=434 observed=0"
15:54:19.166 finish_shutdown_partition "[aicore_lifecycle.cpp:389] AICore retirement: core 86 not released"   ← 共 108 核全部 not released
```

宿主侧伴随：`Observed runtime status: -100 (shared scheduler header not read) error=SCHEDULER_TIMEOUT`。

## 4. 失败模式定性

1. **确定性**：swa l0 手动复跑（EXP1，16:18）同样失败、同签名；
2. **层级无关**：swa l2 手动补测（EXP2，16:19）同样失败——不是 L0/L2/profiling 差异；
3. **PGO 无关**：七例 PGO on 失败，Lowlat normal --disable-pgo 也失败；
4. **规模阈值**：≤160 成员过 / ≥434 成员挂（分界在 160–434 之间，待定位精确边界）；
5. **首轮即死**：run0 只有 source-task-map.txt，无任何执行记录；不是跑挂而是**没跑起来**。

## 5. 证据链与回归窗口

- Worker 0（Cube）**起来了**：`hscb_groups_ready=1` 是 worker 0 完成 HSCB 组初始化后发布的队列号（calendar_hscb.h:104，`get_acsqid()+1`）；但此后全图**零进度**（进度指纹两次扫描不变）。
- 其余 107 worker 未产生任何执行；关闭时 108 核全部无法退休（`not released`）。
- **本机当天上午 d44da1294**：B/C/D Lowlat 三组 9 轮全过（30171 成员/轮）、12-08 七例全过——同卡同环境。回归窗口锁定在 **d44da1294 → a4b23a4e1 之间的主线合并**（a936a77d9「sync the main calendar」+ b3c5c137a，含上游 #3588 预绑定/launch window、#3600 Core 启动报告退休、#3620 worker admission 与 ordered launch）。

## 6. 代码侧线索（黄区阅读结论，供蓝区定位）

1. **AIV 启动通路重构**（lane_loop.h:965 起）：新设计「The AIC relays START but never EXIT」——Cube 收到 START 后经 SSBUF `cluster->start[]` 中继给同簇 Vector，AIV 改为轮询该 inbox（每 64 次才直读 SRAM 广播字）。A6 是 1C1V（`PLATFORM_AIV_CORES_PER_BLOCKDIM==1`，仅 start[0]），与上游 A5 1C2V 拓扑不同——**中继地址/子块寻址在 A6 上是否正确存疑**。
2. **staged 启动窗口**（#3588）：`percounter_stage_launch_window` + `percounter_prefetch_arguments(window.calls[0].arguments)` + START 即 `percounter_issue_window`——若某 lane 的窗口/绑定无效会静默挂死。
3. **AICPU 多线程握手分区**（aicore_lifecycle.cpp）：teardown gates 由全量 memset 改为 leader/peer 分段清零 + idle callback。
4. **旁证**：通过的两例疑为纯 Cube 负载（mpmd 4 成员、engram 原 3 kernel）——若确认，强烈指向 AIV 启动路径（待蓝区核实两例的 worker 构成）。

## 7. 已做验证实验

| 实验                 | 结果                     |
| -------------------- | ------------------------ |
| EXP1 swa l0 手动复跑 | 确定性失败，同签名       |
| EXP2 swa l2 手动补测 | 同样失败（排除层级因素） |

## 8. 现场保留与复跑指引

- checkout `/npu/machine/z00880344/a6-swa-port/src/simpler-a6-suite.Y9wamRMP`（a4b23a4e1）与 batch `build/calendar-suite` 完整保留（含全部 attempt 目录与设备日志）。
- 本地归档：`hscb-suite-20261215-a4b23a4e1/`（evidence.tar.gz：feedback.md+三份日志+全部 attempt feedback.json；first-failure-chain-l0.tar.gz：链 l0 首失败完整 native 现场）。
- 蓝区修复后：同目录重跑 step 2 即可，`collect` 会跳过已通过且同版本同卡的采集（engram/mpmd 不重测），仅补失败项。

## 9. 环境

device 0（独占，TASK_DEVICE=0）、WARNING（ASCEND_GLOBAL_LOG_LEVEL=2）、CANN 9.3.0（1022）、venv cmake 4.4.5、OR-Tools 9.15.6755、PTO-ISA b226bae3f（复用 12-15 批缓存）。prepare 一次通过（`Ready: 7 standard cases + Lowlat`）
黄区执行下方两段 Bash。完成后把 `$batch/feedback.md` 全文贴在这里。另写一行设备型号、设备号、CANN 版本和实际日志等级。原始日志、二进制和泳道留在黄区。

<!-- 本轮实测从这里开始 -->

等待 A6 实测。

<!-- 本轮实测到这里结束 -->

[性能对比和历史数据](comparison.md) · [上轮三组对照和早期回执](https://github.com/HaoZhang1024/simpler-a6/blob/14fa3d63c823736143654e45e3f30503db5a6b1c/docs/zh-cn/a6-calendar/README.md)

## 测试内容

本批采用 Simpler 主线 `aa7273519` 的日历 runtime 和 A6 54C + 54V 适配。所有用例共用一套 HSCB runtime 和 native runner。Host 根据任务依赖分配计数槽。黄区直接执行，保留现有 CANN、工具链和 Python 环境。

| 用例 | PGO | L0 预热 + 正式 | L2 预热 + 正式 | 额外采集 |
| --- | --- | --- | --- | --- |
| SWA、C2A full、C1A reindex、C1A reuse、Engram、MPMD 菱形 | 开 | 2 + 10 | 2 + 5 | 每例单独启动进程跑 2 轮，记录 Host 候选模型 |
| 六段 MIX 链 | 开 | 1 + 10 | 1 + 10 | 同上，另从 L2 提取五处交接间隔 |
| DS4.1 Lowlat 单卡占时回放 | 关 | 1 + 10 | 0 + 3 | 1 轮漏通知，核验超时和清理 |

七例保持原有 A6 输入、分块和数值校验。Lowlat 沿用 [#3605](https://github.com/hw-native-sys/simpler/pull/3605) 的任务图和占时回放，方便对照上轮。它保留 1,159 个任务、2,233 条依赖、95 个 `sync_start` 和 1,005 个提前派发标记。三轮 L2 都采全图，43 对投影交接只在汇总时筛选。[#3617 的真实模型 kernel](../../../tests/st/a5/host_build_graph/ds4_1_lowlat_1card/README.md) 属于另一套 A5 测试。

## 1. 下载并脱卡构建

在上次跑通的 A6 checkout 里打开 Bash，加载 CANN 9.3 和原 venv。命令在相邻目录下载 `calendar-cntnotify`，复用已有 PTO-ISA 缓存。新入口会重新生成当前 ABI 的 callable，检查每个 kernel 的指令对齐和签名。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-suite.XXXXXXXX") || exit 1
export a6_checkout
export batch="$a6_checkout/build/calendar-suite"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  git rev-parse HEAD
  test -f tests/support/a6_calendar/run_suite.py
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
  python3 tests/support/a6_calendar/run_suite.py prepare "$batch" --jobs 4 2>&1 | tee "$batch/prepare.log"
)
~~~

看到 `Ready: 7 standard cases + Lowlat` 后执行下一段。零间隙求解使用 OR-Tools `9.15.6755`。环境缺少该版本时先采集，之后在装有该版本的环境里运行 `report` 即可补表。

## 2. 同卡执行并汇总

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
  rc=0
  python3 "$tool" collect "$batch" --device "$device" 2>&1 | tee -a "$batch/collect.log" || rc=1
  python3 "$tool" report "$batch" --solver-seconds 20 2>&1 | tee "$batch/report.log" || rc=1
  exit "$rc"
)
~~~

- **完成或部分完成**。回填 `$batch/feedback.md`。某项缺失时，在下方附用例、阶段、第一条错误及前后各 5 行。任务中断后保留目录，重复第 2 步会跳过已通过且同版本同卡的采集。
- **只补表**。同一终端执行 `(cd "$a6_checkout" && PYTHONPATH="$PWD/python:$PWD" python3 tests/support/a6_calendar/run_suite.py report "$batch" --solver-seconds 20)`，复用已采集的数据。
- **日志位置**。七例详表在 `$batch/results/summary.md`，逐轮模型在 `$batch/results/<case>/grid.json`。Lowlat 三轮逐对间隔在 `$batch/lowlat/l2/handoffs.json`，各阶段日志在 `$batch/lowlat/{normal,l2,drop}/`。

## 蓝区已检查

- Linux aarch64、CANN 9.3.0、PTO-ISA `b226bae3f`。A5 和 A6 的 Host、AICPU、AICore 脱卡编译通过。七个标准用例和 Lowlat 共用同一份 A6 运行库和 runner，八份 callable 均通过布局检查。
- 旧 SWA 包缺少 kernel 指令对齐值，按当前设备注册要求检查时失败。将 ELF 中的对齐值写入 callable 后，八例通过同一检查。重复执行 `prepare` 可以使用本轮已有产物。
- 反汇编核对 A6 L0 和 L2，AIC、AIV 均包含 `ST_HSCB`，最终链接的设备镜像和用例包内镜像一致。Host 完整 Lowlat 图检查得到 8 组 HSCB、860 个 O-B 等待成员。
- 332 项 Python 测试及 33 个子测试、7 项 C++ 日历测试通过。覆盖 1C1V 落核、独立依赖和多前驱汇合、泳道转换、三轮统计、调度模型与结果表。

[统一入口](../../../tests/support/a6_calendar/run_suite.py) 校验共用的运行库、runner 和输入版本。[排表](../../../src/a5/runtime/host_build_graph/host/calendar_image.cpp) 只读任务与依赖，普通调用和预绑定调用共用[完成通知](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h)。[Lowlat 汇总](../../../tests/support/a6_calendar/lowlat.py) 按成员核验 HSCB 事件。硬件上的实际等待路径、校验结果和时间以上方回填为准。
