# A5 与 A6 日历调度 · 七个固定切片

时间单位为 µs。PGO L0 取正式轮 AICore 窗口均值。零间隙模型保留任务依赖、核类型容量、MIX 共启和 `sync_start`，允许重新落核。1 µs 模型保留实测落核与核内顺序，按 1 µs 计同核交接和依赖放行。末列为 `100 × (PGO L0 / 本机 1 µs 模型 − 1)`，负值表示该例实测短于模型。百分比沿用各批未舍入数据的报告值。

## A5 · CntNotify 七例

采用 #3490 发布的完整五列表。PGO L0 来自 `a671f636d`，每例 10 个正式读数。两列模型沿用同一组输入在 `cb8f3785f` 采集的 L2。#3526 单独公布了后续版本的七例 L0。[A5 五列原表](https://github.com/hw-native-sys/simpler/pull/3490) · [后续 L0 实测](https://github.com/hw-native-sys/simpler/pull/3526)

| 固定切片 | PGO L0 实测 | 零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| -------- | ----------: | -------------: | ------------: | -----------------: |
| SWA | 120.85 | 106.20 | 115.97 | +4.20% |
| C2A full | 169.07 | 157.35 | 168.49 | +0.34% |
| C1A reindex | 154.06 | 139.19 | 156.18 | −1.36% |
| C1A reuse | 134.92 | 127.58 | 135.58 | −0.48% |
| Engram | 93.04 | 90.16 | 92.16 | +0.96% |
| 六段 MIX 链 | 10.81 | 4.02 | 9.02 | +19.88% |
| 均衡 MPMD 菱形 | 2.56 | 1.16 | 3.16 | −18.95% |

## 重基后 A6 七例验收

