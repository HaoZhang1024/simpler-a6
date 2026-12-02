# A6 日历调度 · 性能对比

12 月 2 日，A6 设备 0（Ascend960DT_966B7，54C+54V）在 `26cd74733` 上跑通 CntNotify 日历。六段 MIX 链的六路输出及 padding 全部通过，冻结 SWA 的 25 份参考每轮全部通过。两项用例已经有实卡基线。[黄区原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#批次与环境)

<a id="calendar-backends"></a>

## A5 日历及两种 A6 实现

三者均由 Host 预先为每个 worker 排表，AICore 执行自己的日历行，等前驱满足后调用业务 kernel。表中对比的是传递“前驱完成”这件事的实现。

| 位置 | A5 主线日历 | A6 原 GM 日历（`cadf847c3`） | 本仓 A6 CntNotify 基线 |
| --- | --- | --- | --- |
| 完成与等待 | 在 STARS CntNotify 的 ADD 别名 `SET + 0x08` 写 1；后继读 SET，检查本轮累计 DONE 阈值。异步 defer 另用 OR 标志 | DONE、fan-in 汇合和 range-tail 均放在 GM，每槽独占 64 字节对齐空间；前驱用 32 位 `atomicAdd(1)`，后继用 `ld_dev` 读，defer 标志用 CAS 更新 | CntNotify 申请成功后，前驱向 A6 的 `SET + 0x20` 写 1，后继读 SET 判定阈值。实卡已覆盖同步任务、MIX 和 `sync_start`；异步 defer 的 OR 路径另行验证 |
| 启停、核间提醒 | START/EXIT 有专用 CntNotify 槽；部分依赖用 AIV 写后继 DMB 提醒提前查 DONE | 启停代号在单独的 GM 字中，核用原子加零观察；退场经 IPC4 回执。关闭 A5 对端 DMB 提醒 | START/EXIT 也使用 CntNotify 生命周期槽，A6 退场经 IPC4。任务放行依据 DONE，对端 DMB 提醒关闭 |
| MIX 本地配合 | 1C2V，簇内 SSBUF 到齐与放行 | 1C1V，SSBUF 按 A6 布局，54 组 C/V | 1C1V，54 组 C/V；在主线 `host_build_graph` 日历内接入 |

A6 原 GM 分支已单独测到 CntNotify 的 INC 能加一；该分支的日历代码仍走 GM。我们在 `26cd74733` 上测到的 2 槽六段链、5 槽 SWA 才是本任务的硬件计数基线。移植源点为主线 `90e66a45e`。12 月 2 日核对到的最新主线 `18a7a06c6` 又合入了调用准备和 MIX 交接调整，仍保留 DONE 计数和可选 DMB 提醒。[A5 主线实现](https://github.com/hw-native-sys/simpler/blob/18a7a06c696cacb5835ec424b9c0855a54af12ce/src/a5/runtime/host_build_graph/README.md#soc-sram-capacity) · [A6 GM 分支说明](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/src/a5/runtime/percounter/README.md#notifications-on-a6) · [本仓绑定](../../../src/a5/runtime/host_build_graph/host/state.h) · [上游变动](https://github.com/hw-native-sys/simpler/pull/3393)

## 整图时延

| 设备 0，单位 µs | AICore L0 均值 | Device L0 均值 | Device − AICore | L2 首核至末核 |
| --- | ---: | ---: | ---: | ---: |
| 六段链 · 修复版 CntNotify | 25.4426 | 529.1911 | 503.7485 | 28.832（1 轮） |
| 六段链 · 旧 GM 快版 `2f3053ca0`，同卡已测 | 24.598 | 184.399 | 159.801 | 该批回填十轮 t3→t4，见下节 |
| SWA · 修复版 CntNotify | 255.1194 | 778.5914 | 523.4720 | 255.850（1 轮） |

CntNotify 的两项 L0 各预热 2 轮、正式测量 10 轮，L2 独立采 1 轮。六段链 AICore L0 中位数 25.162，范围 24.097–26.709；Device L0 中位数 546.6305，范围 454.782–596.921。六段链绑定 2 个槽，SWA 绑定 5 个槽。`Device − AICore` 表示同一批 L0 中设备窗口超过首核开始至末核返回窗口的时长。它不能直接分解为启动、退出或某种寄存器访问的代价。[计时边界代码](../../../src/common/platform/onboard/host/c_api_shared.cpp)

与旧 GM 快版相比，六段链 AICore L0 长 0.8446 µs（3.43%），Device L0 长 344.7921 µs，其中 343.9475 µs 落在 AICore 窗口之外。两次使用不同版本的 runtime 和运行入口；尚缺匹配版本和排表的 GM/CntNotify 对照。SWA 目前只有 CntNotify 这一列。历史动态 percounter 的冻结图与本批分块不同。

## 六段链的五处交接

每个数取“下一段最早业务核开始 − 上一段最晚业务核返回”。对照表里两行各是一轮 L2；正式轮的整图时延看上表的 L0。

| L2 单轮，µs | t0→t1 | t1→t2 | t2→t3 | t3→t4 | t4→t5 | 五处合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CntNotify，`yellow-layout54` | 3.824 | **7.824** | 1.440 | **1.984** | 1.401 | 16.473 |
| 历史 GM 普通读，较早归档的 run9 | 1.618 | 2.241 | 2.470 | 9.753 | 1.538 | 17.620 |

- **本轮 CntNotify 最长的是 t1→t2**，占五处间隔之和的 47.5%。t3→t4 从 54 个 MIX block 汇入 1 个 MIX block；108 次完成上报中，最末核返回到最末上报打点为 0.086 µs，上报到 t4 C 观察输入就绪为 1.260 µs，就绪到首核开始为 0.638 µs，合计 1.984 µs。观察窗口含后继何时检查计数。
- **同卡 GM 快版的 t3→t4 有明显波动**。本次回填复用的十轮依次为 2.724、9.962、2.774、2.005、2.964、2.874、1.629、2.619、4.242、1.802 µs；中位数 2.749 µs。CntNotify 单轮的 1.984 µs 落在该分布范围内，用两张代表图相减不能得到稳定收益。[历史 run9 泳道](https://github.com/HaoZhang1024/simpler-a6/blob/52dad1f2ae2a8d1947af2e063ebd4f415139acd0/tests/support/a6_calendar/gm/run9-worker-view.json)
- **SWA** 每轮 645 次成员执行。L2 中末任务 t34 的首核开始于 217.109 µs、末核结束于 255.850 µs，跨度 38.741 µs。这是该任务所有成员的墙钟跨度；回填未提供同版本 SWA 的 GM 基线或零间隔模型，现阶段还算不出 SWA 的调度占比。

### 历史测量口径

较早的 GM 实验将后继轮询从原子加零改为普通设备读；前驱均向 GM 原子加一。原回填每级预热 1 轮、正式 10 轮。原子加零 / 普通读的 AICore L0 为 366.129 / 26.044 µs、Device L0 为 486.618 / 187.595 µs；AICore L2 为 372.006 / 29.383 µs、Device L2 为 604.538 / 245.809 µs。12 月 1 日同卡再跑普通读得到上表的 24.598 / 184.399 µs。A6 独立 CntNotify 测试另已验证 96 核和 108 核累加终值；新日历单核诊断两轮均从 SET 读回 0、1、2。[首批 GM 和 INC 回填](https://github.com/HaoZhang1024/simpler-a6/blob/835645b2a35b3e51417aa74f7f931a9d1cdf060c/docs/zh-cn/a6-calendar/README.md#批次与环境)

<a id="hscb-evidence"></a>

## HSCB 新发现能说明什么

**GitCode 9.3.0 能直接定位的入口是 `AscendC::BlockSync::MakeBarrier(groupID, arriveNum)`。** 对 `__NPU_ARCH__ == 9201`，实现先清本核回执寄存器、做流水屏障，再依次执行 `SendWait`、`Record`、`WaitSPR`。前两步通过 `Hscb::Store<uint64_t, true>` 发送等待订阅与到达命令；最后一步用 `__wait_ast_scb` 等本核回执。完整入口让每个参与核都登记等待、上报并等待。公开文档里另一个以 GM workspace 构建的 `GroupBarrier<MTE3_MODE>` 用于 AIV 组同步，不能用那个同名接口论证这里的 HSCB 路径。[公开声明](https://gitcode.com/cann/asc-devkit/blob/09fae5b994c471bf492dd8a98314a4f3b6f8d33f/include/basic_api/kernel_operator_block_sync_intf.h#L103-L110) · [9201 实现](https://gitcode.com/cann/asc-devkit/blob/09fae5b994c471bf492dd8a98314a4f3b6f8d33f/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L1090-L1139) · [HSCB 原语](https://gitcode.com/cann/asc-devkit/blob/09fae5b994c471bf492dd8a98314a4f3b6f8d33f/impl/basic_api/dav_9201/kernel_operator_hscb_impl.h#L29-L76) · [GM GroupBarrier 文档](https://asc.gitcode.com/api/SIMD-API/basic_api/sync_control/inter_core_sync/GroupBarrier.html)

**用于日历的接法**是按前驱和后继分工：Host 为选定依赖绑定通知编号、接收者和阈值；生产者在原完成发布点保证业务输出可见后只上报一次并继续；消费者在原输入等待点订阅/等待同一编号，硬件计满后通过本核回执放行。所选依赖的就绪条件由 HSCB 承担，后继无需反复读 CntNotify SET。预订阅还是允许“先报到、后订阅”，取决于该接口能否保留早到事件；还要明确通知编号与本核回执槽的占用、清零、跨轮复用和取消退场。实现可从[Host 日历绑定](../../../src/a5/runtime/host_build_graph/host/calendar_image.h)与[核侧完成/等待](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h)切入。

| 证据 | 黄区回填的内容 | 能支持的结论 |
| --- | --- | --- |
| 资源映射实测 | 设备 0 上 CP1 可映射 HSCB_AICORE；RES_AICORE 每个资源窗 2 MiB，分别覆盖一个 AIC 和一个 AIV，70 个物理资源槽；CP2 映射返回 65534 | 确认对应进程看到的窗口及权限。CP1 是 AICPU 一侧，发送 AICore 的对端写权限还需单独证据 |
| GroupSync 参考实现 | 每核 wait 邮箱的参考基址为 AIC `0x21C000000`、AIV `0x21C010000`，核间步长 `0x20000`，record 口相对 wait 口加 8。生产者向本核 record 上报，等待者向本核 wait 订阅同一 `notifyIdx`（参考编码 `groupID + 77824 + 160 × acsqId`）及 `EXPECT_NUM`。到齐时置本核 short register，默认槽 13，读后清零复用 | 参考协议给出了硬件按编号和阈值汇合的路径，能据此设计 C/V 通知实验。数据流是双方各写本地邮箱、硬件路由；能否向另一物理核的 DMB 直接写序号是另一项能力 |
| 工具链接口 | 本机 CANN 9.3.0（1022）有 HSCB Store、Load、Sync、WaitSpr、Atomic 和 RedAtomic 原语；回填称该版未提供所引的 GroupSync 封装 | 有实现上述协议的候选原语。本批未回传一次 AIC→AIV 或 AIV→AIC 的指令级收发、跨轮阈值正确性或配对时延，HSCB 性能收益待实测 |

上表的逐核邮箱、`notifyIdx` 编码和槽 13 来自黄区的 GroupSync 参考头。已查 GitCode `cann/asc-devkit` 的 `9.3.0@09fae5b99` 与 `master@8e5b0312e` 文件树，均未找到同名的 `kernel_operator_group_sync_impl_arch_9201.h`。公开 9.3.0 的 MakeBarrier 使用另一套命令窗口和回执槽 0；实施时按一个版本完整采用，避免拼接两套地址或编码。历史板测中 54 个 Cube 跑过同轮 MakeBarrier，直接 Store/Load 传业务序号没有得到预期值；这两项观测与跨阶段 C/V 定向放行分别看。[A6 既有观察](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md#跨核提醒与-hscb)

以 t3→t4 为例，本仓 CntNotify 的这一轮有 108 次完成上报。若改由 54 个 C 代表各自的 C/V 对上报，必须先证明对应 V 已完成且结果可见。HSCB 可能省下等待核的 SRAM 轮询、复查间隔和多核争用；每个必要前驱仍要上报，后继也有订阅、唤醒、核内起跑等开销。是否缩短交接由同一 A6 日历的成对实测判定；公开接口描述不能证明芯片内部物理上绕开所有 STARS 组件。

阶段报告摘录还列出 A6 / A5 CntNotify issue 0.616 / 0.133 µs，未附这一对数的操作、并发度、名次和计时终点；先保留为待核的报告读数。下一次归因优先使用同卡、同实现、同排表的关键边和整图数据。黄区无需为整理本次结果重跑。[HSCB 摘录原文](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#L64-L68) · [交接与页首回填区](README.md#最新回填区)
