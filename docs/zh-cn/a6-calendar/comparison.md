# A6 日历调度性能对比

A5 没有 HSCB 总线，日历可用 STARS CntNotify 传递完成计数。A6 有 HSCB。本分支先把主线日历的 CntNotify 路径接到 A6，作为后续同卡 HSCB 对照的 A 组。两组固定日历、输入、分块、核上顺序、业务核和同步阈值。

| 已有测量 | 条件与读数 | 能回答什么 |
| --- | --- | --- |
| A6 CntNotify 独立测试 | 96 个核分别向 `SET + 0x20` 写 1，从 SET 读回 96；108 核读回 108。写后 DSB，第 96 名均值 1.336 µs，第 108 名 1.474 µs | A6 核能并发向同一通知计数器上报完成。[原始回填](https://github.com/HaoZhang1024/simpler/blob/2d4396a56/tests/fdwic/a6_dsv41_scheduler/doc/a6-swa-performance-progress.zh-CN.md#L98-L138) |
| A6 六段链，007 的两种 GM 轮询 | 前驱均为 `atomicAdd(1)`。后继原子加零读的 AICore / Device L0 均值为 366.129 / 486.618 µs，改成普通设备读后为 26.044 / 187.595 µs。两版各预热 1 轮、正式 10 轮 | 这是 007 板端上报的均值。归档只有新版代表轮 Worker View；本批重采的原始样本另存。[两版原始报告](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md) |
| A6 六段链，007 的 GM 日历 | 私仓 `calendar-lddev-L2` run9 共 434 次 worker 执行，首核起至末核退 27.732 µs。五次交接依次为 1.618、2.241、2.470、9.753、1.538 µs | t3→t4 的 54 组到 1 组汇合最值得拆分。该样本是 GM 日历的一轮 L2；评估通知收益使用同一版本上两种通知的配对运行。[原始泳道](https://github.com/mihudaner/simpler-a6/blob/ee49baebaacfdebcc688244e2b8e4ccdc77fbd14/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/a6/full_wave_mix_chain/calendar-lddev-L2/swimlane-run9-worker-view.json) |
| 007 SWA 冻结数据 | 15 个计算任务、19 个业务核、25 份参考输出。A6 五块 HC、单 V 的配置预期每轮 645 次核执行 | 可核对工作量和数值。旧 HBG 上的 282.231 µs 与历史动态 percounter 的 239.870 µs 使用各自的实现与工作量。[005 工作量与 HBG 数据](https://github.com/mihudaner/simpler-a6/blob/2f3053ca09bbaa46bd92ca1ffd00f6af5c676293/tests/fdwic/a6_dsv41_scheduler/results/005-swa-a5-baseline-a6-timeouts/README.zh-CN.md) |

## 当前主线移植版 · 同卡记录

12 月 1 日，Ascend960DT_966B7 设备 0 的 007 GM 快版六段链 L0 为 **24.598 µs AICore、184.399 µs Device**。本批 t3→t4 十轮中位数 **2.749 µs**，范围 **1.629–9.962 µs**。约 10 µs 出现在一个样本里；后续对比同时看典型值与慢轮。CntNotify 单核诊断两轮均读回 `0→1→2`，两项业务测量在分配 Host 状态时退出。该批没有 CntNotify 整图 L0，暂不能计算其相对 GM 的收益。[当批回填](https://github.com/HaoZhang1024/simpler-a6/blob/835645b2a35b3e51417aa74f7f931a9d1cdf060c/docs/zh-cn/a6-calendar/README.md#批次与环境)

007 run9 的板端摘录把 t3 末个 DONE 打点到 t4 C 等待结束定位为 9.421 µs。这个区间包含计数可见、后继轮询等因素。隔离报告还记录了保留 CP1 RECORD 映射后，核写 `SET + 0x20` 成功；早期出现 507015 的那轮在启动前释放了映射，SET 读也失败。A6 的 HSCB 54 Cube 组屏障已有成功记录，定向写另一物理核的 DMB 仍缺端点与接收核读回证据。[007 核间通知记录](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md) · [持有映射的 INC 复测](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/ld_dev和cnt_notify累加验证说明.md)

| 用例和指标 | CntNotify | HSCB |
| --- | --- | --- |
| 六段链 AICore L0 / Device L0（µs） | 待黄区首跑 | 后续对照 |
| 六段链 t3→t4 交接（µs） | 待黄区 L2 | 后续对照 |
| SWA AICore L0 / Device L0（µs） | 待黄区首跑 | 后续对照 |
| SWA 关键依赖间隔与距零间隔模型的余量（µs） | 待采集后分析 | 后续对照 |

首轮原始反馈填入[黄区交接文档](README.md#首轮结果填在这里)。L0 采用无泳道轮次的首个业务核开始至最后一个业务核返回，另列 Device wall；L2 另采。段间交接用下一段最早入核减上一段最晚返回，单轮打点可再定位发布、观察和入核之间的时间。将来对比 HSCB 时，在同一张卡交替执行两版，核对每轮排表和工作量。
