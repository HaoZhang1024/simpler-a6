# A6 HSCB 日历调度 · 黄区执行与回填
对应蓝区 `153a28c80`（"publish the A6 calendar table and audit L0 endpoints"，含 `6f6704f71` device_wall 诊断工具与格点解析修正）。全部离线复用上午 `f377a7cd1` 批次（`build/hscb-limits-20261207`）数据；仅步骤 3b 上卡一次（六段链，4 进程 × 1+5 轮，设备 0）。

- 工具更新：worktree `simpler-a6-hscb-20261207` ff 至 `153a28c80`；runner/运行库/callable/输入未动，仅分析脚本与文档更新。
- 执行：步骤 1（endpoints）、2（修正版 suite report）、3a（device-wall saved）离线秒级完成；步骤 3b（compare-logs）上卡 ~1.5 min。

## 1. 结论速览

| 项                             | 结果                                                         |
| ------------------------------ | ------------------------------------------------------------ |
| 六段链 L0 端点核对             | **PASS**：11/11 轮（含预热）复算与日志 1 ns 容差内；均值 Device 527.8248 / AICore 9.9741 µs，与原回填三位小数吻合 → **Device 统计方式无问题实锤** |
| 七例验收表                     | **补齐**：格点修正后 SWA/C2A/C1A×2/Engram 五例 optimal（4 例 5/5、c1a 两例 4/5 bounded），`a6-calendar-table.md` 全表可回填 |
| **Device 窗口外 ~500 µs 根因** | **CANN 全局日志等级 INFO**：WARNING 下 Device 518.8→**64.9 µs**、窗口外 508.9→**55.1 µs**，AICore 不变（9.894→9.812） |
| 横向（WARNING 口径）           | 本仓 64.9 µs **好于** A6 参考分支 cfcedc28f 的 78.228（其已把启停从 GM 换 CntNotify）、接近 A5 011 的 60.539 → **本仓启停路径本身没问题** |

## 2. 四项交付（对应 README 回填表）

**① `l0-endpoints.md`（PASS）**：逐 PID/inv 匹配 Device、AICore 起止计数，各自频率换算与日志 dur 比较，容差 1 ns。10 正式轮端点均值 Device 527.8248 / AICore 9.9741 / 差值 517.8507 µs，日志均值 527.8248 / 9.9740——与原回填一致。

**② `a6-calendar-table.md`（全表）**：

| 固定切片            | PGO L0 实测 |                零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| ------------------- | ----------: | ----------------------------: | ------------: | -----------------: |
| swa                 |     210.937 |                       201.960 |       211.980 |         **−0.49%** |
| c2a_full            |     358.373 |                       342.040 |       358.800 |         **−0.12%** |
| c1a_reindex         |     359.888 | 342.780（下界；上界 344.380） |       357.020 |         **+0.80%** |
| c1a_reuse           |     319.597 | 310.720（下界；上界 310.880） |       321.240 |         **−0.51%** |
| engram              |     126.475 |                       122.460 |       127.140 |         **−0.52%** |
| full_wave_mix_chain |       9.974 |                         3.840 |         8.840 |            +12.83% |
| mpmd_diamond        |       4.245 |                         1.740 |         3.740 |            +13.51% |

格点状态：5 例 optimal（swa/c2a_full/engram 5/5，链 10/10，菱形 5/5）；c1a_reindex、c1a_reuse 各 4/5 轮证明最优（bounded，上下界差 ≤1.6 / 0.16 µs）。上午的 `Dependency edge refers to an unknown task` 已被蓝区修正（ALLOCATE 任务按运行前已就绪处理），**问题关闭**。

**③ `device-wall.md`（离线拆解）**：

- L0 窗口外（正式轮均值 / P50）：链 517.851/534.495、菱形 488.908/509.760、engram 443.329/444.637、swa 509.257/533.897、c2a 453.347/472.801、c1a_reindex 476.102/477.995、c1a_reuse 478.582/478.019——七例一致，与用例大小无关；L0 子相位"未记录"（板端 L0 日志未发射，与上午结论一致）。
- **L2 三段拆解**（同轮 AICPU 计数器，正式轮均值）：链 720.137 = **起点→发布 START 前 330.591** + 发布 START→观察终点 21.492（业务窗口 12.5 + 终点观察 ~9）+ **观察终点→结束 368.053**；七例同构（前段 324–362、后段 337–385，中段随业务窗口缩放）。**窗口外开销两头大：启动编排期 + 退场期各 ~330–370 µs，中段极小。**

