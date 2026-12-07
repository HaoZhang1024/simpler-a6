# A6 HSCB 日历调度 · 黄区执行与回填
对应 `f377a7cd1`（"Support: measure A6 HSCB calendars against scheduling bounds"）新增的七例测量套件，黄区首次执行。**7/7 用例、21/21 趟（l0/l2/ideal）全部通过**，数值校验、HSCB 等待证据、六段链终点 434→434（10/10 轮）全数成立。

- 设备：Ascend960DT_966B7，逻辑卡 0，54 AIC + 54 AIV，CANN 9.3.0（1022）
- revision：`f377a7cd10d3...`（worktree `/npu/machine/z00880344/a6-swa-port/src/simpler-a6-hscb-20261207`，detach）；pto_isa `01439aa71c1affc1751d60efa55324978bcfc533`（本地 build/pto-isa 预置，免外网）
- 工具链：venv python 3.11.14 + venv ninja 1.13.2 + ortools 9.15.6755（mirrors.tools.huawei.com 安装）；prepare ~6 min（jobs=8），collect 21 趟 × ~16 s，report 30 s/轮求解
- 采集口径：六段链 L0/L2 预热 1 + 正式 10；其余六例预热 2、L0 10 轮、L2 5 轮；ideal 冷进程 0+2

## 1. 结论速览

| 项               | 结果                                                         |
| ---------------- | ------------------------------------------------------------ |
| 七例 L0/L2/ideal | **全部 completed**，无不成功 attempt，无 recheck 失败        |
| HSCB 证据        | 六段链 verified chain（10/10 轮 terminal 434→434）；其余六例 waits observed（组/阈值/终态水位全过） |
| 六段链 L2 窗口   | 12.499 / 12.494 µs（均值/P50），对比 011 参考 9.886/9.900 **+2.6 µs** |
| 格点调度界       | 三小例证明最优（链 +12.83%、菱形 +13.51%、engram −0.52%）；**四大例 unavailable（依赖解析问题，非求解超时）** |
| L0 Device 口径   | **统计无 bug**（AICPU 整轮墙钟，按设计另列）；但每轮固定生命周期开销 ~443–518 µs，比同事 011 版（~140 µs）**大 3.5×** |

## 2. 七例性能（L0/L2，µs，均值 / P50）

| 用例                                    |         L0 AICore |         L0 Device |    L2 kernel window | HSCB 证明（组数 / 等待数 / 终态）           |
| --------------------------------------- | ----------------: | ----------------: | ------------------: | ------------------------------------------- |
| full_wave_mix_chain（六段链，434 成员） | **9.974 / 9.845** | 527.825 / 544.146 | **12.499 / 12.494** | verified chain，1 组 / 5 等待 / 434→434 ×10 |
| mpmd_diamond                            |     4.245 / 4.423 | 493.153 / 514.293 |       4.678 / 4.899 | 2 组 / 4 等待 / 2→2 ×5                      |
| engram                                  | 126.475 / 126.581 | 569.804 / 571.263 |   126.767 / 126.870 | 1 组 / 2 等待 / 160→160 ×5                  |
| swa                                     | 210.937 / 210.561 | 720.194 / 743.829 |   215.291 / 215.019 | 3 组 / 13 等待 / 386→386 ×5                 |
| c2a_full                                | 358.373 / 358.544 | 811.720 / 831.413 |   366.819 / 367.016 | 7 组 / 26 等待 / 201→201 ×5                 |
| c1a_reindex                             | 359.888 / 359.918 | 835.990 / 837.797 |   365.384 / 365.506 | 5 组 / 19 等待 / 374→374 ×5                 |
| c1a_reuse                               | 319.597 / 319.433 | 798.179 / 796.173 |   327.560 / 327.687 | 4 组 / 13 等待 / 257→257 ×5                 |

## 3. 六段链 011 对比（本仓回填 comparison.md 待测列）

