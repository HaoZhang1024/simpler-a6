# A6 HSCB 日历调度 · 黄区执行与回填

12 月 7 日，设备 0（Ascend960DT_966B7，54C + 54V，CANN 9.3.0 1022）用本仓 `f377a7cd1` 完成七例、21 趟采集。所有用例数值正确，均观察到 HSCB 等待。六段链 10 轮全部达到终点 434/434。Device L0 均值 527.825 µs，AICore L0 为 9.974 µs，需进一步拆开窗口外的 517.851 µs。[本批原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/3b07beb6a9010766ee51d7fc83622b3db01e3ff1/docs/zh-cn/a6-calendar/README.md) · [七例性能及 011 对比](comparison.md)

| 顺序 | 做什么 | 用什么数据 | 回填 |
| ---- | ------ | ---------- | ---- |
| 1 | 定位 Device 窗口外用时 | 现有七例 L0/L2 的 Host 日志和 L2 生命周期记录，CPU 离线 | `device-wall.md` |
| 2 | 补齐四个业务用例的格点模型 | 同一批原始 L2、回放映射和仓内冻结计划，CPU 离线 | `summary.md` 中的格点表 |
| 3 | 验证日志对 Device L0 的影响 | 原有六段链 prepared，在设备 0 上做四趟短 L0 | `device-wall-ab.md` |

## 更新分析脚本

在这次产出 `build/hscb-limits-20261207` 的 checkout 下载更新。继续使用原来的 CANN 和 Python 环境。本次更新只涉及分析工具和文档，直接使用原来的 runner、运行库、callable 和输入。

~~~bash
git fetch origin calendar-cntnotify
git merge --ff-only FETCH_HEAD
batch="$PWD/build/hscb-limits-20261207"
tool="$PWD/tests/support/a6_calendar"
~~~

## 1. 用已有记录拆 Device 窗口

~~~bash
python "$tool/device_wall.py" saved "$batch/results"
cat "$batch/results/device-wall.md"
~~~

第一张表按同轮相减得到 L0 窗口外均值和 P50，列出原日志中确实出现的子相位。第二张表按同一轮、同一 AICPU 时钟拆 L2，从 RunWall 开始到发布 START 前、从发布 START 前到观察终点、从观察终点到 RunWall 结束。脚本核对设备、频率、记录顺序和时间跨度。碰到缺失字段会列出原因，已经算出的 L0 保留在表里。L2 开启了采集，分段数值只与该轮 L2 Device 配对。[打点位置和归因边界](comparison.md#device-l0-先查哪里)

## 2. 用同一批 L2 重算格点

~~~bash
python "$tool/hscb_suite_report.py" "$batch/results" --solver-seconds 30
~~~

SWA、C2A full、C1A reindex 和 C1A reuse 的首次报告出现 `Dependency edge refers to an unknown task`。蓝区已对照真实冻结计划修正解析。Host 可在编排期间完成内存分配，后继引用其任务 ID，而依赖导出未必单列这条分配的任务行。新工具核对冻结操作、源到运行时 ID 的映射、L2 的内联完成记录，证据吻合才将其按运行前已就绪处理。普通任务与 DUMMY 的依赖仍进入模型。

请贴 `$batch/results/summary.md` 末尾的固定 1 µs、零间隔上下界及证明轮数。若仍有未知端点，表后会给出一个实际轮次及示例边。逐轮的完整信息在各例的 `grid.json`。步骤 1 和 2 均可离线执行。[格点解析](../../../tests/support/a6_calendar/grid_bounds.py)

## 3. 只用六段链检验 CANN 日志影响

011 的 runner 用 `TIMING`，本次已采的 runner 用 `INFO`。这个对照复用本次同一份 runner，显式改变 CANN 全局日志等级。INFO 为 1，WARNING 为 2。脚本在新进程中按 INFO、WARNING、WARNING、INFO 运行，各进程预热 1 轮、正式 5 轮。这样两臂各有 10 个正式样本，同时检查输出、卡号、输入和运行库的一致性。[日志开关和 AICPU 入口](comparison.md#device-l0-先查哪里) · [CANN 日志环境变量](https://www.hiascend.com/doc_center/source/en/CANNCommunityEdition/910/maintenref/envvar/envref_07_0122.html)

在之前的单卡分配环境中执行下面的命令。有 `task-submit` 的环境在提交端启动，脚本逐趟申请和释放设备 0。黄区使用原有独占分卡终端时，由该终端提供 `TASK_DEVICE=0`。

~~~bash
python "$tool/device_wall.py" compare-logs "$batch" --device 0
~~~

脚本会打印新结果目录 `$batch/device-wall-logs-*/device-wall-ab.md`，原批次保留。判断时看四个批次的窗口外均值和两臂的 AICore。若两次切换均显示 WARNING 下窗口外用时缩短、AICore 接近，即可量出本机上这项日志配置的影响。若两臂接近，优先按步骤 1 查启动或退场。另记录模块级日志覆盖、stdout 设置和可见的 AICPU 入口 INFO 行数，便于解释开关是否生效。

## 本轮黄区回填

| 填写项 | 本轮状态 |
| ------ | -------- |
| 七例 L0 窗口外、各例 L2 三段 | 待贴 `device-wall.md` |
| 四例固定 1 µs 和零间隔模型 | 待贴 `summary.md` 的格点表 |
| 六段链 INFO / WARNING | 待贴 `device-wall-ab.md` 和本次卡号 |

原始 trace、设备日志和大文件继续留在黄区。上一轮完整的准备、构建和采集命令可按固定版本查看。[七例首次执行说明](https://github.com/HaoZhang1024/simpler-a6/blob/f377a7cd10d30c1b00d92766dc4a460d8cc43ed0/docs/zh-cn/a6-calendar/README.md)