**④ `device-wall-ab.md`（上卡对照，六段链，同一 runner 只改 CANN 全局日志等级）**：

| CANN 等级    | AICore µs 均值/P50 |  Device µs 均值/P50 |  窗口外 µs 均值/P50 |
| ------------ | -----------------: | ------------------: | ------------------: |
| INFO (=1)    |      9.894 / 9.863 |   518.781 / 507.673 |   508.887 / 497.690 |
| WARNING (=2) |      9.812 / 9.606 | **64.900 / 64.457** | **55.087 / 54.367** |

四批窗口外均值 INFO/WARNING/WARNING/INFO = 545.078 / 54.129 / 56.046 / 472.697——双向切换干净复现；各批 AICPU 入口 INFO 行数 30 / 0 / 0 / 30（开关生效）。模块级覆盖 `ASCEND_MODULE_LOG_LEVEL`/`ASCEND_SLOG_PRINT_TO_STDOUT` 均未设置（走的全局等级）。

## 3. 分析

1. **上午的三个问题全部关闭**：① 统计方式无 bug（端点 PASS）；② 大 case 格点 unavailable 已修（验收表全出）；③ Device 差异定位——**88%（453.9/517.9 µs）来自 CANN 日志等级**，011 参考用 TIMING、本仓正式批次用 INFO。L2 三段的"前段 330 + 后段 368"两块大头都是日志敏感路径（AICPU 入口每次 ~30 条 INFO）。
2. **修正口径后的真实横向**（Device，均值）：本仓 WARNING 64.9 vs 参考 cfcedc28f 78.2（CntNotify 启停）vs A5 011 60.5 → **本仓 A6 启停路径不劣于任何参考，甚至优于 A6 参考 13.3 µs**。上午"生命周期开销 3.5×劣化"的结论**撤销**，实为测量配置差异。
3. **核窗口内差异是真实的**（与日志无关）：vs 参考 cfcedc28f，L0 +1.474 µs = 零间隔 +0.88（kernel 重编变重）+ 段间空白 +1.84 − 错峰改善；逐边 L2 单边间隔 P50 三处多 0.662/0.617/0.467 µs（t0→t1、t1→t2、t3→t4）。vs 参考 005/006 早期回放，本仓 SWA/Engram 核窗口反而短 71.3/50.6 µs（调度更优）。
4. **验收表读数**：四个业务大图 PGO 贴 1 µs 模型 ±0.8% 以内（A5 #3410 为 +2.98%~+7.55%）——A6 HSCB 日历在大图上的调度效率显著更好；链/菱形 +12.83%/+13.51% 与 A5 同构（小图固定交接费占比高）。

## 4. 给蓝区的建议

1. **正式批次改用 WARNING（或对齐 011 的 TIMING）重采七例**：Device 列才有与 011/A5 的横向可比性；或至少在 README/comparison 标注本批 INFO 口径及其 ~450 µs 影响。3b 已证明 AICore 列不受影响，可继续沿用。
2. **验收表可回填**：`a6-calendar-table.md` 全表 + c1a 两例 bounded 说明直接贴 README/comparison 待复算列。
3. kernel 重编差异（零间隔 +0.88 µs）待参考分支公开其 PTO-ISA/编译配置后对齐；逐边 P50 三处 0.47–0.66 µs 差建议双方互查 HSCB 等待实现细节。
4. L0 子相位"未记录"问题仍在（device_phase.h 九相位板端未发射），若要进一步拆 WARNING 下剩余 55 µs 窗口外，仍需板端补相位标记。

## 5. 复现命令