| 指标，µs                 |        A5 · 011 | A6 HSCB · 011 参考（ec1aefde9） | **本仓 A6 HSCB · 本轮** |
| ------------------------ | --------------: | ------------------------------: | ----------------------: |
| 物理核，每轮成员数       |    32C+64V，386 |                    54C+54V，434 |            54C+54V，434 |
| AICore L0 均值           |          11.070 |                           8.329 |               **9.974** |
| Device L0 均值           |          60.539 |                         148.470 |             **527.825** |
| L2 窗口均值 / P50        | 11.936 / 11.988 |                   9.886 / 9.900 |     **12.499 / 12.494** |
| 逐段零间隔 / 加五次 1 µs |   3.680 / 8.680 |                   3.020 / 8.020 |       **3.840 / 8.840** |
| 段内错峰之和             |           4.685 |                           4.088 |               **3.775** |
| 五次段间空白之和         |           3.283 |                           2.521 |               **4.571** |

六段链窗口差 +2.61 µs 的构成：**业务核变重 +0.82**（零间隔 3.020→3.840，PTO-ISA 01439aa71 重编）＋ **段间空白 +2.05**（2.521→4.571）− 段内错峰改善 0.31（4.088→3.775）。

逐边交接（均值 / P50，µs）：t0→t1 1.127/1.170，t1→t2 1.219/1.179，t2→t3 0.523/0.465，t3→t4 1.247/1.180，t4→t5 0.454/0.453；前段最后 finish→后继起点 P50：1.498 / 1.572 / 0.975 / 1.265 / 0.640。

另注：本仓旧版 `114bb0942`（pto d5008d76）三轮段间空白为 10.994 / 6.946 / 11.169 µs，本轮 4.571 已大幅改善，但尚未达到 011 参考的 2.521。

## 4. 格点调度界与冷进程 Host 候选

| 用例                                     |    固定 1 µs 模型 |  L0 vs 1 µs |    零间隔上下界 | 最优/有界/总轮 | 状态                         |
| ---------------------------------------- | ----------------: | ----------: | --------------: | -------------: | ---------------------------- |
| full_wave_mix_chain                      |     8.840 / 8.800 | **+12.83%** |     3.840–3.840 |       10/10/10 | optimal                      |
| mpmd_diamond                             |     3.740 / 3.700 | **+13.51%** |     1.740–1.740 |          5/5/5 | optimal                      |
| engram                                   | 127.140 / 127.000 |  **−0.52%** | 122.460–122.460 |          5/5/5 | optimal（L0 反超 1 µs 模型） |
| swa / c2a_full / c1a_reindex / c1a_reuse |                 — |           — |               — |          0/0/5 | **unavailable**              |

冷进程 Host 候选（零间隔 / 1 µs 最优候选 vs L0）：六段链 5.651 / 10.651（+76.50% / −6.36%）；菱形 4.594 / 6.594（−7.59% / −35.62%）；engram 152.265 / 156.265（−16.94% / −19.06%）；swa −2.40% / −6.71%；c2a_full −8.76% / −11.47%；c1a_reindex −3.41% / −6.18%；c1a_reuse −2.02% / −4.72%（大六例 L0 均好于最优 Host 候选）。

## 5. L0 Device 口径分析（回应"统计方式是否有问题"）

**统计无 bug，是口径定义**：

- `l0_samples`（hscb_pair.py:56）从 host 日志 `[STRACE]` span 取数：`aicore_us` = `chip.run.runner_run.aicore_wall`，`device_us` = `chip.run.runner_run.device_wall`，每轮强制 `0 < aicore ≤ device`，21 趟全过。
- `device_wall` = **AICPU 侧整轮墙钟**（`AicpuPhase::RunWall` slot 0，device_phase.h:49 注释 "legacy device_wall pair"；c_api_shared.cpp:1052 发射）。AICPU 热路径不写日志，用 sys-counter 事后戳回 host 缓冲，硬件时钟无观测误差。含 Preamble（init+亲和门）、SO dlopen、GraphBuild、AICore 执行尾+drain（PostOrch）等全部生命周期。
- comparison.md:35 设计原话："**Device wall 另列，避免把生命周期和退出时间算进核间调度**"。A5 011 同口径（11.070→60.539，5.5×）。

