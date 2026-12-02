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

## HSCB：新版 GroupSync 的实测与日历接入边界

12 月 2 日的补充来自黄区未提交的 623 行探针记录摘要，测试按新版参考头复刻 GroupSync 协议。本仓尚无 HSCB 版六段链或 SWA 时延。先前的 CP1 资源窗映射和编译器原语证明了接口可用；本次四方向 1→1 通知和混合组屏障补上了设备行为证据。[指令级探针摘要](https://github.com/HaoZhang1024/simpler-a6/blob/8f20d26289d0298999ab4ac6513b7ee93a5de375/docs/zh-cn/a6-calendar/README.md#L7-L21) · [此前的资源映射与参考头](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#L64-L68)

| 验证点 | 已回填的结果 | 对日历的含义 |
| --- | --- | --- |
| 核型与到齐阈值 | C→C、V→V、C→V、V→C 的 1→1 均通过；54C、54V 分别通过；54C+54V 的同组屏障以 `expect=108` 通过 | 可以优先让 t3 的 108 个成员直接贡献，无需预先引入 C 核代报。但“混合屏障”和“108 个生产者继续执行、单个晚到后继放行”仍是两种场景 |
| 晚到等待者 | 同 launch 的 54 次 Record 已全部发出，再登记 `Wait(clearFlag=0)` 能通过；先 Record 再 `WaitClr(clearFlag=1)` 超时（507046）。先登记 `WaitClr`，再 Record 通过。摘要报告的 WaitClr 用法要求至少一次 Record 在登记之后发生 | 日历首版优先采用不清零的 Wait；接收核到达等待行时部分甚至全部生产者可能已经返回 |
| 通知组复用 | 同 launch 连续两轮通过。跨 launch/stream 的旧晚等试验使用 WaitClr | 跨 launch/stream 对 `clearFlag=0` 的行为仍未知。t3→t4 是一次运行内的依赖，先把每轮的组号/代际隔离或组状态复位做实。清本核回执槽与复位整组到达数分别验证 |

**地址与身份。** 成功探针按编译核型选邮箱基址，AIC 为 `0x21C000000`，AIV 为 `0x21C010000`。在各自基址上加 `get_only_coreid() × 0x20000` 得本核 wait 口，record 口再加 8 字节。C/V 判型使用 `__DAV_CUBE__` / `__DAV_VEC__`；`get_coreid()` 含 die 和槽位编码，按它的值与 64 比较会把收发角色分错。通知编号按参考头的 `groupID + 77824 + 160 × acsqId` 编码，参考头默认本核回执槽为 13。

**消息的实际走向。** 生产者在业务输出可见后向本核 record 口报到并继续，后继向本核 wait 口订阅同一 `notifyIdx` 和到齐数，硬件按编号汇合并给后继本核回执。四方向通过说明这条邮箱通知路径可跨 C/V；A5 式“写另一核 DATA_MAIN_BASE”是另一种访问，本次没有对应的对端 DMB 读回记录。

**版本差异。** 本机 CANN 9.3.0 提供 HSCB Store、Load、Sync、WaitSpr 等原语，未提供此次复刻的公共 `GroupSync<scb_id>`。所查 GitCode 9.3.0 的 `BlockSync::MakeBarrier` 使用另一套窗口（基址 `0x400000` / `0x410000`）和回执槽 0。早期记录有一次 54 Cube 成功，本次转述则记录旧窗口探针报 507015/507046。两份记录没有给出可配对的探针镜像和条件，原因尚未核清。本次日历接入以新版已测协议为依据；长期接入需锁定匹配的 SDK 公共接口或在本仓维护明确版本的适配。[GitCode 9.3.0 实现](https://gitcode.com/cann/asc-devkit/blob/09fae5b994c471bf492dd8a98314a4f3b6f8d33f/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L1051-L1139) · [早期记录](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md#跨核提醒与-hscb)

### t3→t4 的 B 组判定

1. Host 给本轮目标边绑定通知组和等待者；t3 的 54 个 C 和 54 个 V 各在原输出屏障后 Record 一次。t4 的 C 用 `Wait(clearFlag=0)` 等 108 次贡献，收到回执后沿原有 SSBUF 放行同组 V。[日历绑定](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [完成发布与输入等待](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h)
2. 一组集成对照中检查提前上报、最晚前驱的输出可见、连续回放及异常退出时的资源回收。黄区建议的“轮次边界显式 reset”是候选方案，多轮正确性仍需实测。仅在语义验证阶段用 CntNotify 对账；性能 B 组的目标边由 HSCB 自己放行，其他消费者或生命周期仍需的 CntNotify 计数按原用途保留。
3. 在同卡、同提交、同输入和同排表上核对 434 次执行及数值，比较交接和 AICore L0，再决定是否用于 SWA。当前 CntNotify 的单轮 t3→t4 为 1.984 µs；尚无配对 HSCB 样本。前份摘要转述的 CntNotify issue 0.616 / 0.133 µs 仍缺操作、并发度和计时终点，不能用作 HSCB 加速量。[交接与回填](README.md#最新回填区)
