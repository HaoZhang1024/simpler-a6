# A5 与 A6 日历调度对比

## 12 月 15 日 · A6 首轮超时定位

[黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/5399f8ecbb30f98bd1bf125cc80179fe05f54061/docs/zh-cn/a6-calendar/README.md) 对应 `a4b23a4e1`、Ascend960DT_966B7、54C + 54V、CANN 9.3.0（1022）、PTO-ISA `b226bae3f`。构建通过，6 个用例在首轮超时。SWA 的 L0 和 L2 都能复现，Lowlat 关闭 PGO 也出现相同现象。

| 用例 | 独立 Cube 任务 | 独立 Vector 任务 | MIX 任务 | MIX 块数 | 首轮 |
| --- | ---: | ---: | ---: | ---: | --- |
| Engram | 1 | 2 | 0 | 0 | 通过 |
| MPMD 菱形 | 2 | 2 | 0 | 0 | 通过 |
| 六段 MIX 链 | 1 | 1 | 4 | 163 | 超时 |
| SWA | 3 | 8 | 4 | 188 | 超时 |
| C2A full | 6 | 13 | 6 | 198 | 超时 |
| C1A reindex | 4 | 9 | 6 | 198 | 超时 |
| C1A reuse | 3 | 8 | 4 | 128 | 超时 |
| Lowlat | 236 | 598 | 325 | 7,239 | 超时 |

统计来自本轮打包的可执行任务。1C1V 的一个 MIX 块由一个 Cube 和一个 Vector 协作执行。通过的两例都用了 Vector，只有失败的六例需要 MIX 汇合。蓝区用一个簇、三个任务也复现了异常，成员总数不足以解释这个分布。

### 根因与修正