12 月 8 日，黄区在 Ascend960DT_966B7 设备 0（54C+54V）上完成 HSCB 七例、21 趟。CANN 9.3.0（1022），全程 WARNING，PTO-ISA `b226bae3f`。实测代码为 `019cbf428` 加现场两处未提交的构建补丁。蓝区已在正式交付 `ff4f1003c` 修复同两处，并把 pin 路径覆盖至 A6 AICPU。性能按黄区实际加载的构建归档。C2A full 首次设备识别超时，重试后 L2 完成，失败记录另行保留。[本轮板测原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md) · [已合入的构建适配](https://github.com/HaoZhang1024/simpler-a6/commit/ff4f1003c5272df0bd3f983448d5c2c2c141888a)

| 固定切片 | PGO L0 实测 | 零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| -------- | ----------: | -------------: | ------------: | -----------------: |
| SWA | 208.773 | 200.680 | 210.340 | −0.74% |
| C2A full | 355.058 | 339.840 | 356.300 | −0.35% |
| C1A reindex | 356.305 | 342.360 | 355.380 | +0.26% |
| C1A reuse | 318.922 | 309.300 | 319.780 | −0.27% |
| Engram | 129.540 | 123.080 | 128.740 | +0.62% |
| 六段 MIX 链 | 9.065 | 3.640 | 8.640 | +4.92% |
| 均衡 MPMD 菱形 | 3.993 | 1.600 | 3.600 | +10.91% |

单位为 µs，采用正式轮均值。C1A reindex 有 1/5 轮证明最优，均值下界和可执行上界分别为 342.360 和 342.860 µs。其余六例逐轮最优，共 36/40 轮获得最优证明。报告另给出冷 Host 候选和 Device 等数据。[求解状态与冷 Host 原表](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

五个业务切片相对各自 1 µs 模型的偏差，A5 为 −1.36% 到 +4.20%，A6 为 −0.74% 到 +0.62%。六段 MIX 链的 A6 实测高出模型 0.425 µs，A5 约高 1.79 µs。均衡菱形方向相反，A6 高出模型 0.393 µs，A5 约低 0.60 µs。百分比衡量整图相对模型的偏差，单条依赖的交接时间看 L2 逐边表。

12 月 11 日的新版本单独采集了六段链 L2。下方记录这批的五处段间空白和段内错峰。[黄区交接与回填](README.md)

## 12 月 11 日 A6 六段链 L2

设备 0（54C + 54V），CANN 9.3.0（1022），WARNING。实测版本 `6c1a7e3a1` 基于主线 `95686e481`，PTO-ISA 为 `b226bae3f`。与 12 月 8 日同为 1 轮预热、10 轮正式，每轮 434 次成员执行，五个等待阈值、终点 434/434 和退场全部通过。10 轮共记录 2170 条 HSCB 等待满足，两类 HWTS 等待计数均为 0。[黄区实测原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

| L2 指标，均值 µs | 12 月 8 日 | 12 月 11 日 | 变化 |
| ---------------- | ---------: | ----------: | ---: |
| 核窗口 | 12.658 | 13.420 | +0.762 |
| 零间隙模型 | 3.640 | 3.380 | −0.260 |
| 段内起跑错峰 | 5.183 | 5.639 | +0.456 |
| 五处段间空白之和 | 3.548 | 4.083 | +0.535 |
| 量化余项 | 0.287 | 0.318 | +0.031 |

两批 L2 核窗口相差 +0.762 µs。把各自的计算下界作为基线，差值来自段间空白 +0.535 µs、段内起跑错峰 +0.456 µs，零间隙下界下降 0.260 µs 抵消了一部分。量化余项由核窗口减其他三项得到。数值来自两批各 10 轮，归因范围是实际窗口的分解。要判断哪个上游提交引入变化，需要同卡成对切换构建。[12 月 8 日六段链](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b6/docs/zh-cn/a6-calendar/README.md#6-六段链分解对比前版与-011)

| 依赖边空白，均值 µs | 12 月 8 日 | 12 月 11 日 | 变化 |
| ------------------- | ---------: | ----------: | ---: |
| t0→t1 | 0.916 | 1.117 | +0.201 |
| t1→t2 | 0.938 | 1.045 | +0.107 |
| t2→t3 | 0.428 | 0.447 | +0.019 |
| t3→t4 | 0.841 | 1.087 | +0.246 |
| t4→t5 | 0.423 | 0.386 | −0.037 |

依赖边空白从前段最晚业务返回量到后段最早入核。t3→t4 和 t0→t1 合计增加 0.447 µs，约占净增量的 84%。逐边数值单独四舍五入，加总与总表有 0.001 µs 差。后继各成员延迟的分布和六个阶段的逐段时长见回执。[逐边明细](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

主线 #3540 同核统计共 4340 个窗口，其中 3260 个有同核前驱。全体均值/P50/P95 为 2.496/2.346/4.733 µs，统计含首行准备。最宽的一组是同核 t1→t3，均值 4.662 µs，其中前驱收尾 0.539、后继准备 3.604、等输入 0.520 µs。t2 只在 AIV 上执行。同核 t1→t3 会跨过 t2 这段实际工作，这个窗口与跨任务依赖边空白是两个口径。最宽单样本在第 7 轮 worker 38，为 5.410 µs，其中 3.986 µs 发生在 row setup 到 dispatch 的记录边界之间。该边界可确定时间归属，内部函数耗时还需细打点。显示的 `direct_cnt_notify` 为通用计数等待标签，HSCB 路径由独立的组号、阈值和终点事件核验。[#3540 分项口径](https://github.com/hw-native-sys/simpler/pull/3540) · [九组同核统计](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

黄区用本地白名单补丁完成了十轮离线导出，并留存代表泳道 `swimlane-L2-run6.json` 和逐条明细 `l2-handoffs.json`。蓝区复现了导出失败并正式接入 `hscb_wait_satisfied`，在泳道上保留原始组号和阈值。使用已有 L2 可以重新导出。[正式导出修复](https://github.com/HaoZhang1024/simpler-a6/commit/bcbae1bf73b3eb3e5b39df33f0bf70dd2dce3e25)

## A5 / A6 调度开销

核间调度先看对应依赖边的实际等待，再看各自实测窗口与本机排表模型的差值。每个平台的业务 kernel 时长、分块、核数和 MIX 角色来自自己的采集。跨平台整图 L0 差值用于记录端到端结果。

### 六段链的实际交接

从前段最后一个业务核返回量到后段第一个业务核开始，表中是 µs 均值。A5 使用 011 合并版公开的 B 批 10 轮，A6 使用本次重基后的 10 轮 L2。两批执行同构的六个阶段，各自按本机资源分块。[A5 011 B 批逐轮数据](https://github.com/mihudaner/simpler-a6/blob/cfcedc28fa98d48566190d5aabca8c5f9d198176/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md#l2-十轮逐段间隙) · [A6 本批 L2 回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

| 依赖边 | A5 011 B 批 | A6 本轮 | A6 减 A5 |
| ------ | ----------: | ------: | -------: |
| t0→t1 | 0.450 | 0.916 | +0.466 |
| t1→t2 | 0.704 | 0.938 | +0.234 |
| t2→t3 | 0.619 | 0.428 | −0.191 |
| t3→t4 | 1.198 | 0.841 | −0.357 |
| t4→t5 | 0.383 | 0.423 | +0.040 |
| 五处空白之和 | 3.354 | 3.548 | +0.194 |
| 段内成员起跑错峰之和 | 4.590 | 5.183 | +0.593 |

A6 的五处段间空白合计与这批 A5 接近。差异集中在前两条边，A6 的 t3→t4 则短约 0.357 µs。段内错峰是同一段的跨度超过最慢成员时长的部分，单列用于查同一波的起跑差异。逐边对比使用有完整交接明细的 A5 011 B 批和 A6 12 月 8 日批次。[A5 #3485 七例公开汇总](https://github.com/hw-native-sys/simpler/pull/3485#issuecomment-7508122465)

### 七个用例相对本机 1 µs 模型

表中取 `PGO AICore L0 − 本机固定排表的 1 µs 模型`，单位 µs。A5 来源为上方 #3490 候选版实测，模型取报告所列 `cb8f3785f` 的同输入 L2。A6 使用重基后的实测和本批 L2。负值表示窗口短于该 1 µs 假设。模型差值适合用来筛选继续看哪张图，对应依赖边的时延由实测事件求得。[A5 板测和模型说明](https://github.com/hw-native-sys/simpler/pull/3490) · [A6 板测与模型原表](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

| 固定切片 | A5 L0 − 模型 | A6 L0 − 模型 |
| -------- | -----------: | -----------: |
| SWA | +4.88 | −1.567 |
| C2A full | +0.58 | −1.242 |
| C1A reindex | −2.12 | +0.925 |
| C1A reuse | −0.66 | −0.858 |
| Engram | +0.88 | +0.800 |
| 六段 MIX 链 | +1.79 | +0.425 |
| 均衡 MPMD 菱形 | −0.60 | +0.393 |

五个业务切片的 A6 实测与本机 1 µs 模型相差 −1.567 到 +0.925 µs。菱形的两次交接占比较高，适合核对分叉和汇合的等待。若按 L1 去除业务核计算时间，使用 L1 采集的各成员执行时长，在同一设备的任务图上按实际落核和核内顺序回放零额外交接模型。用 L0 的 AICore 窗口减去这个参考值，保留图依赖、并行、MIX 同起和资源约束。当前重基七例已有 L0、L2 和冷 Host 采集。L1 整图窗口仍携带当轮实际调度间隔，L1 与 L0 两个实测窗口的差主要用于查看采集等级的影响。[L1/L2 打点口径](../../../docs/dfx/chip-swimlane-profiling.md#a5-hbg-calendar)

## 本仓 A6 七例验收表

12 月 7 日历史批次。A6 设备 0，54C + 54V，时间单位 µs。PGO L0 取 AICore 正式轮均值；零间隙按 A6 实测业务核时长、依赖和核容量自由排布；1 µs 模型保留实际落核与核内顺序。末列为 `100 × (PGO L0 / 1 µs 模型 − 1)`。七例均已完成。表中 L0 沿用同一批正式计时，模型取本批 L2 复算。[七例验收回填](https://github.com/HaoZhang1024/simpler-a6/blob/bf0722ab333e9fabfd1b576388f1593622ce69aa/docs/zh-cn/a6-calendar/README.md)

| 固定切片 | PGO L0 实测 | 零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| -------- | ----------: | -------------: | ------------: | -----------------: |
| SWA | 210.937 | 201.960 | 211.980 | −0.49% |
| C2A full | 358.373 | 342.040 | 358.800 | −0.12% |
| C1A reindex | 359.888 | 342.780 | 357.020 | +0.80% |
| C1A reuse | 319.597 | 310.720 | 321.240 | −0.51% |
| Engram | 126.475 | 122.460 | 127.140 | −0.52% |
| 六段 MIX 链 | 9.974 | 3.840 | 8.840 | +12.83% |
| 均衡 MPMD 菱形 | 4.245 | 1.740 | 3.740 | +13.51% |

40 个 L2 正式样本中有 38 个在 100 ns 格点上证明最优。两项 C1A 各 4/5 轮最优。按五轮均值，reindex 的零间隙下界和可执行上界为 342.780–344.380 µs，reuse 为 310.720–310.880 µs。其余五例均逐轮证明最优。五个业务切片距固定 1 µs 模型为 −0.52% 到 +0.80%；六段链与菱形分别多 1.134 和 0.505 µs。模型差值衡量本机排表的额外时间，跨芯片比较还受成员成本和核数影响。

### A6 参考分支最新差异

截至 12 月 7 日，参考分支最新回填是 `cfcedc28f`，其中 `920161d8` 实测用 HSCB 交接任务、CntNotify 发布 START/EXIT，与本仓的通路更接近。六段链两批均为 434 成员、1 轮预热 + 10 轮正式。[011 最新报告的 CntNotify 对照](https://github.com/mihudaner/simpler-a6/blob/cfcedc28fa98d48566190d5aabca8c5f9d198176/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md)

| 六段链，均值 µs | 参考 A6 011 · CntNotify 启停 | 本仓 A6 | 本仓减参考 |
| --------------- | ---------------------------: | ------: | ---------: |
| PGO AICore L0（七例原批） | 8.500 | 9.974 | +1.474 |
| 零间隙 / 1 µs 模型 | 2.960 / 7.960 | 3.840 / 8.840 | +0.880 / +0.880 |
| L0 高出 1 µs 模型（七例原批） | 0.540（+6.78%） | 1.134（+12.83%） | +0.594 µs |
| AICore L0（本仓 WARNING 对照批） | 8.500 | 9.812 | +1.312 |
| Device L0（本仓 WARNING 对照批） | 78.228 | 64.900 | −13.328 |
| Device 减 AICore（本仓 WARNING 对照批） | 69.728 | 55.087 | −14.641 |
| L2 五次段间空白之和 | 2.735 | 4.571 | +1.836 |

最初比较的是本仓七例原批的 Device 527.825 µs 与参考的 78.228 µs。黄区复核了原批 1 轮预热和 10 个正式轮，Device、AICore 的起止计数逐轮都与日志 dur 相差至多 1 ns，正式轮端点均值为 527.8248、9.9741 µs。另用同卡、同 runner、同输入做 INFO / WARNING / WARNING / INFO 对照，四批窗口外均值分别为 545.078、54.129、56.046、472.697 µs，对应归档的 AICPU 入口 INFO 行数为 30、0、0、30（每批合计，含预热）。两臂各 10 正式轮，Device 均值 518.781 → 64.900 µs，核窗口 9.894 → 9.812 µs，窗口外 508.887 → 55.087 µs。CANN 全局日志等级使该链窗口外减少 453.800 µs（89.2%）。这项控制实验覆盖六段链；其余六例保留原批计时。

WARNING 对照批 Device 比参考低 13.328 µs，核窗口仍高 1.312 µs。两份历史构建未在同轮交替切换，单项启停实现的效应仍需同配置对照。原批 L2 的六段链按 AICPU 时钟拆为 START 前 330.591 µs、发布 START 到观察终点 21.492 µs、观察终点后 368.053 µs。它描述开启采集时的分布，WARNING 对照批只有 L0。[端点、L2 分段与日志对照原表](https://github.com/HaoZhang1024/simpler-a6/blob/bf0722ab333e9fabfd1b576388f1593622ce69aa/docs/zh-cn/a6-calendar/README.md)

核窗口内，比较相同定义的 L2 单边间隔 P50，本仓相对参考的 t0→t1 为 1.170 对 0.5085 µs，t1→t2 为 1.179 对 0.5625 µs，t3→t4 为 1.180 对 0.7130 µs。三处各多约 0.662、0.617、0.467 µs。各边 P50 各自计算，五边总量使用上表的逐轮间隔之和的均值。

该参考分支还能查到 A6 SWA 005（645 个成员）核窗口 / Device 为 282.231 / 370.296 µs，Engram 006（160 个成员）为 177.119 / 282.748 µs。相对这两组早期回放，本仓核窗口分别短 71.294 和 50.644 µs，Device 却分别长 349.898 和 287.056 µs。早期回放的 runtime 或模型采集口径不同；当前 011 没有给出其余六例的同配置完整五列数据。[005 SWA 回放](https://github.com/mihudaner/simpler-a6/blob/cfcedc28fa98d48566190d5aabca8c5f9d198176/tests/fdwic/a6_dsv41_scheduler/results/005-swa-a5-baseline-a6-timeouts/README.zh-CN.md) · [006 Engram 回放](https://github.com/mihudaner/simpler-a6/blob/cfcedc28fa98d48566190d5aabca8c5f9d198176/tests/fdwic/a6_dsv41_scheduler/results/006-main-case-coverage/README.zh-CN.md)

## 12 月 7 日 · 本仓 A6 实测

黄区在 Ascend960DT_966B7 设备 0、54 AIC + 54 AIV、CANN 9.3.0（1022）上运行 `f377a7cd1`。七例共 21 趟，L0、L2、冷进程排表均完成，数值校验通过。六段链的 10 轮都观察到五个 HSCB 等待阈值和 434/434 终点。其余六例都观察到 HSCB 等待，图内各边按实际绑定执行。[本批原始回填及均值/P50](https://github.com/HaoZhang1024/simpler-a6/blob/3b07beb6a9010766ee51d7fc83622b3db01e3ff1/docs/zh-cn/a6-calendar/README.md)

| 用例 | AICore L0 均值 µs | Device L0 均值 µs | 窗口外均值 µs | 窗口外占 Device |
| ---- | ----------------: | ----------------: | ------------: | --------------: |
| 六段 MIX 链 | 9.974 | 527.825 | 517.851 | 98.1% |
| 均衡菱形 | 4.245 | 493.153 | 488.908 | 99.1% |
| Engram | 126.475 | 569.804 | 443.329 | 77.8% |
| SWA | 210.937 | 720.194 | 509.257 | 70.7% |
| C2A full | 358.373 | 811.720 | 453.347 | 55.9% |
| C1A reindex | 359.888 | 835.990 | 476.102 | 57.0% |
| C1A reuse | 319.597 | 798.179 | 478.582 | 60.0% |

窗口外取同一批正式轮的 `Device − AICore`。四成员菱形的核窗口只有 4.245 µs，645 成员 SWA 的核窗口是 210.937 µs，两者的窗口外用时分别为 488.908 和 509.257 µs。六段链单轮 Device 在约 428–588 µs 间波动。这组数据支持优先查每次调用共用的启动、退场和日志路径，精确的头尾分摊由同一轮时间戳确认。

七例的格点结果及两项 C1A 的上下界见[验收表](#本仓-a6-七例验收表)。

同一六段链，冷进程 Host 候选的零间隔 / 1 µs 最小值为 5.651 / 10.651 µs，L0 相对后者低 6.36%。用五处固定交接的 L2 格点模型 8.840 µs，则高 12.83%。两项的输入分别来自冷进程训练和正式 L2 轮，百分比需连同模型名称一起引用。

## A5 七个用例的已发布结果

下表取已合入 #3410 的完整七例，单位 µs。候选版本 `2c0936687`，对照版本 `4c67d11c1`。每例同卡按 A/B/B/A 运行，每段预热 2 轮、正式 5 轮，共 10 个候选 L0 样本。每例另有 5 轮候选 L2，用来复算模型。表中 35 个零间隔样本均在 100 ns 格点上证明最优。[七例原表与采样说明](https://github.com/hw-native-sys/simpler/pull/3410)

| 单卡用例 | A5 AICore L0 均值 | 零间隔，自由落核 | 1 µs，固定实测排表 | L0 相对 1 µs 模型 |
| -------- | ----------------: | ---------------: | -----------------: | ----------------: |
| SWA | 134.697 | 115.400 | 125.240 | +7.55% |
| C2A full | 184.699 | 158.460 | 179.360 | +2.98% |
| C1A reindex | 168.618 | 151.840 | 174.080 | −3.14% |
| C1A reuse | 143.224 | 124.760 | 133.680 | +7.14% |
| Engram | 96.760 | 89.080 | 91.080 | +6.24% |
| 六段 MIX 链 | 21.088 | 13.700 | 18.700 | +12.77% |
| 均衡菱形 | 5.103 | 2.820 | 4.820 | +5.88% |

以 SWA 为例，134.697 − 125.240 = 9.457 µs。表中百分比按 `100 × (L0 均值 / 固定 1 µs 模型均值 − 1)` 计算。C1A reindex 的负数表示它实际跑得比“每次交接固定花 1 µs”这个假设更快。假设成本改变，百分比也会改变。[格点测量方法](https://github.com/hw-native-sys/simpler/blob/292e3d1532fcf2ed67e111f80f289619375b7460/tests/fdwic/dsv41_scheduler/RESULTS.md)

## 历史对照 · A5 与 A6 011 GM 启停批次

A5 011 取同卡交错测量的合并版 `a9974243f`。A6 011 取 `ec1aefde9` 的实测。本仓取 `f377a7cd1`。两个 A6 批次都是设备 0、54C + 54V 的六段链，各预热 1 轮，L0、L2 各正式 10 轮。[011 原表和十轮逐边记录](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md) · [本仓回填](https://github.com/HaoZhang1024/simpler-a6/blob/3b07beb6a9010766ee51d7fc83622b3db01e3ff1/docs/zh-cn/a6-calendar/README.md)

| 指标，µs | A5 · 011 | A6 · 011 | 本仓 A6 |
| -------- | -------: | -------: | ------: |
| 核配置，每轮成员数 | 32C + 64V，386 | 54C + 54V，434 | 54C + 54V，434 |
| AICore L0 均值 | 11.070 | 8.329 | 9.974 |
| Device L0 均值 | 60.539 | 148.470 | 527.825 |
| Device 减 AICore，均值 | 49.469 | 140.141 | 517.851 |
| L2 业务核窗口均值 / P50 | 11.936 / 11.988 | 9.886 / 9.900 | 12.499 / 12.494 |
| 逐段零间隔 / 加五次 1 µs，均值 | 3.680 / 8.680 | 3.020 / 8.020 | 3.840 / 8.840 |
| 段内错峰之和，均值 | 4.685 | 4.088 | 3.775 |
| 五次段间空白之和，均值 | 3.283 | 2.521 | 4.571 |

相对 A6 011，Device 增加 379.355 µs，其中核窗口增加 1.645 µs，窗口外增加 **377.710 µs，占增量的 99.6%**。Device 总量为 011 的 3.56 倍，窗口外为 3.70 倍。相对 A5 011，核窗口短 1.096 µs，窗口外却多 468.382 µs。此前本仓的 CntNotify 版本也出现过约 504 µs 的窗口外耗时。[早期同平台测量](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/comparison.md)

### Device L0 先查哪里

板端在 AICPU 进入 `aicpu_execute` 前开始记 RunWall，返回时结束，Host 合并各参与线程，取最早开始到最晚结束。外层入口门控先于这个计时，Host 图构建、排队和板外构建也各有边界。AICore 窗口从第一个业务核开始算到最后一个业务核返回，已包含中间的调度等待。两者各用自己的计数器算时长。[板端 RunWall 起止](../../../src/a5/platform/onboard/aicpu/kernel.cpp) · [Host 合并和换算](../../../src/common/platform/onboard/host/device_runner_base.cpp)

目前能从代码核实的一项测试条件差异是日志阈值。011 的 native-runner 为 `TIMING`，本批 L0 为 `INFO`。在未设置 `ASCEND_GLOBAL_LOG_LEVEL` 时，Host 初始化分别向 CANN 请求 WARNING 和 INFO。AICPU 入口、初始化、监督和退场路径中存在 INFO 调用，其中一部分位于 RunWall 内。六段链的日志对照和 L2 生命周期分段已回填，见上方同卡实验。[011 runner](https://github.com/mihudaner/simpler-a6/blob/ec1aefde98c4371c6ba9b7aa16c57a4a73ddbefe/tests/fdwic/dsv41_scheduler/production/runner.cpp#L298) · [本批 runner](../../../tests/support/a6_calendar/swa/runner.cpp#L299) · [CANN 级别映射](../../../src/common/log/include/common/log_level.h) · [环境变量优先级](../../../src/common/log/host_log.cpp) · [AICPU 入口与退场](../../../src/a5/runtime/host_build_graph/aicpu/aicpu_executor.cpp)

此处历史 GM 批次与本仓还有一项启停差异。旧版 011 从 GM 取本轮 START/EXIT 字，AICPU 发布后刷出对应 cache line。本仓为 START/EXIT 取得一个硬件 CntNotify 槽。二者的业务依赖均可走 HSCB。如果日志对照后窗口外差距仍大，就按 L2 分段核对 START 发布前的核握手，以及观察终点后的 EXIT/ACK。当前结果只量到了整体差值。[011 GM 生命周期槽](https://github.com/mihudaner/simpler-a6/blob/ec1aefde98c4371c6ba9b7aa16c57a4a73ddbefe/src/a5/runtime/host_build_graph/host/state.h#L489-L508) · [本仓生命周期槽](../../../src/a5/runtime/host_build_graph/host/state.h#L501) · [AICPU 启停](../../../src/a5/runtime/host_build_graph/aicpu/aicore_lifecycle.cpp#L263)

板端 Host 已支持发出非零的 `device_wall.<phase>`。本批回填观察到 L0 只有总窗口，HBG 日历另在 L2 保存 AICPU 发布 START、观察终点的绝对计数。因此先配对同轮的 L2 RunWall 与这两个 AICPU 打点，拆成「发布 START 之前」「发布 START 到观察终点」「观察终点之后」。L0 保留独立实测。这样可以先查看现有日志，再决定针对哪段做改动。[板端 Host 输出](../../../src/common/platform/onboard/host/c_api_shared.cpp#L1399) · [L2 生命周期字段](../../../src/a5/runtime/host_build_graph/host/profiling.cpp#L416) · [离线提取](../../../tests/support/a6_calendar/device_wall.py)

### 核窗口内慢在哪些交接

与 A6 011 相比，本仓 L2 核窗口多 2.613 µs。逐段零间隔多 0.820 µs，100 ns 取整余量约多 0.056 µs，段内错峰少 0.313 µs，五次段间空白合计多 2.050 µs。两份**源码**的 PTO-ISA pin 均为 `01439aa71`。011 的执行说明允许复用 010 的 callable，核实业务二进制是否相同需要该次实际加载的 callable 记录。等待实现也有差异，011 等硬件 WaitSpr，本仓检查本核 SCB0。单独量这项差异需要固定其余条件。[011 PTO-ISA pin](https://github.com/mihudaner/simpler-a6/blob/ec1aefde98c4371c6ba9b7aa16c57a4a73ddbefe/pto_isa.pin) · [本仓 pin](../../../pto_isa.pin) · [本仓 HSCB 等待](../../../src/a5/runtime/host_build_graph/aicore/calendar_hscb.h)

| L2 段间空白，均值 µs | t0→t1 | t1→t2 | t2→t3 | t3→t4 | t4→t5 |
| -------------------- | ----: | ----: | ----: | ----: | ----: |
| A6 011，原表十轮重新取均值 | 0.567 | 0.547 | 0.422 | 0.593 | 0.394 |
| 本仓 A6 | 1.127 | 1.219 | 0.523 | 1.247 | 0.454 |
| 本仓减 011，按原精度 | +0.560 | +0.672 | +0.101 | +0.654 | +0.060 |

t1→t2、t3→t4、t0→t1 三处合计约 1.89 µs，占新增段间空白的 92%。表中采用「前段最后一次业务核返回 → 后段最早入核」，原表另有从 runtime `finish_cycles` 到后继的首核/P50/P95；两种起点适合回答不同问题。[011 逐边测量定义](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md)

## 三种模型各自回答什么

| 来源 | 输入与约束 | 怎样使用结果 |
| ---- | ---------- | ------------ |
| #3410 七例格点 | 每轮 L2 的业务成员时长向下取整到 100 ns，保留完成依赖、MIX 同 block 共同起点、`sync_start` 和两类核容量。零间隔允许重排落核。固定 1 µs 保留实际落核与核内先后，核内交接和依赖交接各约束下一组的最早起点，汇合处取最晚门槛 | 格点零间隔给出下界和已找到的可执行上界。只有上下界重合才记作该轮最优。两种模型都从本机 L2 复算。[A6 格点实现](../../../tests/support/a6_calendar/grid_bounds.py) |
| 主线 Host 候选排表 | 冷进程取同一批行成本，回放每个实际生成的合法排表。候选之间可以换核和顺序。1 µs 模型在该组输入和 worker 都就绪后收一次交接费 | 零间隔和 1 µs 分别挑分数最低的候选，记录各自的 plan 和 iteration。多图按 key 留存，仅有完整的单一外层图时计算整例比率。当前 `dbdf8dd1b` 有该入口，A5 七例同批的公开数字来自上面的 #3410。[主线产生日志](https://github.com/hw-native-sys/simpler/blob/dbdf8dd1b1857f9326bd5fd93fad54c41a609552/src/a5/runtime/host_build_graph/host/calendar_cache.h#L395-L437) · [主线测量约定](https://github.com/hw-native-sys/simpler/blob/dbdf8dd1b1857f9326bd5fd93fad54c41a609552/.claude/skills/dsv41-scheduler-benchmark/SKILL.md) |
| 011 六段单波链 | 每段取最慢成员的 `kernel_end − kernel_start`，向下取整到 0.1 µs，再把六段相加。链上固定有五个依赖交接，1 µs 参考等于该和加 5 µs | 核窗口逐轮满足「六段零间隔 + 取整余量 + 段内错峰 + 五处段间空白」。段间空白从前段最后一次业务返回到后段最早入核。另列从前段最后一个 runtime `finish` 到后继各成员起点的分布。[A6 六段拆分](../../../tests/support/a6_calendar/hscb_limits.py) |

## A6 运行路径与已有证据

| 位置 | A5 日历 | 本仓 A6 HSCB 日历 |
| ---- | ------- | ----------------- |
| 核资源与排表 | 32 个 1C2V 簇。Host 排定各核的日历行，AICore 按依赖执行 | 54 个 1C1V 簇，Host 按实际 AIC/AIV 核号绑定。worker 0 还负责初始化本次 HSCB 组 |
| 任务之间通知 | 前驱写 STARS CntNotify 的 ADD 别名，后继检查累计 DONE。#3485 起已移除任务间对端 DMB 提醒 | 合格的完成槽放入 HSCB 组。前驱经本核端口 Record，后继登记阈值，读本核 SCB0 的到达回执。额外的 fan-in 或延迟完成等情况按实际绑定使用 GM，L2 记录覆盖的组与阈值。[Host 绑定](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [核侧等待与报告](../../../src/a5/runtime/host_build_graph/aicore/calendar_hscb.h) |
| 启动与退场 | AICPU 发起生命周期操作并回收 worker | IPC0 / IPC4 服务 AICPU 与 AICore 的派发和应答。六段链中 worker 0 观察硬件终点，再发布 GM 水位让 AICPU 退场。现场已确认本平台的跨 AICore 通知走 HSCB。[现场寄存器回执](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/README.md) |

本仓旧版 `114bb0942` 已在 A6 设备 0 跑通六段 HSCB，三轮均校验 6 路输出、434 次执行和终点 434/434。三轮 L2 的五处交接合计分别为 10.994、6.946、11.169 µs，对应同进程首轮、同进程第二轮、新进程首轮。该版 PTO-ISA 为 `d5008d76`，本轮为 `01439aa71`。12 月 7 日回执还确认 CntNotify/SRAM 与 HSCB 的配对实验已经完成。该回执引用的详细数表留存在黄区，已发布的三轮数据仍可逐条复核。[三轮原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/ea73b5e22fb45abb15095e2edc3c757606d04d73/docs/zh-cn/a6-calendar/README.md) · [历史性能对照与通路记录](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/comparison.md)