**但 ~500 µs 固定开销是真实的、且比 011 变大 3.5×**：

- 七例 overhead（Device−AICore）443.3–517.9 µs，与用例大小无关 → 纯每轮生命周期常量；六段链每轮 aicore 稳定 9.5–10.7 µs，device 抖动 428–588 µs（±15%）。
- 同事 011（ec1aefde9）overhead ≈ 140 µs；A5 011 ≈ 50 µs。本版 ~450–520 µs 是**版本特性，不是平台固有**。
- 定位手段已设计但未生效：新 runtime 定义了 9 个 `device_wall.<phase>` 子相位（preamble/so_load/graph_build/config_validate/arena_wire/sm_reset/post_orch/orch/sched，device_phase.h），但**本轮 L0 host 日志只有 TOTAL，子相位未发射**（kPhases 表在 sim 路径 c_api_shared.cpp:1059；板端只发 legacy 对）。

**与同事 011 差别的三层来源**（comparison.md 已注明"不同版本的业务成员和 runtime，按批次单列"）：

| 层       | 011 参考                                      | 本轮                                                         | 影响                                            |
| -------- | --------------------------------------------- | ------------------------------------------------------------ | ----------------------------------------------- |
| 代码基线 | 同事独立分支（mihudaner/simpler-a6@920161d8） | 日历合入主线 dbdf8dd1b + bootstrap_worker_limits 空闲核适配，runtime/runner 全重编 | 每轮生命周期 140→~450-520 µs（Device 差异主因） |
| PTO-ISA  | 旧 pin                                        | 01439aa71                                                    | 业务核重编变重，零间隔 +0.82 µs                 |
| 交接路径 | 011 实现                                      | 合并版实现                                                   | 段间空白 +2.05 µs                               |

（同事仓需认证，raw/clone 均不可达，暂无法取其 pto_isa pin 与逐边分布对齐。）

## 6. 给蓝区的建议（按优先级）

1. **板端补发 `device_wall.<phase>` 相位标记**：sim 侧 kPhases 表已齐，板端只发 legacy RunWall 对。补上后可直接定位 ~500 µs 生命周期落在 preamble/so_load/graph_build/sm_reset/post_orch 哪一段，判断主线合并引入的开销来源。
2. **修四大例格点 unavailable**：swa/c2a_full/c1a_reindex/c1a_reuse 的 grid.json 记录 `fixed_worker_1us: "Dependency edge refers to an unknown task"`、zero_gap 同样 unavailable。已排除求解时间因素（`--solver-seconds 300` 重跑结果不变），是 L2 trace 依赖边解析问题，请查 grid_bounds 对大用例 ALLOCATE/DUMMY 记录的处理。
3. **回填**：README"本轮黄区回填"现仍为待回填，本回执 §2–§4 数据可直接回填 comparison.md 的"本仓 A6 HSCB · 本轮"列。
4. **对齐 011**：请提供 011 参考版本的 pto_isa pin 与逐边交接分布（首/P50/P95），确认 +2.05 µs 段间空白差来自 runtime 版本还是配置。
5. **Device 列仅作生命周期监控**：调度结论以 AICore 列为准（口径文档本意）。

## 7. 复现命令

```bash
# 检出（或 git worktree add <dir> --detach f377a7cd1）
cd /npu/machine/z00880344/a6-swa-port/src/simpler-a6-hscb-20261207
source /npu/cann/1022/cann-9.3.0/set_env.sh
export PATH=/npu/z00880344/venv/bin:$PATH
export PYTHONPATH="$PWD/python:$PWD"
batch="$PWD/build/hscb-limits-20261207"
python3 tests/support/a6_calendar/field_hscb.py prepare  "$batch" --jobs 8
TASK_DEVICE=0 python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0
python3 tests/support/a6_calendar/hscb_suite_report.py   "$batch/results" --solver-seconds 30
```