```bash
cd /npu/machine/z00880344/a6-swa-port/src/simpler-a6-hscb-20261207   # 153a28c80
git merge --ff-only origin/calendar-cntnotify
source /npu/cann/1022/cann-9.3.0/set_env.sh; export PATH=/npu/z00880344/venv/bin:$PATH
export PYTHONPATH="$PWD/python:$PWD"; batch="$PWD/build/hscb-limits-20261207"
python tests/support/a6_calendar/device_wall.py endpoints "$batch/results"      # → l0-endpoints.md
python tests/support/a6_calendar/hscb_suite_report.py "$batch/results" --solver-seconds 30  # → a6-calendar-table.md
python tests/support/a6_calendar/device_wall.py saved "$batch/results"          # → device-wall.md
TASK_DEVICE=0 python tests/support/a6_calendar/device_wall.py compare-logs "$batch" --device 0  # → device-wall-ab.md
```

## 6. 归档

本地 `D:\A6-PORT\bluezone-1203\hscb-suite-20261207\`：`l0-endpoints.md`、`device-wall.md`、`a6-calendar-table.md`、`device-wall-ab.md`、`summary-round2.md`（修正版 summary）。服务器：`$batch/results/`（覆盖更新）+ `$batch/device-wall-logs-lxmhtfd7/`（3b 四批原始 attempt）
12 月 7 日，设备 0（Ascend960DT_966B7，54C + 54V，CANN 9.3.0 1022）用本仓 `f377a7cd1` 完成七例、21 趟采集。所有用例数值正确，均观察到 HSCB 等待。六段链 10 轮全部达到终点 434/434。Device L0 均值 527.825 µs，AICore L0 为 9.974 µs，需进一步拆开窗口外的 517.851 µs。[本批原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/3b07beb6a9010766ee51d7fc83622b3db01e3ff1/docs/zh-cn/a6-calendar/README.md) · [七例性能及 011 对比](comparison.md)

## 整体验收

交付一张 A6 HSCB 单卡七行五列表，列与 A5 示例对应：固定切片、PGO L0 实测、零间隙理论下界、1 µs 调度模型、PGO 相对 1 µs 模型。以 AICore 核窗口作为 PGO L0，按 A6 本机 L2 计算两项模型。七行都有可核验的值及证明状态后即可收尾；Device wall 的差异单独跟踪。[当前验收表与 A6 参考批次](comparison.md#本仓-a6-七例验收表)

| 顺序 | 做什么 | 用什么数据 | 回填 |
| ---- | ------ | ---------- | ---- |
| 1 | 按 011 口径逐轮核对六段链 L0 端点 | 已有 1 轮预热 + 10 轮正式日志，CPU 离线 | `l0-endpoints.md` |
| 2 | 产出七行五列表，重点补齐四个业务用例 | 已有 L0/L2、回放映射和冻结计划，CPU 离线 | `a6-calendar-table.md` |
| 3 | 查与 A6 011 的 Device 差异 | 端点吻合后离线拆 L2；需要量日志影响时再上卡 | `device-wall.md`，按需补 `device-wall-ab.md` |

## 更新分析脚本

在这次产出 `build/hscb-limits-20261207` 的 checkout 下载更新。继续使用原来的 CANN 和 Python 环境。本次更新只涉及分析工具和文档，直接使用原来的 runner、运行库、callable 和输入。

~~~bash
git fetch origin calendar-cntnotify
git merge --ff-only FETCH_HEAD
batch="$PWD/build/hscb-limits-20261207"
tool="$PWD/tests/support/a6_calendar"
~~~

## 1. 复核六段链现有 L0

~~~bash
python "$tool/device_wall.py" endpoints "$batch/results"
cat "$batch/results/l0-endpoints.md"
~~~

逐个 PID / inv 匹配 Device、AICore 的起止计数，用各自频率换算并与日志 dur 比较，容差 1 ns。inv=1 是预热，后十轮的日志均值应与原回填 Device 527.825、AICore 9.974 µs 的三位小数吻合。回填 PASS 或 FAIL、逐轮表和均值。若有偏差，先保留失败行并核对原批次，再解释 Device 差异。七例格点可并行离线复算。

## 2. 生成 A6 七例验收表

~~~bash
python "$tool/hscb_suite_report.py" "$batch/results" --solver-seconds 30
cat "$batch/results/a6-calendar-table.md"
~~~

SWA、C2A full、C1A reindex 和 C1A reuse 的首次报告出现 `Dependency edge refers to an unknown task`。蓝区已对照真实冻结计划修正解析。Host 可在编排期间完成内存分配，后继引用其任务 ID，而依赖导出未必单列这条分配的任务行。新工具核对冻结操作、源到运行时 ID 的映射、L2 的内联完成记录，证据吻合才将其按运行前已就绪处理。普通任务与 DUMMY 的依赖仍进入模型。

请贴 `a6-calendar-table.md` 全表。有缺项时，附 `summary.md` 末尾的求解状态与示例边。若仍有未知端点，表后会给出一个实际轮次及示例边。逐轮的完整信息在各例的 `grid.json`。步骤 1 和 2 均可离线执行。[格点解析](../../../tests/support/a6_calendar/grid_bounds.py)

## 3a. 用已有记录拆 Device 窗口

~~~bash
python "$tool/device_wall.py" saved "$batch/results"
cat "$batch/results/device-wall.md"
~~~

第一张表按同轮相减得到 L0 窗口外均值和 P50，列出原日志中确实出现的子相位。第二张表按同一轮、同一 AICPU 时钟拆 L2，从 RunWall 开始到发布 START 前、从发布 START 前到观察终点、从观察终点到 RunWall 结束。脚本核对设备、频率、记录顺序和时间跨度。碰到缺失字段会列出原因，已经算出的 L0 保留在表里。L2 开启了采集，分段数值只与该轮 L2 Device 配对。[打点位置和归因边界](comparison.md#device-l0-先查哪里)

## 3b. 按需只用六段链检验 CANN 日志影响

011 的 runner 用 `TIMING`，本次已采的 runner 用 `INFO`。这个对照复用本次同一份 runner，显式改变 CANN 全局日志等级。INFO 为 1，WARNING 为 2。脚本在新进程中按 INFO、WARNING、WARNING、INFO 运行，各进程预热 1 轮、正式 5 轮。这样两臂各有 10 个正式样本，同时检查输出、卡号、输入和运行库的一致性。[日志开关和 AICPU 入口](comparison.md#device-l0-先查哪里) · [CANN 日志环境变量](https://www.hiascend.com/doc_center/source/en/CANNCommunityEdition/910/maintenref/envvar/envref_07_0122.html)

在之前的单卡分配环境中执行下面的命令。有 `task-submit` 的环境在提交端启动，脚本逐趟申请和释放设备 0。黄区使用原有独占分卡终端时，由该终端提供 `TASK_DEVICE=0`。

~~~bash
python "$tool/device_wall.py" compare-logs "$batch" --device 0
~~~

脚本会打印新结果目录 `$batch/device-wall-logs-*/device-wall-ab.md`，原批次保留。判断时看四个批次的窗口外均值和两臂的 AICore。若两次切换均显示 WARNING 下窗口外用时缩短、AICore 接近，即可量出本机上这项日志配置的影响。若两臂接近，优先按步骤 3a 查启动或退场。另记录模块级日志覆盖、stdout 设置和可见的 AICPU 入口 INFO 行数，便于解释开关是否生效。

## 本轮黄区回填

| 填写项 | 本轮状态 |
| ------ | -------- |
| 六段链 L0 原始端点 | 待贴 `l0-endpoints.md` |
| 七例 L0 窗口外、各例 L2 三段 | 待贴 `device-wall.md` |
| A6 七例验收表 | 待贴 `a6-calendar-table.md` 全表 |
| 六段链 INFO / WARNING | 待贴 `device-wall-ab.md` 和本次卡号 |

原始 trace、设备日志和大文件继续留在黄区。上一轮完整的准备、构建和采集命令可按固定版本查看。[七例首次执行说明](https://github.com/HaoZhang1024/simpler-a6/blob/f377a7cd10d30c1b00d92766dc4a460d8cc43ed0/docs/zh-cn/a6-calendar/README.md)
