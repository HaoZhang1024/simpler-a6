# A6 日历调度性能对比

A5 没有 HSCB 总线，日历可用 STARS CntNotify 传递完成计数。A6 有 HSCB。本分支先把主线日历的 CntNotify 路径接到 A6，作为后续同卡 HSCB 对照的 A 组。两组固定日历、输入、分块、核上顺序、业务核和同步阈值。

| 已有测量 | 条件与读数 | 能回答什么 |
| --- | --- | --- |
| A6 CntNotify 独立测试 | 96 个核分别向 `SET + 0x20` 写 1，从 SET 读回 96；108 核读回 108。写后 DSB，第 96 名均值 1.336 µs，第 108 名 1.474 µs | A6 核能并发向同一通知计数器上报完成。[原始回填](https://github.com/HaoZhang1024/simpler/blob/2d4396a56/tests/fdwic/a6_dsv41_scheduler/doc/a6-swa-performance-progress.zh-CN.md#L98-L138) |
| A6 六段链，007 的 GM 日历 | 私仓 `calendar-lddev-L2` run9 共 434 次 worker 执行，首核起至末核退 27.732 µs。五次交接依次为 1.618、2.241、2.470、9.753、1.538 µs | t3→t4 的 54 组到 1 组汇合最值得拆分。该样本是 GM 日历的一轮 L2；评估通知收益使用同一版本上两种通知的配对运行。[原始泳道](https://github.com/mihudaner/simpler-a6/blob/ee49baebaacfdebcc688244e2b8e4ccdc77fbd14/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/a6/full_wave_mix_chain/calendar-lddev-L2/swimlane-run9-worker-view.json) |
| 007 SWA 冻结数据 | 15 个计算任务、19 个业务核、25 份参考输出。A6 五块 HC、单 V 的配置预期每轮 645 次核执行 | 可核对工作量和数值。旧 HBG 上的 282.231 µs 与历史动态 percounter 的 239.870 µs 使用各自的实现与工作量。[005 工作量与 HBG 数据](https://github.com/mihudaner/simpler-a6/blob/2f3053ca09bbaa46bd92ca1ffd00f6af5c676293/tests/fdwic/a6_dsv41_scheduler/results/005-swa-a5-baseline-a6-timeouts/README.zh-CN.md) |

## 当前主线移植版 · 同卡记录

| 用例和指标 | CntNotify | HSCB |
| --- | --- | --- |
| 六段链 AICore L0 / Device L0（µs） | 待黄区首跑 | 后续对照 |
| 六段链 t3→t4 交接（µs） | 待黄区 L2 | 后续对照 |
| SWA AICore L0 / Device L0（µs） | 待黄区首跑 | 后续对照 |
| SWA 关键依赖间隔与距零间隔模型的余量（µs） | 待采集后分析 | 后续对照 |

首轮原始反馈填入[黄区交接文档](README.md#首轮结果填在这里)。L0 采用无泳道轮次的首个业务核开始至最后一个业务核返回，另列 Device wall；L2 另采。段间交接用下一段最早入核减上一段最晚返回，单轮打点可再定位发布、观察和入核之间的时间。将来对比 HSCB 时，在同一张卡交替执行两版，核对每轮排表和工作量。
