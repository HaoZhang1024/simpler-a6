# A6 与 A5 · 日历调度性能对比

本轮指标是每个平台的实测 AICore 窗口与本平台调度模型之间的差值。A5 与 A6 的核数、MIX 配比和每个业务核的时长各自进入模型。A6 上某个 kernel 本身执行得快或慢，会直接改变它自己的零间隔参考。要评价调度，优先看同平台的差值，再用 L2 找到时间花在等后继、等核还是同一波各核起跑错开。[黄区本轮执行与回填](README.md)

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

## 近期六段链 · 011 批次

011 有更新的六段链数据，实验采用不同版本的业务成员和 runtime，按批次单列。A5 主线 `cb472b262` 与合并版 `a9974243f` 同卡交错测试，两者的零间隔模型均为 3.680 µs。下表 A5 取合并版，A6 取 011 已发表的 HSCB 版本 `ec1aefde9`。本仓重基后的 A6 是第三列，收到新回填再更新。[011 实测、轮数及计算脚本](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md)

| 指标，µs | A5 · 011 | A6 HSCB · 011 参考 | 本仓 A6 HSCB · 本轮 |
| -------- | -------: | -----------------: | ------------------- |
| 物理核，每轮成员数 | 32C + 64V，386 | 54C + 54V，434 | 54C + 54V，预期 434 |
| AICore L0 均值 | 11.070 | 8.329 | 待测 |
| Device L0 均值 | 60.539 | 148.470 | 待测 |
| L2 业务核窗口均值 / P50 | 11.936 / 11.988 | 9.886 / 9.900 | 待测 |
| 逐段零间隔 / 加五次 1 µs，均值 | 3.680 / 8.680 | 3.020 / 8.020 | 待测 |
| 同一段内成员错峰之和，均值 | 4.685 | 4.088 | 待测 |
| 五次段间空白之和，均值 | 3.283 | 2.521 | 待测 |

011 的 A6 上，六段链的业务核窗口比 A5 短，Device 总时延更长。用 A6 自己的 L2 来拆，9.886 µs 由四部分组成：逐段零间隔 3.020、向下取整的余量约 0.257、段内错峰 4.088、五处段间空白 2.521 µs。新分支优先看这后两项，再结合每处交接的首个、P50、P95 后继定位。Device wall 另列，避免把生命周期和退出时间算进核间调度。[011 逐段算法](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/handoff.py)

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
| 任务之间通知 | 前驱写 STARS CntNotify 的 ADD 别名，后继检查累计 DONE。适用的边上，AIV 还能提醒对端 DMB | 合格的完成槽放入 HSCB 组。前驱经本核端口 Record，后继登记阈值，读本核 SCB0 的到达回执。额外的 fan-in 或延迟完成等情况按实际绑定使用 GM，L2 记录覆盖的组与阈值。[Host 绑定](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [核侧等待与报告](../../../src/a5/runtime/host_build_graph/aicore/calendar_hscb.h) |
| 启动与退场 | AICPU 发起生命周期操作并回收 worker | IPC0 / IPC4 服务 AICPU 与 AICore 的派发和应答。六段链中 worker 0 观察硬件终点，再发布 GM 水位让 AICPU 退场。现场已确认本平台的跨 AICore 通知走 HSCB。[现场寄存器回执](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/README.md) |

本仓旧版 `114bb0942` 已在 A6 设备 0 跑通六段 HSCB，三轮均校验 6 路输出、434 次执行和终点 434/434。三轮 L2 的五处交接合计分别为 10.994、6.946、11.169 µs，对应同进程首轮、同进程第二轮、新进程首轮。该版 PTO-ISA 为 `d5008d76`，本轮为 `01439aa71`。12 月 7 日回执还确认 CntNotify/SRAM 与 HSCB 的配对实验已经完成。该回执引用的详细数表留存在黄区，已发布的三轮数据仍可逐条复核。[三轮原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/ea73b5e22fb45abb15095e2edc3c757606d04d73/docs/zh-cn/a6-calendar/README.md) · [历史性能对照与通路记录](https://github.com/HaoZhang1024/simpler-a6/blob/ebfc30719349ddcc2609be157f53979cc90b1eb9/docs/zh-cn/a6-calendar/comparison.md)
