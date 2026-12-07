# A6 HSCB 日历调度 · 黄区执行与回填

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
