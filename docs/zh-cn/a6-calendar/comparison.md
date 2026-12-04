# A6 日历调度 · 性能对比

12 月 2 日，A6 设备 0（Ascend960DT_966B7，54C+54V）在 `26cd74733` 上跑通 CntNotify 日历。六段 MIX 链的六路输出及 padding 全部通过，冻结 SWA 的 25 份参考每轮全部通过。这是只启用 SRAM DONE 的 A0 对照。正式 A 组还要在同一张 A6 上启用 A5 式的对端 DMB 提醒，再与 HSCB 比较。[黄区原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#批次与环境)

<a id="own-hscb"></a>

## 本仓 A6 HSCB 日历

12 月 4 日，本仓 `114bb0942` 在 Ascend960DT_966B7 设备 0 上完成六段 MIX 链。同进程连续两轮，新进程再跑一轮，三轮均通过。现场使用 Linux x86_64 宿主、CANN 9.3.0（1022）、PTO-ISA `d5008d76`，每轮启用 54 AIC + 54 AIV。[本方实卡原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/ea73b5e22fb45abb15095e2edc3c757606d04d73/docs/zh-cn/a6-calendar/README.md#黄区本轮执行)

| L2，单位 µs | t0→t1 | t1→t2 | t2→t3 | t3→t4 | t4→t5 | 五处合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 本仓 HSCB，同进程首轮 | 3.490 | 3.175 | 1.227 | 1.827 | 1.275 | 10.994 |
| 本仓 HSCB，同进程第二轮 | 1.299 | 2.018 | 1.448 | 1.485 | 0.696 | 6.946 |
| 本仓 HSCB，新进程首轮 | 4.076 | 3.074 | 1.206 | 1.960 | 0.853 | 11.169 |
| 历史 A0，`26cd74733`，预热后 1 轮 | 3.824 | 7.824 | 1.440 | 1.984 | 1.401 | 16.473 |

间隔从前段最后一个成员返回算到后段第一个成员入核。t1→t2 是 54 个 MIX block（108 个成员）交给 54 个 AIV，较历史 A0 单轮短 4.649–5.806 µs。t3→t4 是 54 个 MIX block 交给 1 个 MIX block，较历史值短 0.024–0.499 µs。三轮 B 的排表签名相同，同进程第二轮五处合计仍比两个首轮分别短 4.048 和 4.223 µs。版本、运行入口和预热条件均会影响跨批次比较，本批只有 L2。整链收益看下一批同源码、同卡 A0/B 的 AICore L0，Device L0 和五个 L2 间隔单列。[历史 A0](#六段链的五处交接) · [下一批执行与回填](README.md#yellow-next)

三轮均校验六份输出的全部字节及 padding，t0–t5 的执行成员数为 54、108、54、108、2、108。L2 在 group 0 观测到的五个等待阈值为 54、162、216、324、326，t5 终点三次均为 `target=434, observed=434`，AICPU 三次均观察到该终点。B 使用本核 SCB0 软件轮询。正式 A 的对端 DMB 提醒是另一项待验证的硬件能力。[三轮回执](https://github.com/HaoZhang1024/simpler-a6/blob/ea73b5e22fb45abb15095e2edc3c757606d04d73/docs/zh-cn/a6-calendar/README.md)

| 从前驱到退场 | 本版做法 | 可核对的证据 |
| --- | --- | --- |
| 业务 kernel 返回 | AIC、AIV 各有一个成员 kernel，每个成员写一条独占 cache line 的首个字并执行 `dsb(DSB_DDR)`。打包时分别声明 `on_return`，标记绑定到 kernel 的实际指令。Host 从当前 callable 取声明 | 自检比对注册 ID、指令字节、签名和两份声明。旧数字清单及带延迟完成的任务仍有 GM 路径。[成员 kernel](../../../tests/support/a6_calendar/full_wave_mix_member.cpp) · [实际注册入口](../../../src/common/platform/onboard/host/device_runner_base.cpp) |
| Host 为每个核排表 | 六段共用 group 0。只要某个累计槽包含未声明同步完成的任务，或供分布式 fan-in 逐项查询，就给整槽分配 GM。HSCB 行清除会选到 GM 轮询的 `PACED_WAIT` | 两种后端分别编译 Host 测试。54 组 1C1V 的 HSCB 表里，434 个成员的执行位置与阈值一致、硬件等待行上的 paced 标志为零，worker 0 独占最终等待。[绑定代码](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [六段排表测试](../../../tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar_handoff.cpp) |
| AICore 之间传递完成 | 每次 launch 由 worker 0 在本次队列初始化组。前驱通过自己核的 HSCB 端口发 Record，后继向本组登记普通 Wait，并轮询**本核** SCB0 回执。等待中检查 EXIT、错误和超时 | 蓝区用 CANN 9.3.0 编译的 AICore ELF 含 `ST_HSCB.no_comp.b64` 和 `MOV Xn, IPC_SCB_0`。黄区每轮 L2 应出现五个 `hscb_wait_satisfied` 阈值。当前使用可超时的轮询，后续可单独测 WaitSpr。[核侧收发](../../../src/a5/runtime/host_build_graph/aicore/calendar_hscb.h) |
| 最后一段通知 AICPU | worker 0 收到阈值 434 的硬件回执，再把 434 发布到本次运行分配的 GM 水位。AICPU 看见终点后进入原有发 EXIT、收 ACK 流程。每次启动重新清组和水位 | L2 写出 `hscb_terminal` 的实读值和 AICPU 的 `sinks_observed_cycles`。通过条件还包括 native-runner 正常返回与六份完整输出相符。[AICPU 监督](../../../src/a5/runtime/host_build_graph/aicpu/supervisor.h) · [L2 导出](../../../src/a5/runtime/host_build_graph/host/profiling.cpp) |

此前 barm 的旧 B 止于 107/108 个退场确认。离线排表显示 t2 的 54 个 AIV 等累计值 162 时可能走到 GM 轮询，旧批次停住的指令仍未知。本次三轮记录补齐了当前版本的核间等待、终点实读及正常返回证据。[旧轮次分析](#own-wait-route)

<a id="calendar-backends"></a>

## A5 日历及两种 A6 实现

三者均由 Host 预先为每个 worker 排表，AICore 执行自己的日历行，等前驱满足后调用业务 kernel。表中对比的是传递“前驱完成”这件事的实现。

| 位置 | A5 主线日历 | A6 原 GM 日历（`cadf847c3`） | 本仓已测 A6 CntNotify（A0） |
| --- | --- | --- | --- |
| 完成与等待 | 在 STARS CntNotify 的 ADD 别名 `SET + 0x08` 写 1；后继读 SET，检查本轮累计 DONE 阈值。异步 defer 另用 OR 标志 | DONE、fan-in 汇合和 range-tail 均放在 GM，每槽独占 64 字节对齐空间；前驱用 32 位 `atomicAdd(1)`，后继用 `ld_dev` 读，defer 标志用 CAS 更新 | CntNotify 申请成功后，前驱向 A6 的 `SET + 0x20` 写 1，后继读 SET 判定阈值。实卡已覆盖同步任务、MIX 和 `sync_start`；异步 defer 的 OR 路径另行验证 |
| 启停、核间提醒 | START/EXIT 有专用 CntNotify 槽；部分依赖用 AIV 写后继 DMB 提醒提前查 DONE | 启停代号在单独的 GM 字中，核用原子加零观察；退场经 IPC4 回执。关闭 A5 对端 DMB 提醒 | START/EXIT 也使用 CntNotify 生命周期槽，A6 退场经 IPC4。任务放行依据 DONE，对端 DMB 提醒关闭 |
| MIX 本地配合 | 1C2V，簇内 SSBUF 到齐与放行 | 1C1V，SSBUF 按 A6 布局，54 组 C/V | 1C1V，54 组 C/V；在主线 `host_build_graph` 日历内接入 |

A6 原 GM 分支已单独测到 CntNotify 的 INC 能加一；该分支的日历代码仍走 GM。我们在 `26cd74733` 上测到的 2 槽六段链、5 槽 SWA 验证了 A6 日历的硬件计数路径。移植源点为主线 `90e66a45e`。12 月 2 日核对到的最新主线 `18a7a06c6` 又合入了调用准备和 MIX 交接调整，仍保留 DONE 计数和可选 DMB 提醒。[A5 主线实现](https://github.com/hw-native-sys/simpler/blob/18a7a06c696cacb5835ec424b9c0855a54af12ce/src/a5/runtime/host_build_graph/README.md#soc-sram-capacity) · [A6 GM 分支说明](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/src/a5/runtime/percounter/README.md#notifications-on-a6) · [本仓绑定](../../../src/a5/runtime/host_build_graph/host/state.h) · [上游变动](https://github.com/hw-native-sys/simpler/pull/3393)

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

12 月 2 日的补充来自黄区未提交的 623 行探针记录摘要，测试按新版参考头复刻 GroupSync 协议。六段链的 12 月 3 日结果见[009 实测](#field-009)；SWA 的 HSCB 对照仍待采。先前的 CP1 资源窗映射和编译器原语证明了接口可用；本次四方向 1→1 通知和混合组屏障补上了设备行为证据。[指令级探针摘要](https://github.com/HaoZhang1024/simpler-a6/blob/8f20d26289d0298999ab4ac6513b7ee93a5de375/docs/zh-cn/a6-calendar/README.md#L7-L21) · [此前的资源映射与参考头](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#L64-L68)

| 验证点 | 已回填的结果 | 对日历的含义 |
| --- | --- | --- |
| 核型与到齐阈值 | C→C、V→V、C→V、V→C 的 1→1 均通过；54C、54V 分别通过；54C+54V 的同组屏障以 `expect=108` 通过 | 可以优先让 t3 的 108 个成员直接贡献，无需预先引入 C 核代报。但“混合屏障”和“108 个生产者继续执行、单个晚到后继放行”仍是两种场景 |
| 晚到等待者 | 同 launch 的 54 次 Record 已全部发出，再登记 `Wait(clearFlag=0)` 能通过；先 Record 再 `WaitClr(clearFlag=1)` 超时（507046）。先登记 `WaitClr`，再 Record 通过。摘要报告的 WaitClr 用法要求至少一次 Record 在登记之后发生 | 日历首版优先采用不清零的 Wait；接收核到达等待行时部分甚至全部生产者可能已经返回 |
| 通知组复用 | group 0：同 launch 的两轮 `WaitClr`（阈值 1、2）通过；同 stream 的两次 launch 各用 `WaitClr` 等 108，也均通过。每轮清本核回执槽 | 跨 launch/stream 对 `clearFlag=0` 的行为仍未知。t3→t4 是一次运行内的依赖，先把每轮的组号/代际隔离或组状态复位做实。清本核回执槽与复位整组到达数分别验证 |

**地址与身份。** 成功探针按编译核型选邮箱基址，AIC 为 `0x21C000000`，AIV 为 `0x21C010000`。在各自基址上加 `get_only_coreid() × 0x20000` 得本核 wait 口，record 口再加 8 字节。C/V 判型使用 `__DAV_CUBE__` / `__DAV_VEC__`；`get_coreid()` 含 die 和槽位编码，按它的值与 64 比较会把收发角色分错。通知编号按参考头的 `groupID + 77824 + 160 × acsqId` 编码，参考头默认本核回执槽为 13。

**消息的实际走向。** 生产者在业务输出可见后向本核 record 口报到并继续，后继向本核 wait 口订阅同一 `notifyIdx` 和到齐数，硬件按编号汇合并给后继本核回执。四方向通过说明这条邮箱通知路径可跨 C/V；A5 式“写另一核 DATA_MAIN_BASE”是另一种访问，本次没有对应的对端 DMB 读回记录。

**版本差异。** 本机 CANN 9.3.0 提供 HSCB Store、Load、Sync、WaitSpr 等原语，未提供此次复刻的公共 `GroupSync<scb_id>`。所查 GitCode 9.3.0 的 `BlockSync::MakeBarrier` 使用另一套窗口（基址 `0x400000` / `0x410000`）和回执槽 0。早期记录有一次 54 Cube 成功，本次转述则记录旧窗口探针报 507015/507046。两份记录没有给出可配对的探针镜像和条件，原因尚未核清。本次日历接入以新版已测协议为依据；长期接入需锁定匹配的 SDK 公共接口或在本仓维护明确版本的适配。[GitCode 9.3.0 实现](https://gitcode.com/cann/asc-devkit/blob/09fae5b994c471bf492dd8a98314a4f3b6f8d33f/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L1051-L1139) · [早期记录](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md#跨核提醒与-hscb)

### 12 月 2 日回填 · diamond 与六段链

黄区报告已有日历原型用 `hscb_sync.h` 将日历计数槽映射为 HSCB 通知组。54c balanced 的 `mpmd_diamond` 同卡 L0 各 10 个样本，单位 µs。分支收到的是均值和实现摘要，未收到原型源码、逐轮分布或这三套产物启用 peer-DMB 的证据。[12 月 2 日原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/9840992b2cda4c0645a33f27c6f25781a417b4a5/docs/zh-cn/a6-calendar/README.md#最新回填区)

| 黄区产物 | AICore | Device | runner_observe | API |
| --- | ---: | ---: | ---: | ---: |
| base | 31.53 | 97.20 | 172.7 | 629.2 |
| sramr | 31.48 | 97.04 | 172.9 | 631.6 |
| hscb | 31.98 | 97.36 | 167.5 | 643.1 |

HSCB 相对 sramr 的 AICore 多 0.50 µs（1.59%），Device 多 0.32 µs。runner_observe 少 5.4 µs；这个指标和核上交接的计时边界不同。现有均值没有显示设备侧提速。这批早期六段链记录只有三条运行摘要；12 月 3 日的完整验证和时延见下表。

12 月 2 日的 diamond 原型摘要使用按轮累计的阈值。12 月 3 日复核的 009 六段链采用另一套做法：每次启动由一个核清理通知组并发布初始化状态；同一次运行内，同组前驱贡献单调累加，后继按排表中的累计阈值等待。两套实现按各自的版本和用例记录。[009 组初始化与等待](https://github.com/mihudaner/simpler-a6/blob/df670bf05f3d4833e839f187d72a3a901c3fe6ea/src/a5/runtime/percounter/aicore/calendar_hscb.h)

<a id="field-009"></a>

### 12 月 3 日 · A6 六段链实卡结果

同样的业务 callable、54C+54V 计划和输入。以下为黄区已发布数据，008 与 009 分时段采集；每个级别各预热 1 轮、正式 10 轮。L0 取均值，t3→t4 的 L2 间隔取中位数。009 每轮 434 次成员执行，数值与 padding 校验通过。[009 板测与十轮间隔](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/tests/fdwic/a6_dsv41_scheduler/results/009-calendar-hscb-waitspr/readme.md)

| A6 实现 | AICore L0（µs） | Device L0（µs） | t3→t4 L2（µs） |
| --- | ---: | ---: | ---: |
| 008 HSCB · GM 镜像写、软件轮询 SCB0 | 23.605 | 188.250 | 2.244 |
| 009 HSCB · 直接 Record、WaitSpr 硬件等待 | 14.375 | 170.596 | 1.502 |
| 009 减 008 | −9.230 | −17.654 | −0.742 |

009 减少了前驱的 GM 镜像写及后继的软件轮询/GM 复核。相对 008，整链核窗口均值缩短 39.10%，这组数据给出两项改动的合计差异。组 0 的五个后继阈值依次为 54、162、216、324、326；t3 贡献 108 次，t4 实际等累计 324。末段到 434 后由收尾核把完成水位发布到 GM 供 AICPU 观察。原记录另列一次共享设备上的失败；14.375 µs 取自通过校验的独立复测。与 A6 SRAM+DMB 的同卡收益仍待直接测量。[009 核侧代码](https://github.com/mihudaner/simpler-a6/blob/df670bf05f3d4833e839f187d72a3a901c3fe6ea/src/a5/runtime/percounter/aicore/calendar_hscb.h)

<a id="field-barm"></a>

### 12 月 3 日 · barm 读写对照

现场 `7606d6b1d` 保留 IPC0 读和已验证的 1C1V 排表，关闭 AIV 对端写。对照使用 A6 六段链，L0 各 1 轮预热、1 轮正式。回填给出功能结果与错误签名。[原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/5323c6281ba0d99bb405bfc20fcfade4769e7018/docs/zh-cn/a6-calendar/README.md#最新回填区)

| 记录 | 后继核读 IPC0 | AIV 对端标量写 | 结果 |
| --- | --- | --- | --- |
| diag1、diag7 | 开 | 开 | 两次均出现 AICore `EZ9999`，约 21 s 后看门狗超时，现场复位 |
| diag5 | 关 | 关 | 六路及 padding 通过 |
| diag6 | 开 | 关 | 六路及 padding 通过，作为 barm 的 A0 功能结果 |

现场确认 AICPU 成功绑定端点，后继核能执行本核 IPC0 读取。对照差异定位到这套 AIV 标量写路径。正式 A（SRAM 加对端提醒）仍无实测时延；本轮未提供可计算的 L0 均值。排表修复后 `peer_spmd_edges` 为 3（原 4），`peer_spmd_wait_rows` 为 109（原 163），2 个绑定槽的链阈值与 009 一致。后续依据 A6 明确的核侧写接口再评估 A 组；现有 009 数据继续作为 B 的独立基准。

<a id="barm-hbg-evening"></a>

### 12 月 3 日晚 · barm HBG-HSCB 的两次冒烟

| 现场批次 | 实际观察 | 结论 |
| --- | --- | --- |
| 19:19，HSCB 仍允许 peer 行 | `lane reported error 6`，0/1 sinks。现场在 Host 的 `enable_peer_hints` 增加计数器模式门控 | 19:40 的运行已越过该错误。此前掩码修复改变了满波选边，4 条 → 3 条是现场 SRAM 配置的统计；两个 HSCB 镜像的具体排表须各自核对 |
| 19:40，HSCB 关闭 peer 行 | 54 组 1C1V 拓扑握手完成，退场时 107 个 worker 已释放，日志报告 `core 0 not released` | 本轮 B 失败，性能留空。该消息标识未通过退场确认的 worker 槽位；具体等待指令、轮次和阈值尚未定位 |

Host 侧的独立 CPU 检查使用本仓六段链形状生成 108 个 worker 的日历，关闭 peer 提醒。worker 0 的 t0 没有行依赖或 range 入口依赖；t3、t4、t5 行仍带 `PACED_WAIT`，其末尾另有全图唯一的 range 出口等待，目标是 t5 的累计 434。010 在绑定 HSCB 依赖时显式清掉这些行的 `PACED_WAIT`，由硬件等待路径处理。对 barm 最有区分度的两处是这些行在最终镜像中的实际模式，以及是否已经经过末端等待并发布完成水位。CPU 检查覆盖本仓 Host 排表；barm 的最终镜像与核上执行位置仍需独立证据。[本仓排表](../../../src/a5/runtime/host_build_graph/host/calendar_image.h) · [010 的等待行绑定](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/src/a5/runtime/host_build_graph/host/calendar_image.h#L1081-L1098)

AICPU 在正常完成或上游失败后都会发起退出，再逐 worker 收 ACK。因此要先看本次 supervisor 的首次结果及 sink 水位，再解释后面的退出错误；单凭 107 个释放记录无法判定哪些业务行已完成。现有比较材料各有明确范围：009 的 `percounter_hscb` 已过板；010 的 `host_build_graph_hscb` 的后续实卡归档见[最新核对](#barm-run2)；上午 HBG 旧镜像的六轮通过来自另一构建；barm 晚间第二轮仍未正常退场。[退出处理](../../../src/a5/runtime/host_build_graph/aicpu/aicpu_executor.cpp) · [退场报错产生处](../../../src/a5/runtime/host_build_graph/aicpu/aicore_lifecycle.cpp) · [010 板测归档](https://github.com/mihudaner/simpler-a6/blob/2dd829d93b896003011b73c2ceadc6a45063617a/tests/fdwic/a6_dsv41_scheduler/results/010-calendar-main-merge/README.zh-CN.md) · [晚间回执](https://github.com/HaoZhang1024/simpler-a6/blob/9f7c2dd3e5dd7974dddd332e209dbdee36619216/docs/zh-cn/a6-calendar/README.md#最新回填区)

<a id="own-wait-route"></a>

### 本方 run2 · 完成计数写到了哪里，下一行去哪里等

我们自己的结果是：此前 percounter 可以工作，六段链在 barm 的 **HBG 日历 A0** 下也已通过六路校验；当前失败的是 **HBG 日历 B**。同一份回执表明，B 的 `percounter_calendar_add()` 只给 HSCB 上报，`percounter_calendar_wait_list()` 的 DEFER 分支已接 HSCB。Host 关闭 peer 提醒时，`plan_spmd_notifications()` 仍给部分行设置 `PACED_WAIT`。核侧优先把这些行分派给 `percounter_wait_paced_inputs()`，随后调用 `percounter_calendar_poll_completion()`。本分支该函数的 DEFER 分支读普通计数字。现场摘录没有给出该分支是否另有 HSCB 处理，也没有最终行 flags。[Host 选路](../../../src/a5/runtime/host_build_graph/host/calendar_image.h#L413-L428) · [核侧分派](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L645-L657) · [轮询读数](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L295-L315)

在本机用真实 Host 排表与绑定代码生成 54 组 1C1V 六段链。关闭 peer 提醒后，软件轮询行的分布如下。所有这些行绑定的等待类型都是 DEFER。

| 等待行 | 检查哪段完成 | 等待的累计计数 | 软件轮询行数 |
| --- | --- | ---: | ---: |
| t2 | t1 | 162 | 54 |
| t3 | t2 | 216 | 54 |
| t4 | t3 | 324 | 1 |
| t5 | t4 | 326 | 54 |

按回执中的“前驱只发 HSCB Record”做离线可见性计算：若 paced-DEFER 仍读原计数，t0 和 t1 可产生 162 次贡献，最早缺数的是 t2 的 54 个 AIV。这说明仅修 peer 门控还可能漏掉一条软件等待路径。**t2 是该条件下的首个断点，现场没有 t2 停机 PC 或逐行执行记录。**

候选在 barm 的 HSCB Host 模式跳过会生成 peer/paced 标志的选边步骤，保留原始依赖列表。用本仓 Host 源码以及回执给出的模式常量分别编译软件模式与硬件模式后，硬件模式 163 个软件轮询标志降为 0，软件模式逐行与原计划一致。434 个成员的放置、依赖描述符、DONE 命令、worker 0 唯一的终点等待和阈值 434 均一致。离线可见性模型推进到 434；这个检查未执行 HSCB 指令。[候选补丁](https://github.com/HaoZhang1024/simpler-a6/blob/798594d69cf50d7a0243a332dcaf77e637018197/tests/support/a6_calendar/barm-hscb-wait-list.patch)

**退场是另一条因果链。** 本仓由线程 0 做握手后初始化，运行时最后一个 AICPU 线程执行 `supervise()` 并发布 `shutdown_ready_`；其他线程看到它才发 EXIT 和回收 ACK。若现场沿用这段流程，且四条成功日志均属于该次执行，监督函数已经返回；只凭打印拓扑的线程号推断它还在监督循环里，与这段控制流不符。要区分提前发 EXIT 与 worker 0 自己卡住，最直接的代码证据是：barm 的 `percounter_task_published()` 具体凭什么判定 sink 完成、唯一的 range owner 何时发布它所读的值、`finish_shutdown_partition()` 在何处拿不到 ACK。若终点已被正确发布并观察到，单靠 t2 的等待选路无法解释最后的退场失败。[监督与退出顺序](../../../src/a5/runtime/host_build_graph/aicpu/aicpu_executor.cpp#L359-L396) · [辅助线程等待](../../../src/a5/runtime/host_build_graph/aicpu/steps.cpp#L64-L80)

<a id="barm-run2"></a>

### run2 的绑定、等待与终点交接

run2 使用现场 barm 镜像，首次预热就失败。Host 显示 434 行、108 ranges、一个完成计数链，`peer_spmd_edges=0`、`peer_spmd_wait_rows=0`，前一轮的 error 6 已消失。把 dump 中六个 target 各取低 24 位，得到 54、162、216、324、326、434；wait 命令携带同一个 slot 7200。dump 记录的是绑定顺序：终点表项先打印，最终排表把它挂在 worker 0 的 range 出口。t0 的行依赖为空，仍有 `sync_start` 会合；实际 Record 的槽和核上到达数仍缺证据。[现场回执](https://github.com/HaoZhang1024/simpler-a6/blob/b658004acd9717c55cbc045cde3f997072e9078e/docs/zh-cn/a6-calendar/README.md#最新回填区) · [出口等待的生成](../../../src/a5/runtime/host_build_graph/host/calendar_image.h#L634-L645)

| 优先级 | 核对结果 |
| --- | --- |
| 1 · 实际队列、通知组与初始化 | 过板 010 从本核 `get_acsqid()` 取队列身份，worker 0 初始化组后放行其他 worker。barm 摘录把 Host 选的 segment 同时用于队列字段和通知编号；本轮 segment 为 45，日志没有给出实际 ACSQ。Record 与 Wait 的软件编码彼此一致，仍需确认与运行队列及实际 add 命令一致。[010 命令](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/src/a5/runtime/host_build_graph/aicore/calendar_hscb_command.h#L17-L33) · [010 初始化](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/src/a5/runtime/host_build_graph/aicore/calendar_hscb.h#L16-L46) |
| 2 · 终点及监督 | 010 的 range owner 等到 434 后发布 AICPU 可读的 GM 完成水位。barm 的成员 add 走 HSCB，回执没有给出末端发布与 supervisor 读取同一位置的代码或读数。worker 0 还承担本仓 Host 排表的唯一出口等待，应优先核对这对生产者和消费者。10.4 s 后的 507018 和缺一份退出确认均未定位具体 PC。[010 终点发布](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L303-L312) |
| 已降低优先级 | 与已通过的编码对照，`8 << 17` 置 bit 20，清组由 bit 22 单独控制；普通等待也是 `WaitSpr`。本次首轮 round 按回执为 1，乘法不会放大阈值。另有独立的跨轮算术问题：若槽从零开始、每轮累积 434 且跨轮保留，则第二轮 t1 的正确阈值为 434 + 54 = 488，简单乘二只得到 108，会提前满足。该例解释跨轮风险，首轮失败仍按前两项定位。 |

**010 已有 HBG 实卡参照。** A6 device 0、54C+54V，L0/L2 各 1 轮预热、10 轮正式，六路及 padding 全通过，每轮 434 个成员。核窗口 L0 均值 **12.875 µs**，Device L0 均值 **174.483 µs**，t3→t4 L2 中位数 **1.053 µs**。实测源为 `0dc76cbb6` 加 54 簇容量修正；后来单独收录该修正的 `8077bc3a` 已位于下一次主线合并之后。010 是可复用的 B 组实现与实测样本，barm 的随机段协议和镜像身份另行记录。011 的 A6 数据栏仍待测。[010 板测原表](https://github.com/mihudaner/simpler-a6/blob/a727c8ed5ce7940d0a80c580a3c45f9379724051/tests/fdwic/a6_dsv41_scheduler/results/010-calendar-main-merge/README.zh-CN.md#L169-L189) · [容量修正](https://github.com/mihudaner/simpler-a6/commit/8077bc3a18655150f5146354a4f0576320a349ca) · [011 状态](https://github.com/mihudaner/simpler-a6/blob/a727c8ed5ce7940d0a80c580a3c45f9379724051/tests/fdwic/a6_dsv41_scheduler/results/011-calendar-main-merge-hscb/README.zh-CN.md)

<a id="hscb-ab"></a>

### 同卡 A/B 怎样替换 SRAM 与 DMB

| A6 组别 | 前驱返回后 | 后继何时放行 | 目前证据 |
| --- | --- | --- | --- |
| A0 · CntNotify 对照 | 在输出屏障后对 CntNotify SRAM 发布 DONE，对端提醒关闭 | 后继查 SRAM，达到本轮阈值即放行 | 较早版本六段链 AICore L0 为 25.4426 µs。当前同版本 A0/B 命令已交付，结果填在[黄区交接](README.md#最新回填区) |
| A · A5 式 CntNotify + DMB | 前驱发布 DONE，排表选中的 AIV 给指定后继发提醒 | 后继收到本轮提醒就复查 DONE，达到阈值才放行 | A6 已验证 CntNotify 和本核读 IPC0。现有 AIV 对端标量写两次均报 `EZ9999`，正式 A 缺经平台确认的发送接口和成功收发记录。[读写对照](#field-barm) |
| B · HSCB | 前驱在输出屏障后发 Record，硬件累计本组贡献 | 后继登记 Wait，从本核 SCB0 收到回执后放行 | 本仓 `114bb0942` 六段链在 A6 上通过三轮，均完成 434 个成员，终点实读 434，AICPU 观察到完成。已有五处 L2 间隔，正式 A/B 的同卡 L0 待测。[本方结果](#own-hscb) |

**A5 具体怎么发。** AICPU 在 START 前绑定接收端地址和本轮序号。对本次比较的直接完成任务，前驱先记 CntNotify DONE，发送 AIV 再通过 MTE3（数据搬运流水）写指定后继的 `DATA_MAIN_BASE`。后继读本核寄存器，遇到序号变化就提前查 DONE，也保留入场检查和定期重查。A5 六段链曾测到五处交接分别有 32、64、32、1、32 个实际 DMB 目标。A6 的目标数以 54 组 1C1V 的实际排表和收发记录为准。[A5 发送](https://github.com/hw-native-sys/simpler/blob/18a7a06c696cacb5835ec424b9c0855a54af12ce/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L737-L799) · [A5 接收](https://github.com/hw-native-sys/simpler/blob/18a7a06c696cacb5835ec424b9c0855a54af12ce/src/a5/runtime/host_build_graph/aicore/calendar_loop.h#L474-L580) · [六段链实测](../design/percounter-peer-dmb.md)

**A5 双核探针验证到哪一步。** 950DT_9581 上，两颗 AIC 直接收发，物理核 0→54 的接收值从 `0` 变成 `0x1357`。`INC → DSB_DDR → DMB` 的一次采样中，接收核看到新序号后首次查数为 2，最终为 2。提前发 GM 提醒的对照先读到 1，等发送方补记后才到 2。这个探针验证了该次 AIC→AIC 收发，并能分辨首次查数与最终值。SDK 给出的 `DSB_DDR` 作用域是 GM 访问，A6 跨端的可见顺序仍需平台接口说明及收发实测。[A5 双核原始记录](https://github.com/hw-native-sys/simpler/blob/a723ae8f7201ed6db25b089fd68af6d0a4e6babc/tests/fdwic/peer_dmb_ordering/README.zh-CN.md#2026-11-25-实测) · [Ascend C 数据屏障](https://asc.gitcode.com/api/SIMD-API/tensor_api/sync/data_barrier.html)

蓝区用离线工具检查了 007 的 A5 六段链 run6。t3 的 AIV 共记录 64 次定向发布，其中一条能与 t4 的实际读取配对。同一轮中，t3 block 4 的 V0（worker 40）用 MTE3 向 worker 0 发布序号 206，t4 的 C（worker 0）看到 206 并复查 DONE，归档的计数是 288。这份显示用文件省去了写入前打点，DONE 和寄存器写的可见顺序仍须结合原始记录判断。007 的 A6 run9 只保留了 434 次业务核条带，工具将它标为证据不足。[A5 调度泳道](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/a5/full_wave_mix_chain-a5-calendar-L2-run6.json) · [归档说明](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md#泳道图)

**A6 已证实的通路。** 本仓历史对照 `9ad31d68f` 和冻结 HBG `a1b5a4b2d` 中，CP1（执行控制程序的 AICPU 侧进程）写目标核的 IPC0，目标核读本核 IPC0。退出确认由核写本核 IPC4，CP1 读回。早期迁移基线已有 54C+54V 全部启停、30 个可写缓冲区通过的实卡记录。HAL 的 `halResMap` 返回指定目标进程的虚拟地址，本仓控制窗口指定 `PROCESS_CP1`。CntNotify 的 RECORD 是另一种资源，其 AICore 加一能力有独立实测。IPC0 的 AIV 写权限仍需依据该寄存器窗口的约定。[历史对照](https://github.com/HaoZhang1024/simpler/blob/9ad31d68fab46f03cab97799ab0c980de014fe09/tests/fdwic/a6_dsv41_scheduler/doc/a6-a5-comparison.zh-CN.md#L90-L105) · [迁移实卡记录](https://github.com/mihudaner/simpler/blob/392fae8b8efa15dc65cff15e6ce1f764ecd60d9a/tests/fdwic/a6_dsv41_scheduler/doc/a6-migration.zh-CN.md#L169-L194) · [HAL 地址约定](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h#L6016-L6027)

蓝区用 CANN 9.3.0 为 `dav-920r1-vec` 和 `dav-920r1-cube` 分别编译了三个本核函数。两种目标下，`get_ipc_reg_0()` 生成 `MOV X0, IPC_REG_0`，`set_ipc_reg_0(value)` 生成 `MOV IPC_REG_0, X0`，`set_ipc_reg_4(value)` 生成 `MOV IPC_REG_4, X0`。这些指令的操作数只有本核寄存器和值，未携带目标 worker。已有 64 位 CP1 启停握手、失败的 32 位 AIV 标量写、A5 实际使用的 MTE3，写方和访问方式均有差别。对端映射、允许的发送方、位宽和可见顺序需以 A6 平台约定为准。[离线核验脚本](../../../tests/support/a6_calendar/inspect_ipc_sdk.py) · [原始对照](#field-barm)

迁移分支 `920161d80` 改用一个 CntNotify SET/read 槽传递 START/EXIT，任务间的完成通知仍走 HSCB。HSCB 的 Record 按组计数，硬件把回执送到后继的本核 `IPC_SCB_0`。AIV→指定后继的独立提醒仍缺成功读回，本仓 A6 关闭 peer hints。[生命周期槽变更](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/doc/a6-environment.zh-CN.md#L9-L13) · [IPC 与 SCB 通路](https://github.com/mihudaner/simpler-a6/blob/920161d800b819f6861a4112c4fa5a5cd78d1661/tests/fdwic/a6_dsv41_scheduler/results/007-calendar-scheduler/README.zh-CN.md#跨核提醒与-hscb) · [本仓选边开关](../../../src/a5/runtime/host_build_graph/host/state.h#L190-L198)

**正式 A 的验收。** 先请平台明确 Ascend960DT_966B7、CANN 9.3.0（1022）上 AIV 向指定 AIC/AIV 发提醒的支持接口，包括核侧可访问的资源、允许的方向和跨 die 范围、写入宽度、DONE 与提醒的可见顺序。拿到接口后，先在实际需要的方向验证一条依赖。记录两端物理核号、同轮发送与接收序号、接收后首次 DONE 实读值、阈值和后继入核时刻。安排接收端先开始等待，并用发送关闭的对照核对后继仍能靠 DONE 放行。晚到接收端、计数未达阈值和重复启动也要过功能校验。发送打点只说明本核发出了操作，必须配对后继实读和查数。若平台确认无满足条件的接口，保留 A 未测，继续交付 A0/B。[通知证据检查入口](../../../tests/support/a6_calendar/peer_ipc0.py)

**正式 A/B 的计时。** 单边验收通过后，再用同一张 A6、同一份业务镜像、输入和落核计划比较六段链。每轮校验六路输出及 padding、434 个成员执行、五个阈值和终点 434。L2 核对 A 的选中边确实走提醒触发的 DONE 复查，B 的同一边走 HSCB Record/Wait，同时记录仍为其他消费者保留的 SRAM 读写。优先看有 AIV 发送者的 t1→t2，t3→t4 仅在实际排表选中并有收发证据时纳入提醒收益分析。交错采集无剖析的 AICore 和 Device L0，再从 L2 单列五处末前驱返回到首后继入核的间隔。若要量提醒本身的收益，A0 与 A 固定 CntNotify 槽、定期复查周期和启停方式，只切换提醒。现有正式 A/B 脚本检查 t3→t4。若实测只有 t1→t2 命中，蓝区先把正式采集的判据接到这条边。已交付的 A0/B 继续按原口径采样。[正式 A/B 对照入口](../../../tests/support/a6_calendar/hscb_pair.py) · [A0/B 任务与回填](README.md#yellow-next)

<a id="gitcode-a6-registers"></a>

### GitCode 中 Ascend960DT 的寄存器与核间通知实例

12 月 4 日按 GitCode 的 `9.3.0` 源码核对了调用者、接收者和目标选择方式。Ascend C 将 Ascend960DT 对应到架构 9201。下面四例给出了实际走到的路径。[芯片与架构映射](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/utils/tiling/platform/platform_ascendc.cpp#L444-L449)

| 源码里的用途 | 谁写、谁收，目标怎样确定 |
| --- | --- |
| PyPTO 的 IPC0 / IPC4 派发 | AICPU 的 `SendTaskToAiCore` 选定 `coreIdx`，通过该物理核的 ready 寄存器下发任务。920R1 核侧 `ReadReadyReg()` 读自己的 IPC0，`SendRegAck`、`SendRegFinish` 用本核 IPC4 回送任务号和完成状态。核侧的 `set_ipc_reg_0(0)` 出现在握手前的 `ResetIpcReg()`。这条双向通信的另一端是 AICPU。[派发调用](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/machine/device/dynamic/aicore_manager.h#L1113-L1138) · [按核读写](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/machine/device/dynamic/aicore_hal.h#L152-L169) · [核侧取任务](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/interface/machine/device/tilefwk/aicore_entry.h#L113-L138) · [ACK/FIN](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/interface/machine/device/tilefwk/aicore_entry.h#L221-L236) · [本核清零](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/interface/machine/device/tilefwk/aicore_entry.h#L403-L408) |
| FlashAttentionScoreGrad 的 V→C 硬件提醒 | 实验目录中 arch92 量化实现的 `TransferGradient` 使用模式 4。AIV 处理完一个梯度槽后用 `CrossCoreSetFlag` 归还该槽，配对 AIC 通过 `CrossCoreWaitFlag` 等同一槽号。9201 原生分支对应 `set_intra_block` / `wait_intra_block`。`PIPE_MTE3` 指发信流水，槽号标识事件，硬件配对决定接收者，Wait 会阻塞指定流水。[算子模式](https://gitcode.com/cann/ops-transformer/blob/0a940952dffdd3ef5d6c2c38f5583ea587dcc0fd/experimental/attention/flash_attention_score_grad/op_kernel/arch92/quant/flash_attention_score_grad_kernel_quant_arch92.h#L205-L212) · [算子收发](https://gitcode.com/cann/ops-transformer/blob/0a940952dffdd3ef5d6c2c38f5583ea587dcc0fd/experimental/attention/flash_attention_score_grad/op_kernel/arch92/quant/flash_attention_score_grad_kernel_quant_arch92.h#L419-L450) · [原生发送](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L846-L866) · [原生接收](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L992-L1012) |
| 同一 AIV 还要通知另一组 Cube | 9201 的 3510 兼容分支在特定 MIX 配置下启用。`NotifyEventCompatibleMode4Impl` 对配对 Cube 发硬件 flag，对相邻另一组 Cube 则查核号映射，在该 Cube 对应的 **GM 计数槽** 加一。对方从自己的 GM 槽读取并消费通知。这里源码明确给出了跨组选目标及其传输介质。[生效条件](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/kernel_utils.h#L53-L65) · [两条发送路径](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L724-L752) · [接收和消费](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L900-L936) |
| AIC 读写映射的调试寄存器 | Runtime 为各核建立 `RES_DBG_ADDR` 调试资源映射，目标进程为 CP1。9201 的 Dump 代码用当前核号选择本核的调试块，Cube 路径对本核 debug bus 执行 `st_dev` / `ld_dev`。这说明映射能否供核使用要结合具体资源、核型和用途判断。该实例的资源是本核调试总线。[Driver 调试资源定义（master 快照）](https://gitcode.com/cann/driver/blob/12574d07d3f8c84a104e411a4ebb736538c07c94/pkg_inc/hal_pkg/dpa_pkg.h#L23-L40) · [Runtime 建表](https://gitcode.com/cann/runtime/blob/eb990cb0bf830bc101e988852b2c707688d6a730/src/runtime/core/src/dfx/printf.cc#L1162-L1235) · [本核选块](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/utils/debug/asc_debug_utils.h#L129-L147) · [核内读写](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/utils/debug/npu_arch_9201/asc_aicore_dump_utils.h#L100-L110) · [Cube 调用点](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/utils/debug/npu_arch_9201/asc_aicore_dump_utils.h#L191-L218) |

PyPTO 也给出了 AICore 自己解依赖的例子。`DrcoResolveOneEncodedSucc` 原子递减 GM 中的前驱数，最后一个前驱触发后继处理。普通就绪任务可以经 `DrcoLocalReadyMatrixPushBatch` 写进 GM 就绪槽。区分这条路径与上表的 AICPU 寄存器派发，才能判断一个调用点是否在做任务间通知。[后继依赖计数](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/interface/machine/device/tilefwk/aicore_entry_drco.h#L1268-L1281) · [就绪槽写入](https://gitcode.com/cann/pypto/blob/e2b4c34aec3e245972a8a4c38ad180341ae883bf/framework/src/interface/machine/device/tilefwk/aicore_entry_drco.h#L633-L666)

蓝区已装 CANN 9.3.0 的 9201 头文件也把模式 4 降为组内 set/wait。该安装头文件中未找到上表的 `NotifyEventCompatibleMode4Impl`，表里的跨组 GM 行为归于链接指定的公开版本。此前引用的 `BlockSync::MakeBarrier` 则按 HSCB 组号和到齐数登记等待、报到，再等本核 SCB 回执，对应 B 组的机制。[HSCB 屏障调用](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_sync_impl.h#L1121-L1139) · [HSCB Store 实现](https://gitcode.com/cann/asc-devkit/blob/522c661a2b2fcbbf602a405cfef844e4e65f9ded/impl/basic_api/dav_9201/kernel_operator_hscb_impl.h#L29-L41)

对本仓六段链，组内 flag 可用作固定 1C1V 配对的局部对照。t3 有 54 个 AIV，在固定配对下至多一个与 t4 的那颗 AIC 同组。t1→t2 的待验证方向则是选定的 V→V。正式 A 仍缺一个能让前驱 AIV 指定跨组后继、让后继观察通知并复查 CntNotify 的寄存器接口。这次核对的是源码及已装头文件，未新增上卡样本。[用例拓扑](../../../tests/support/a6_calendar/full_wave_mix_chain.cpp#L18-L32) · [A 组交接](README.md#peer-a-check)