[主线 #3588](https://github.com/hw-native-sys/simpler/pull/3588) 让 [Host](../../../src/a5/runtime/host_build_graph/host/calendar_template.cpp) 将小的同步序号直接编码到执行行的 `mix_delta`。此时 `compact_join` 持有序号，`join` 表指针为空。序号超出编码范围时，Host 仍生成独立的 `CalendarLocalJoin` 表。

```text
六段链 t0 只用 Cube
  → t1 是第一个 MIX，Cube 和 Vector 需要汇合
  → Vector 在 SSBUF 写入到达序号，等待 Cube 放行
  → Cube 读取本行要求的 Vector 序号
      故障版 1C1V 路径直接访问空的 join 表
      修正版从行内取序号，表式行才读 join 表
  → Cube 确认 Vector 到达、前驱满足后放行，继续执行后续阶段
```

[故障行](https://github.com/HaoZhang1024/simpler-a6/blob/a4b23a4e1176b5aa175ee8d26f3c14aa3262c043/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L843-L850) 由 UBSan 在 1C1V CPU 执行测试中复现，报 `member access within null pointer of type 'const CalendarLocalJoin'`。[修正](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h) 统一了序号解码，保留 HSCB 分组、启停和 PGO。相同测试修正后通过。

设备记录中的 `ready_queue_plus_one=1` 表明 Cube 0 已发布 HSCB 组初始化完成。六段链 `sink=5 target=434 observed=0` 表示终点还没有发布完成水位。这个值无法说明 t0 是否已经执行。真机复测先看数值校验、五次 HSCB 等待、终点 434/434 和正常退场，再看时延。

### 本批已有测量

| 用例 | AICore L0 均值 / P50（µs） | Device L0 均值（µs） | L2 窗口均值 / P50（µs） | HSCB 组数 |
| --- | ---: | ---: | ---: | ---: |
| Engram | 130.486 / 130.272 | 159.513 | 129.388 / 128.909 | 1 |
| MPMD 菱形 | 6.795 / 6.881 | 36.733 | 7.896 / 8.028 | 2 |

菱形 AICore L0 比 12 月 8 日的 3.993 µs 多 2.802 µs。它没有 MIX 任务，单独跟踪这项变化。冷启动 Host 候选 3.837 µs 属于模型估计，具体开销需要由同版本设备分段确认。

## 主线日历在 A6 上的通用调度

本轮基于 `aa7273519`。黄区在[交接页](README.md)回填七例和 Lowlat 实测。这里保留比较方法与已测数据。

| 对象 | 看什么 | 参考 |
| --- | --- | --- |
| 七例 | 同一用例的 AICore L0 与固定分核 1 µs 模型的差值和相对偏差，同时看零间隙下界 | 下方 A5 七例和 A6 12 月 8 日批次 |
| 六段 MIX 链 | 从前段最后一个业务 kernel 返回，到后段第一个业务 kernel 启动，逐段比较五次间隔 | A6 12 月 11 日逐段 L2 |
| Lowlat | 全图 L0、L2 核窗口、43 对 O-A → O-B 间隔的均值和分位数、HSCB 等待成员覆盖 | A6 首批共享槽 1.297 µs，旧实验 B 组 0.318 µs |

AICore L0 包含计算和调度。七例的模型用各自设备的 L2 成员时长、依赖和落核计算，保留两台设备的计算差异。相对偏差按 `(AICore L0 / 1 µs 模型 − 1) × 100%` 计算。它反映相对模型的差距，直接观察调度间隔时看六段链和 Lowlat。Lowlat 的占时回放关闭 PGO，单独列出。

### 本轮如何选同步通路

```text
用例提交任务、依赖、块数和同步约束
  → 主线日历排到 54 个 1C1V 簇，保留预绑定执行和 L2 采集
  → Host 检查每个计数槽的贡献者和等它的后继
      多前驱汇合需要轮询的槽 → 保持 GM 可读
      直接依赖和汇合共用槽，且 HSCB 有余量
        → 沿真实依赖挑选一条覆盖后继块数最多的链，分出一个累计计数槽
      绑定时确认整槽任务可在返回时发布完成 → 分配 HSCB 组
      其他槽 → 由 GM 记录完成
  → AICore 在业务返回时发布，后继等到对应阈值再继续
  → L2 根据实际等待事件统计整图和投影交接
```

[Host 选链](../../../src/a5/runtime/host_build_graph/host/calendar_image.cpp)只在单阶段普通图上拆槽，两条无依赖的路径分别计数，避免先完成的路径提前放行另一条。每个槽的阈值由块数和每块参与角色数重新累加。[绑定逻辑](../../../src/a5/runtime/host_build_graph/host/calendar_bind.cpp)保留已有组的顺序，整图最多使用 8 组。A6 的 START/EXIT 仍使用 CntNotify。此次保留 1C1V 上的簇内配合和屏障指令，A5 依赖第二个 Vector 的自动屏障排表仍由 1C2V 使用。

蓝区用完整 Lowlat 图核对 Host 排表。沿用旧共享槽规则时有 7 组 HSCB，O-B 的 860 个成员全部等 GM。通用选链后使用 8 组，860 个成员都分到 HSCB。用例没有传入路径选择参数。黄区从三轮 129 次交接、2,580 个接收成员读取真实等待事件，核对静态分配与硬件表现。

## 历史实验 · HSCB 与硬件屏障

旧版为三组投影交接分别指定了通路。 12 月 15 日实测，B 平均等待 0.318 µs，三轮均值都低于 C 和 D。相对三组中次快的 D，B 的交接均值低 80.1%，整图 L2 窗口短 32.795 µs（0.44%）。这组实验用于评估可用的同步方式。当前版本已移除 B、C、D 指定策略的接口。

[黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/789301fa528821f1f523ab21d111b819814950cb/docs/zh-cn/a6-calendar/README.md) 使用 `d44da1294`，设备 0（Ascend960DT_966B7，54C + 54V），CANN 9.3.0（1022），WARNING，在线 PGO 关闭。三组共用同一构建和 callable，9 轮逐核任务顺序相同。每轮均通过 30,171 条执行记录、646 个通信包和 2,233 条依赖的检查，无缺失和超时。

O-A 是 `proj_o_a_quant`，O-B 是 `proj_o_b`。间隔从 O-A 最后一个成员返回到 O-B 第一个 Cube 块启动。每组 3 轮，每轮 43 对，[统计脚本](https://github.com/HaoZhang1024/simpler-a6/blob/d44da12948431d2f1228d353553819fa9cb0e3dd/tests/support/a6_calendar/lowlat_compare.py) 把每组 129 个间隔合并计算均值、P50、P95 和最大值。时间单位均为 µs。

| 指标 | B 独立 HSCB | C 硬件屏障 | D 组合 |
| ---- | ----------: | ---------: | -----: |
| 逐轮 HWTS / HSCB / GM 对数 | 0 / 43 / 0 | 39 / 0 / 4 | 39 / 4 / 0 |
| 三轮各自均值 | 0.315 / 0.319 / 0.318 | 1.647 / 1.618 / 1.645 | 1.608 / 1.595 / 1.599 |
| 投影交接均值 | 0.318 | 1.636 | 1.601 |
| P50 | 0.304 | 1.714 | 1.724 |
| P95 | 0.408 | 1.933 | 1.960 |
| 最大值 | 0.624 | 2.022 | 2.075 |
| 可用屏障的 39 对均值 | 0.319 | 1.726 | 1.735 |
| 第 1、2、21、40 对均值 | 0.301 | 0.768 | 0.296 |
| 整图 L2 窗口均值 | 7483.619 | 7528.053 | 7516.414 |

### 哪些交接决定了结果

- **能用屏障的 39 对决定了排名。** B 和 D 在这 39 对上分别使用 HSCB 和 HWTS，平均 0.319 和 1.735 µs。改为独立计数后，每对平均少等 1.416 µs。其余 4 对在这两组都使用 HSCB，均值只差 0.005 µs。按三轮逐对均值，B 在 40/43 对上同时快于 C 和 D。
- **D 相对 C 只替换了 4 对。** 第 1、2、21、40 对从 GM 计数切到 HSCB，均值从 0.768 降到 0.296 µs。另 39 对仍等硬件屏障，所以整组均值仅缩短 0.035 µs，P95 反而高 0.027 µs。仅凭 4 对的差值还难以判断阈值大小是否影响 HSCB 性能。
- **关注整图时要看单独的窗口读数。** B 比 C 短 44.434 µs（0.59%），比 D 短 32.795 µs（0.44%）。这些数字来自带采集的 L2 回放。本批没有同构建的原版对照或 L0 数据，无法据此推算整模型收益。

### 同步通路和 A5 参照

**HSCB** 使用 [Record 和 Wait](../../../src/a5/runtime/host_build_graph/aicore/calendar_hscb.h#L130-L169) 传递完成计数。B 和 D 都分配了独立的第 7 号组。B 的 43 对每对都有 20 个 O-B 成员等到阈值，阈值从 32 逐次增加到 1,376。D 只给 4 对计数，阈值为 32、64、96、128。原版的 43 个 O-A 分散在 16 个共享槽，均受多前驱汇合约束，投影交接没有使用 HSCB。

**HWTS** 在这里指日历泳道的硬件屏障标签。A6 的 [1C1V 屏障](https://github.com/HaoZhang1024/simpler-a6/blob/d44da12948431d2f1228d353553819fa9cb0e3dd/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L561-L605) 要求簇内 Vector 通知 Cube，所有 Cube 汇合后再放行 Vector。O-A 只在 16 个簇工作，其他 38 个簇也要参加。C 和 D 实测每轮 108 个核各通过 39 次屏障。还需结合各核实际到达时间，才能分开计算等其他核到齐和屏障放行各花了多久。

A5 的 [#3588](https://github.com/hw-native-sys/simpler/pull/3588) 支持[提前发出同步信号](https://github.com/hw-native-sys/simpler/blob/f979c1c8b221524588b5d4356a5c17cc39cf9cec/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L2049-L2086)。复核蓝区 A5 单轮 L2，728 个带屏障标签的 O-B 成员中，722 个的 `handoff_wait_barrier` 区间覆盖了 O-A 最后一个成员的返回时刻。该批 A6 在[下一行入口](https://github.com/HaoZhang1024/simpler-a6/blob/d44da12948431d2f1228d353553819fa9cb0e3dd/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L1280-L1293)执行屏障。两侧覆盖的任务对和同步时序都不同，A5 的 0.121 µs 和 A6 的 1.726 µs 是任务交接间隔，不能按两者之比估计屏障指令的硬件速度。

与下方单轮历史数据相比，B 的交接均值较 A6 原版 1.297 µs 低 75.5%，P95 从 2.249 降到 0.408 µs。相对 A5，B 均值仍长 0.126 µs，P95 短 0.342 µs。A5 也使用 16 个 MIX 块，1C2V 和 1C1V 分别对应 48 和 32 个执行成员。

## DS4.1 Lowlat 单卡调度间隔

以下是 12 月 15 日首批单轮 L2。A6 使用原版共享计数槽。

A6 原版的投影交接平均比 A5 多等 1.105 µs，P50 和 P95 分别多 1.014 和 1.499 µs。两端都关闭在线 PGO，采用同一份 [Lowlat 任务表](../../../tests/support/a6_calendar/lowlat_1card/schedule.csv)，保留 1,159 个任务和 2,233 条依赖，均使用本卡 GM 模拟七个通信对端。

O-A 指 `proj_o_a_quant`，O-B 指 `proj_o_b`。交接间隔从 O-A 最后一个成员返回到 O-B 第一个 Cube 块开始，单位 µs。两端各取单轮 L2 内的 43 个间隔，升序第 22 和第 41 个分别为 P50 和 P95。等待标签按 O-B 的 860 个执行成员计数。

| 指标 | A5 单卡 | A6 原版 · 共享槽 |
| ---- | ------: | ---------------: |
| 平均间隔 | 0.192 | 1.297 |
| P50 | 0.119 | 1.133 |
| P95 | 0.750 | 2.249 |
| 最短间隔 | 0.108 | 0.399 |
| 最长间隔 | 0.807 | 3.075 |
| O-A 执行成员 | 16 × 3 = 48 | 16 × 2 = 32 |
| O-B 执行成员 | 20 | 20 |
| 每轮全图执行记录 | 37,410 | 30,171 |
| O-B 有硬件屏障标签的交接 | 38 / 43 | 0 / 43 |
| 整图 HSCB 等待 | 不适用 | 7 组，282 条等待满足事件 |
| O-B 有 HSCB 等待记录的交接 | 不适用 | 0 / 43 |
| O-B `hardware_barrier` | 728 | 0 |
| O-B `periodic_counter` | 91 | 832 |
| O-B `direct_cnt_notify` | 5 | 15 |
| O-B `initial_ready` | 4 | 13 |
| O-B `none` | 32 | 0 |
| 正常连续 3 轮 | 通过，每轮 646 包 | 通过，每轮 646 包 |
| 漏通知后来源 1 计数 | 87 / 88 | 87 / 88 |
| 漏通知后缺失记录 | 5,240 | 5,240 |
| 首批报告超时的块数 | 9 | 19 |
| 最终清理 | 完成 | 完成 |

**A5 有 38 对交接观测到硬件屏障，平均间隔 0.121 µs。** 它们是按任务表排序的第 3 至 40 对，范围 0.108–0.148 µs。其中 30 对的 20 个 O-B 成员全部带有 `hardware_barrier` 标签，另 8 对各有 16 个成员带此标签。最慢的五对是前两对和最后三对，均未观测到硬件屏障，平均 0.731 µs，范围 0.608–0.807 µs。标签按整组统计，首个启动的成员未必带此标签。

**A6 原版的整图启用了 HSCB，43 对投影交接均未观察到 HSCB 等待。** 离线排表显示，43 个 O-A 使用的累计计数槽都与多前驱汇合任务的生产者共用。[绑定代码](../../../src/a5/runtime/host_build_graph/host/calendar_bind.cpp#L34-L60) 让这些槽走 GM。860 个 O-B 成员中，832 个记录了周期轮询，占 96.7%。`direct_cnt_notify` 是通用等待标签，具体通路需结合组号和阈值确认。

A6 整图的 30,171 条记录中，直接计数 14,684 条、SSBUF 7,239 条、周期轮询 6,345 条、无标签 1,600 条、首次检查已就绪 303 条。终点 HSCB 水位列表为空。漏通知测试中，多个块可同时报告第一次超时，9 和 19 都在首批 40 块的预期范围内。

- A5 使用 [#3605 合入版](https://github.com/hw-native-sys/simpler/commit/f979c1c8b221524588b5d4356a5c17cc39cf9cec) 的单卡用例，在 950DT 设备 7（32C + 64V）上补采一轮。按[原始核返回和启动事件](https://github.com/hw-native-sys/simpler/blob/f979c1c8b221524588b5d4356a5c17cc39cf9cec/tests/st/a5/host_build_graph/ds4_1_lowlat_2card/test_ds4_1_lowlat_2card.py#L210-L242) 复算 43 个间隔。连续三轮和故障数据取 [上游单卡实测记录](https://github.com/hw-native-sys/simpler/pull/3605#issuecomment-7698718482)。
- A6 使用 [38241575a 的单卡回放](https://github.com/HaoZhang1024/simpler-a6/blob/38241575a4c55f60aace6a2e70ab5a25860298e4/tests/support/a6_calendar/lowlat.py)，设备 0，54C + 54V。[黄区实测回执](https://github.com/HaoZhang1024/simpler-a6/blob/412d6da1732ab2b21614323bc2171bf474a36f56/docs/zh-cn/a6-calendar/README.md) 记录了三项检查。A6 的 MIX 取两个原始 Vector 占时预算中的较大值，A5 则保留两个并行 Vector 成员。
- A5 包含 [#3588 日历交接优化](https://github.com/hw-native-sys/simpler/pull/3588)。A6 在 `95686e481` 基础上移植此用例。后续同卡三组对照使用 [MIX → Cube 排表策略](https://github.com/HaoZhang1024/simpler-a6/blob/d44da12948431d2f1228d353553819fa9cb0e3dd/src/a5/runtime/host_build_graph/host/calendar_mix_handoff.h) 分别核验各条通路。

## 六段 MIX 链实测调度间隔

每次交接从前段最后一个业务核返回到后段第一个业务核开始，即 `min(后段 kernel_start) − max(前段 kernel_end)`。两端的业务计算都在区间外。两边各取 10 轮 L2，单位 µs。正差表示 A6 等得更久。

| 任务交接 | A5 均值 | A6 均值 | A6 − A5 | A5 P50 | A6 P50 |
| -------- | ------: | ------: | ------: | -----: | -----: |
| t0→t1 Cube → MIX | 0.450 | 1.117 | +0.667 | 0.424 | 1.161 |
| t1→t2 MIX → Vector | 0.704 | 1.045 | +0.341 | 0.701 | 0.988 |
| t2→t3 Vector → MIX | 0.619 | 0.447 | −0.172 | 0.616 | 0.395 |
| t3→t4 MIX → 单块 MIX | 1.198 | 1.087 | −0.111 | 1.185 | 1.160 |
| t4→t5 单块 MIX → MIX | 0.383 | 0.386 | +0.003 | 0.382 | 0.382 |
| 五次交接合计 | 3.354 | 4.083 | +0.729 | 3.258 | 3.985 |
| 平均每次交接 | 0.671 | 0.817 | +0.146 | — | — |

A6 每次交接平均多 0.146 µs。差异集中在前两次，全簇 Cube → MIX 和 MIX → Vector 合计多 1.008 µs。中间两次合计短 0.283 µs，最后一次只差 0.003 µs。合计取每轮五次之和再统计，P50 为中位数。原始报告各列独立舍入。

[A5 12 月 3 日 011 B 批](https://github.com/mihudaner/simpler-a6/blob/cfcedc28fa98d48566190d5aabca8c5f9d198176/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md#l2-十轮逐段间隙) 使用 32C + 64V，每轮 386 次成员执行。[A6 12 月 11 日 HSCB](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md) 使用 54C + 54V，每轮 434 次成员执行。两批调度代码和成员数不同，间隔包含前驱收尾、依赖通知、等待与后继准备。单靠这一组差值无法分离 HSCB 的贡献。

段内错峰另计。每段跨度减去该段最慢成员时长，六段合计 A5 为 4.590 µs，A6 为 5.639 µs。上表只计段与段之间的空白。

同一核上相邻两次执行之间，还可能穿插其他核的工作。例如 Cube 从 t1 到 t3 的等待覆盖了 Vector 执行 t2 的时间。按任务依赖看，t1→t2 和 t2→t3 两段空白可以单独量出，t2 的计算时间也随之排除。

## 七个固定切片相对各自 1 µs 模型的偏差

七例报告提供整图实测和模型。下表取 `本机 PGO L0 − 本机 1 µs 模型`，百分比再除以本机模型时间。负值表示整图跑得比模型快。多条依赖可以重叠，该差值不能换算成每次交接的平均耗时。

| 固定切片 | A5 偏差 µs | A6 偏差 µs | A5 相对模型 | A6 相对模型 |
| -------- | ---------: | ---------: | ----------: | ----------: |
| SWA | −1.389 | −1.567 | −1.18% | −0.74% |
| C2A full | −4.107 | −1.242 | −2.38% | −0.35% |
| C1A reindex | −3.751 | +0.925 | −2.41% | +0.26% |
| C1A reuse | −2.899 | −0.858 | −2.16% | −0.27% |
| Engram | +3.173 | +0.800 | +3.55% | +0.62% |
| 六段 MIX 链 | −3.438 | +0.425 | −38.98% | +4.92% |
| 均衡 MPMD 菱形 | +0.066 | +0.393 | +1.82% | +10.91% |

[A5 #3556](https://github.com/hw-native-sys/simpler/pull/3556) 取修正后的 `68f4f347d`，七例各 10 轮 L0、10 轮 L2。每例的实测与模型对应同一版本，L2 单独采集。该版用本地窗口提前绑定调用，并调整 MIX 核间交接。六段链 L0 从 9.7661 降至 5.3816 µs，原报告没有逐边数据。上方五次交接仍采用有完整明细的 011 B 批。

[A6 12 月 8 日七例](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md) 取 `019cbf428` 加两处现场构建修正。七例各 10 轮 L0。六段链 10 轮 L2，其余各 5 轮。五个业务切片相对模型的偏差为 −0.74% 到 +0.62%。12 月 11 日只补采了六段链 L2。

### 七例 L0、零间隙下界和 1 µs 模型原始均值（µs）

| 固定切片 | A5 L0 | A6 L0 | A5 零间隙 | A6 零间隙 | A5 1 µs | A6 1 µs |
| -------- | ----: | ----: | --------: | --------: | ------: | ------: |
| SWA | 116.0909 | 208.773 | 107.60 | 200.680 | 117.48 | 210.340 |
| C2A full | 168.5330 | 355.058 | 153.84 | 339.840 | 172.64 | 356.300 |
| C1A reindex | 151.6686 | 356.305 | 139.12 | 342.360 | 155.42 | 355.380 |
| C1A reuse | 131.3512 | 318.922 | 126.25 | 309.300 | 134.25 | 319.780 |
| Engram | 92.5927 | 129.540 | 87.42 | 123.080 | 89.42 | 128.740 |
| 六段 MIX 链 | 5.3816 | 9.065 | 3.82 | 3.640 | 8.82 | 8.640 |
| 均衡 MPMD 菱形 | 3.6859 | 3.993 | 1.62 | 1.600 | 3.62 | 3.600 |

PGO L0 取 AICore 窗口，包含计算和期间的调度等待。零间隙模型保留任务依赖、核类型容量、MIX 共启和 `sync_start`，允许重新落核。1 µs 模型保留采集时的落核与核内顺序，同核交接和依赖放行分别按 1 µs 约束起点，取较晚者。两列模型使用 100 ns 格点。

L1 整图窗口也包含调度等待。若要用 L1 估计整图的计算时间，需要提取每个成员的核内时长，按实测落核、依赖和核内顺序回放零交接开销模型，再与 L0 比较。[L1 和 L2 的打点位置](../../dfx/chip-swimlane-profiling.md#a5-hbg-calendar)

A5 共 70/70 轮证明最优。A6 共 36/40 轮证明最优，其中 C1A reindex 有 1/5 轮证明最优，五轮均值的下界和可执行上界分别为 342.360 和 342.860 µs。百分比保留各自原报告的精度。

A6 设备 0，Ascend960DT_966B7，CANN 9.3.0（1022），WARNING，PTO-ISA `b226bae3f`。C2A full 首次设备识别超时，重试后完成。两处构建修正已随 [ff4f1003c](https://github.com/HaoZhang1024/simpler-a6/commit/ff4f1003c5272df0bd3f983448d5c2c2c141888a) 交付。[黄区交接与回填](README.md)

### A6 七例的设备时间和核窗口

两批日志等级均为 WARNING。除首个时间列外，均为 12 月 8 日数据，单位 µs。L0 窗口外时间按同批 Device 均值减 AICore 均值计算。最后一列来自冷进程 Host 候选排表，和上表按正式 L2 样本求得的零间隙下界分开统计。[七例回执](https://github.com/HaoZhang1024/simpler-a6/blob/412d6da1732ab2b21614323bc2171bf474a36f56/docs/zh-cn/a6-calendar/README.md) · [冷进程原始记录](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

| 用例 | 12 月 7 日 L0 核窗口 | 12 月 8 日 L0 核窗口 | L0 Device | L0 窗口外 | L2 核窗口 | 冷启动零间隙候选 |
| ---- | -------------------: | -------------------: | --------: | --------: | --------: | ---------------: |
| SWA | 211.163 | 208.773 | 261.209 | 52.436 | 213.112 | 217.060 |
| C2A full | 361.818 | 355.058 | 407.785 | 52.727 | 360.801 | 389.837 |
| C1A reindex | 357.890 | 356.305 | 407.869 | 51.564 | 359.952 | 375.636 |
| C1A reuse | 321.270 | 318.922 | 370.497 | 51.575 | 324.327 | 325.922 |
| Engram | 131.813 | 129.540 | 180.733 | 51.193 | 128.981 | 152.392 |
| 六段 MIX 链 | 9.873 | 9.065 | 63.237 | 54.172 | 12.658 | 5.435 |
| 均衡 MPMD 菱形 | 3.814 | 3.993 | 52.728 | 48.735 | 4.013 | 4.810 |

12 月 8 日的七例中，L0 窗口外均值在 48.735 到 54.172 µs 之间。窗口外时间包含设备启动和退出。业务核之间的调度间隔计入核窗口。

## 12 月 11 日 A6 六段链 L2

设备 0（54C + 54V），CANN 9.3.0（1022），WARNING。实测版本 `6c1a7e3a1` 基于主线 `95686e481`，PTO-ISA 为 `b226bae3f`。与 12 月 8 日同为 1 轮预热、10 轮正式，每轮 434 次成员执行，五个等待阈值、终点 434/434 和退场全部通过。10 轮共记录 2170 条 HSCB 等待满足，两类 HWTS 等待计数均为 0。[黄区实测原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

[四批六段链回执](https://github.com/HaoZhang1024/simpler-a6/blob/412d6da1732ab2b21614323bc2171bf474a36f56/docs/zh-cn/a6-calendar/README.md) 均记录了每轮 434 个成员、五个 HSCB 阈值（54、162、216、324、326）和 434/434 终点。12 月 7 日取 WARNING 补采。链上有五次交接，固定 1 µs 模型等于零间隙模型加 5 µs。

| L2 指标，均值 µs | 011 参考 | 12 月 7 日 | 12 月 8 日 | 12 月 11 日 | 11 日减 8 日 |
| ---------------- | -------: | ---------: | ---------: | ----------: | -----------: |
| 核窗口 | 9.886 | 12.183 | 12.658 | 13.420 | +0.762 |
| 零间隙模型 | 3.020 | 3.740 | 3.640 | 3.380 | −0.260 |
| 1 µs 调度模型 | 8.020 | 8.740 | 8.640 | 8.380 | −0.260 |
| 段内起跑错峰 | 4.088 | 4.087 | 5.183 | 5.639 | +0.456 |
| 五处段间空白之和 | 2.521 | 4.046 | 3.548 | 4.083 | +0.535 |
| 量化余项 | ≈0.26 | 0.310 | 0.287 | 0.318 | +0.031 |

12 月 11 日的 L2 核窗口比 12 月 8 日长 0.762 µs。把各自的计算下界作为基线，差值来自段间空白 +0.535 µs、段内起跑错峰 +0.456 µs，零间隙下界下降 0.260 µs 抵消了一部分。量化余项由核窗口减其他三项得到。数值来自两批各 10 轮，归因范围是实际窗口的分解。要判断哪个上游提交引入变化，需要同卡成对切换构建。[12 月 8 日六段链](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b6/docs/zh-cn/a6-calendar/README.md#6-六段链分解对比前版与-011)

| 依赖边空白，均值 µs | 12 月 7 日 | 12 月 8 日 | 12 月 11 日 | 11 日减 8 日 |
| ------------------- | ---------: | ---------: | ----------: | -----------: |
| t0→t1 | 0.951 | 0.916 | 1.117 | +0.201 |
| t1→t2 | 1.034 | 0.938 | 1.045 | +0.107 |
| t2→t3 | 0.465 | 0.428 | 0.447 | +0.019 |
| t3→t4 | 1.148 | 0.841 | 1.087 | +0.246 |
| t4→t5 | 0.448 | 0.423 | 0.386 | −0.037 |

依赖边空白从前段最晚业务返回到后段最早入核。t3→t4 和 t0→t1 合计增加 0.447 µs，约占净增量的 84%。逐边数值单独四舍五入，加总与总表有 0.001 µs 差。后继各成员延迟的分布和六个阶段的逐段时长见回执。[逐边明细](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

### 12 月 11 日同核交接分解

按同一 worker 的执行顺序分组，单位 µs。分项取均值，首行表示该核进入第一个任务之前的时间。

| 同一 worker | 样本 | 均值 / P50 / P95 | 前驱收尾 | 后继准备 | 等输入 |
| ----------- | ---: | ---------------: | -------: | -------: | -----: |
| 首行 → t0 | 540 | 0.766 / 0.702 / 1.059 | 0.000 | 0.766 | 0.000 |
| 首行 → t1 | 540 | 3.040 / 3.104 / 3.924 | 0.000 | 1.688 | 1.352 |
| t0 → t1 | 540 | 2.097 / 2.067 / 2.402 | 0.578 | 1.023 | 0.495 |
| t1 → t2 | 540 | 2.312 / 2.279 / 2.719 | 0.640 | 0.691 | 0.981 |
| t1 → t3 | 540 | 4.662 / 4.655 / 5.149 | 0.539 | 3.604 | 0.520 |
| t2 → t3 | 540 | 1.555 / 1.470 / 2.001 | 0.542 | 0.818 | 0.195 |
| t3 → t4 | 20 | 2.113 / 2.064 / 2.493 | 0.567 | 0.916 | 0.630 |
| t3 → t5 | 1060 | 2.790 / 2.846 / 3.333 | 0.524 | 0.709 | 1.556 |
| t4 → t5 | 20 | 1.921 / 1.844 / 2.218 | 0.549 | 0.774 | 0.597 |

主线 #3540 同核统计共 4340 个窗口，其中 3260 个有同核前驱。全体均值/P50/P95 为 2.496/2.346/4.733 µs，统计含首行准备。最宽的一组是同核 t1→t3，均值 4.662 µs，其中前驱收尾 0.539、后继准备 3.604、等输入 0.520 µs。t2 只在 AIV 上执行。同核 t1→t3 会跨过 t2 这段实际工作，这个窗口与跨任务依赖边空白是两个口径。最宽单样本在第 7 轮 worker 38，为 5.410 µs，其中 3.986 µs 发生在 row setup 到 dispatch 的记录边界之间。该边界可确定时间归属，内部函数耗时还需细打点。显示的 `direct_cnt_notify` 为通用计数等待标签，HSCB 路径由独立的组号、阈值和终点事件核验。[#3540 分项口径](https://github.com/hw-native-sys/simpler/pull/3540) · [九组同核统计](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md)

黄区用本地白名单补丁完成了十轮离线导出，并留存代表泳道 `swimlane-L2-run6.json` 和逐条明细 `l2-handoffs.json`。蓝区复现了导出失败并正式接入 `hscb_wait_satisfied`，在泳道上保留原始组号和阈值。使用已有 L2 可以重新导出。[正式导出修复](https://github.com/HaoZhang1024/simpler-a6/commit/bcbae1bf73b3eb3e5b39df33f0bf70dd2dce3e25)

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