## 8. 归档

- 本地：`D:\A6-PORT\bluezone-1203\hscb-suite-20261207\`（summary.md / summary.json / results.tgz 6.7 MB，含全部 21 趟 trace）
- 服务器：`src/simpler-a6-hscb-20261207/build/hscb-limits-20261207/results/`（113 MB 原始数据 + prepared 包，可增量复跑 collect）
本轮回答一个问题：在 A6 的 54 个 AIC 和 54 个 AIV 上，同一份业务计算用 HSCB 交接，实际日历离本机可达到的排表时间还有多少？先用六段链拆出五次交接，再用 SWA 等真实任务图看这部分开销在整图中占多少。A5 沿用已发布数据。12 月 7 日现场确认，本平台可用的跨 AICore 通知是 HSCB GroupSync，A5 式对端 DMB 基线已结项。[性能对比与模型定义](comparison.md) · [12 月 7 日现场回执](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/README.md)

| 步骤 | 在哪里做 | 交付结果 |
| ---- | -------- | -------- |
| 1. 准备七个用例 | 黄区 x86_64 宿主，CPU | 本次 HSCB 运行库、七份 A6 callable、输入与校验数据各自匹配 |
| 2. 采三个批次 | 同一台 A6、同一张卡 | L0 计时，L2 核与交接记录，另起进程采 Host 候选排表 |
| 3. 生成并回填 | 黄区 CPU | 将生成的 `summary.md` 贴到本文末尾。原始 trace 和逐轮 JSON 留在黄区 |

蓝区已将日历移到 Simpler 主线 `dbdf8dd1b`，PTO-ISA 为 `01439aa71`。A6 保留 1C1V 的核映射和 HSCB 分组。针对上游新增的空闲核快速退出逻辑，保留了负责初始化 HSCB 的 AIC worker 0，即使业务只用 AIV 也能启动。蓝区用 CANN 实际编译了 Host、AICPU、AICore、dispatcher 和 native-runner，七份用例均通过离线组包检查。黄区负责检验新版本的设备输出、实际通知通路与时延。[启动规则](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [回归测试](../../../tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar_handoff.cpp)

## 1. 准备用例

在以往运行 A6 的 x86_64 宿主机和有足够空间的工作盘打开终端，加载现场 CANN 9.3.0（1022）和 Python 3.11 工具链。此次分支重放过历史，在旧 checkout 旁新建目录，旧记录仍可查看。

~~~bash
git clone --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git simpler-a6-hscb-20261207
cd simpler-a6-hscb-20261207
git rev-parse --short=12 HEAD
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
export PYTHONPATH="$PWD/python:$PWD${PYTHONPATH:+:$PYTHONPATH}"
export batch="$PWD/build/hscb-limits-20261207"
mkdir -p "$batch/tmp"
export TMPDIR="$batch/tmp"
python tests/support/a6_calendar/field_hscb.py prepare "$batch"
~~~

这个入口从 checkout 加载 Simpler 的 Python 构建工具，随后用现场 CMake、Ninja 和 CANN 编译原生 runner、运行库和业务核。蓝区还在 Python 绑定、nanobind 和 scikit-build-core 均不可导入的环境下完整准备过七例，黄区可以省去这些安装和编译步骤。

入口会取得本仓 `pto_isa.pin` 指定的 PTO-ISA，或复用 `build/pto-isa` 下已匹配的 Git checkout。黄区也可用带该提交的本地 PTO-ISA 仓库，先执行 `git clone --no-checkout "$PTO_SOURCE" build/pto-isa` 和 `git -C build/pto-isa checkout --detach "$(cat pto_isa.pin)"`。七例的设备 C++、任务及输入随本仓下载，六个附加用例共用一次 Host 工具构建，相同源和核类型的业务 kernel 共用编译产物。准备结束后应看到七行 `prepared`。工具按构建版本、宿主架构、运行库和 callable 校验，支持在相同批次目录接着执行。[准备和采集入口](../../../tests/support/a6_calendar/field_hscb.py) · [用例与输入来源](../../../tests/support/a6_calendar/model_cases/README.md)

| 采集顺序 | 用例 | 源任务数 | A6 每轮业务成员数 | 逐轮输出校验数 |
| -------- | ---- | -------: | ----------------: | -------------: |
| 1 | 六段 MIX 链 `full_wave_mix_chain` | 6 | 434 | 6 |
| 2 | 均衡菱形 `mpmd_diamond` | 4 | 4 | 4 |
| 3 | `swa` | 15 | 645 | 25 |
| 4 | `c2a_full` | 26，含 1 个控制任务 | 654 | 39 |
| 5 | `c1a_reindex` | 19 | 615 | 33 |
| 6 | `c1a_reuse` | 15 | 466 | 26 |
| 7 | `engram` | 3 | 160 | 17 |

## 2. 在 A6 上采集

沿用现场正常使用的设备 0。装有 `task-submit` 的环境在提交端执行下面一条命令。入口打印本机的 `--help` 与 `--skill`，按「一个用例的一趟」分别申请同一卡号，跑完即释放。黄区使用原有独占分卡终端时，由该终端提供 `TASK_DEVICE=0`，脚本对每趟单独持有现场设备锁。

~~~bash
python tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0
~~~

六段链按 011 的口径，L0、L2 各预热 1 轮、正式 10 轮。其余六例各预热 2 轮，L0 正式 10 轮、L2 正式 5 轮。L0 记录首个业务核开始至最后一个业务核结束的 AICore 窗口，并单列 Device wall。L2 每轮检查执行成员、数据和实际 HSCB 等待。六段链应读到 group 0 的五个阈值 54、162、216、324、326，末段目标和实读均为 434。其他模型记录实际 group、等待与终点，部分完成槽可由 GM 承担。

每例第三趟 `ideal` 另起冷进程，Host DEBUG 开启。第一次执行采排表成本，第二次执行使用缓存，保留原生 `IDEAL_TRIAL` 和 `IDEAL_BEST`。单个完整外层图可计算整例与模型的差值，多段图保留各自的排表和胜者。恢复执行时，使用同一目录和卡号再次运行上面的命令即可。只运行指定用例可追加 `--case full_wave_mix_chain` 或 `--case swa`。[采样与检查](../../../tests/support/a6_calendar/hscb_limits.py) · [候选排表解析](../../../tests/support/a6_calendar/host_ideal.py)

## 3. 生成结果，回填一次

黄区 CPU 在自己的 Python 环境安装下列固定版本可计算五个业务用例的零间隔模型。六段链、菱形的解析解、七例固定排表的 1 µs 模型和 Host 候选模型均可独立出数。已有结果可多次离线重算。

~~~bash
python -m pip install --only-binary=:all: 'ortools==9.15.6755'
python tests/support/a6_calendar/hscb_suite_report.py "$batch/results" --solver-seconds 30
cat "$batch/results/summary.md"
~~~

黄区已有 wheel 时可通过本地 wheel 目录安装。求解截止时，上下界尚未重合的轮次保留区间和证明数；增加 `--solver-seconds` 可继续使用原 L2 求解。出现缺测或失败，入口仍写出报告并返回 1。每例的 `analysis.json`、`grid.json` 和分趟 `feedback.json` 随原 trace 留在结果目录。[汇总脚本](../../../tests/support/a6_calendar/hscb_suite_report.py) · [100 ns 格点模型](../../../tests/support/a6_calendar/grid_bounds.py)

## 本轮黄区回填

状态：待回填。请在此处贴 `$batch/results/summary.md`，并写上运行的分支提交、设备号、CANN 版本和黄区结果目录。若某例中途退出，附该例 `feedback.json` 的首条错误和末尾日志。大文件保留在黄区，回填短表即可。

<!-- 在这里粘贴本批 summary.md -->
