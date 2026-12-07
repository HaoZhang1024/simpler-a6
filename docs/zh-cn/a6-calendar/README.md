# A6 日历调度 · 黄区交接
- 日期：2026-12-07（本 agent）
- 背景：六段链通知机制双臂配对（HSCB vs CntNotify/SRAM，见 `gap-stats-l2-ea73b5e22.md`）完成后，确认 A6 上是否存在可用的 core-to-core 寄存器通知通路（即 A5 的 peer-DMB 能力在 A6 是否保留），并核实代码中禁用守卫的出处。
- 结论速览：**A6 上 core-to-core 寄存器通知只有 HSCB GroupSync（SCB 短寄存器 + 0x21C 端口）一条已验证通路**；A5 式直写对端核 IPC/DMB 寄存器不可用（软件禁用 + 实测崩溃，根因在蓝区）；IPC0/IPC4 只承担 AICPU↔AICore 任务通道。

## 决策（2026-12-07）

1. **DMB（peer 直写对端寄存器）基线验证不再进行**；
2. 通知机制**只走 HSCB**；
3. 相关测试 case 由**蓝区补齐**（建议清单见第五节，含 12/3 崩溃根因在内的待证项）。

对现有工作的影响：hscb_pair 双臂实验已完成存档；后续通知机制演进只在 HSCB 上迭代，多轮 reset/epoch、跨 launch late waiter 等 HSCB 待证项由蓝区 case 覆盖后再正式接入。

## 一、寄存器映射（A6 黄区平台）

| 逻辑名                | A5 (DAV_3510) | A6 (DAV_9201)                                                | 方向/用途                                                    |
| --------------------- | ------------- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| DMB / DATA_MAIN_BASE  | SPR 0xD0      | **IPC0 @ 0x5500**                                            | AICPU→AICore：任务门铃/分发 token（高 32 位 doorbell + 低 32 位 token），AICore 侧只读 |
| COND                  | SPR 0x5108    | **IPC4 @ 0x5520**                                            | AICore→AICPU：FIN/ACK 回执                                   |
| SCB0..15（短寄存器）  | —             | SCB @（SPR 窗口）                                            | 本核读写；GroupSync 的 wait 完成落点（scb0）                 |
| HSCB record/wait 端口 | —             | AIC 0x21C000008/0x21C000000 + get_only_coreid()*0x20000；AIV 基址 +0x100000 | 写**自己的** record（硬件转发）；wait **自己的**端口 + WaitSpr(0,1) 阻塞 |

关键事实：

- PyPTO `aicore_constants.h` DAV_9201 命名空间：`GetRegMainBase(DAV_9201) → REG_IPC_REG_0(0x5500)`、`GetRegCond(DAV_9201) → REG_IPC_REG_4(0x5520)` —— A6 上 DMB/COND 的角色由 IPC 寄存器顶替，旧 SPR 地址（DAV_9201 里仍保留 0xD0/0x5108 常量但 getter 不再路由过去）。
- DAV_9201 拓扑常量：MAX_CORE=70、AICORE_PER_DIE=35、MAX_AICORE_NUM=140、MAX_AICPU_NUM=11、SUB_CORE_PER_AICORE=2、AIV_NUM_PER_AI_CORE=1。
- AICore 侧对 DATA_MAIN_BASE(IPC0) 只读：SPR 写端口拒绝自写（`inner_kernel.h:89-130` 注释：高半字是 AICPU 写的 early-dispatch doorbell）。
- CANN 9.3.0 intrinsic 家族（stub_fun.h:7138-7161 / 7329-7344）：`get/set_ipc_reg_0..7` + `get/set_ipc_scb_0..15` —— **只有"读/写自己核"的接口，不存在"写指定 core"的接口**。

## 二、`#if` 守卫出处（不是本轮加的）

`calendar_loop.h` 三处 `#if !defined(__DAV_CUBE__) && !defined(SIMPLER_PLATFORM_A6)`（L794/838/1252，守护 `percounter_write_peer_dmb` / `percounter_send_peer_notifications` 等 peer-DMB 写路径）git blame 全部指向：

```
9d044ebbb1 (HaoZhang1024 2026-12-01) Add: run the HBG calendar with CntNotify on A6
```

即 A6 移植时在 A5 上游原有的 `!__DAV_CUBE__`（A5 上只允许 AIV 写 peer DMB）之上追加 `!SIMPLER_PLATFORM_A6`，把 peer-DMB 通路整体关闭；同一提交也让 supervisor.h 的 `percounter_bind_peer_endpoints` 在 A6 直接 return false（A5 上该函数把 endpoint.address 绑到对端核的 DATA_MAIN_BASE 寄存器页）。

A5 peer-DMB 机制（供对照）：producer（仅 AIV）经 host 预绑的 `peer_endpoints[worker].address`（=对端核 DATA_MAIN_BASE）做 GM 原子写 / MTE3 向量拷贝；上游史：a723ae8f(#3304 AIV peer DMB notifications)、f0c094d4(#3327 DMB as kernel return hint)、00c96289(#3410 omit redundant DMB broadcasts)。

12/3 的 A 臂实验曾临时绕过这些守卫（LOG 7.44–7.46），实测崩溃后已还原；当前树上这些文件干净（未提交改动仅 3 个工具文件）。

## 三、三条通路的能力矩阵

### 1. AICPU↔AICore（IPC 寄存器）：✅ 可用，生产在用

- IPC0（0x5500）：AICPU 侧 64 位 MMIO 写（`inner_platform_regs.cpp`）→ AICore 侧 `get_ipc_reg_0()` 读；PyPTO tilefwk `aicore_entry.h:116` 读任务状态、`:368` 清零。
- IPC4（0x5520）：AICore 侧 `set_ipc_reg_4(idx|AICORE_FIN_MASK)` 回 FIN（`aicore_entry.h:205/214`）→ AICPU 侧读。
- 更早旁证：a2a3 `scheduler.h:965-967`，AICPU 把 64 位 (tk<<32)|tk 写入受闸 AICore 的 DATA_MAIN_BASE 放行。
- 我们所有跑通的运行（lifecycle init/exit、任务分发、完成握手）都依赖这条通路；同事仓 A6 协议史：e44a81e5（IPC0 放行 + IPC4 退出确认）、e4b7e994（IPC0/IPC4 64 位编码 + GM HELLO/GOODBYE）。

### 2. AICore→AICore 直写对端寄存器（A5 peer-DMB 方式）：❌ 不可用

- 软件层：9d044ebbb `#if` 禁用三处 + `percounter_bind_peer_endpoints` A6 return false。
- 硬件层：12/3 vwrite 实验（LOG 7.46）——AIV 标量原子写对端 DATA_MAIN_BASE 窗口 → EZ9999、core 0、21s 看门狗、507018→507015 强制复位；写关对照 diag5/6 verified。根因（端点 vs 写法 vs 硬件禁止）已交蓝区。
- intrinsic 层：CANN 无"写指定 core"接口；IPC1-3/5-7 全代码库无使用、无跨 AICore 证据。

### 3. AICore→AICore 经 HSCB：✅ 官方路径，已验证

- 机制：写自己的 record 端口，payload 含 acsqId/notifyIdx（notifyIdx = groupID + 77824 + 160*acsqId），硬件转发；对端 wait 自己端口（订阅/武装，非阻塞）+ `WaitSpr(0,1)` 本地阻塞；完成落 SCB0，`set_ipc_scb_0(0)` 复位。
- 同事验证矩阵（a6-hscb.md，623 行全文已存 `Temp\opencode\a6-hscb-colleague.md`）：C→C、V→V、C→V、V→C 1→1 全 pass；C 54-block / V 54-block barrier pass；mixed 54C+54V expect=108 pass；pre-arm 可用。
- 语义要点：**Wait（clearFlag=0）支持 late waiter**（record 先到也可过）；**WaitClr 要求至少一笔 record 在其后到达**，否则 507046；多轮 reset/epoch 未证；跨 launch late waiter 此前用 WaitClr 测的 507046 结论无效，需用 Wait 重测。
- 身份/地址：C/V 由编译目标（`__DAV_CUBE__`/`__DAV_VEC__`）决定，地址步进用 `get_only_coreid()`（不能用 `get_coreid()>=64` 猜，会角色错位）。
- 我们 hscb 臂（114bb0942 "route the A6 calendar through HSCB"）即此机制，板上跑通并完成双臂配对与泳道分析。

## 四、gitcode 可达性

- 官方 `AscendC::GroupSync<scb_id>` 实现在 gitcode `cann/asc-devkit` `impl/basic_api/dav_9201/kernel_operator_group_sync_impl_arch_9201.h`（公共头 `include/basic_api/kernel_operator_group_sync_intf.h`）；**本地 CANN 9.3.0 没有这套**，只有旧 `kernel_operator_sync_impl.h` 的 MakeBarrier（BASE_ADDR=0x400000，A6 上实测 507015/507046 全失败，勿再用其常量）。
- 当前环境 gitcode.com 与 github.com 均被代理拦截：curl 全 000；requests + requests-negotiate-sspi（ENV_INFO 记载、`clone_repos.py` 使用的通路）现也 407 Tunnel Authentication Required——该通路已失效，本次未能直接抓取官方头。
- 同事已从官方头文件提取全部常量并上板验证（第三节的地址/payload 即来自该提取），证据效力足够；工程正式接入时应改用新版 CANN/asc-devkit 的公共 `GroupSync<scb_id>` 接口，不长期依赖内部 impl 头或手工复刻。

## 五、遗留给蓝区的测试 case 清单（建议）

1. **12/3 崩溃根因**：AIV/AIC 标量与向量写对端 IPC 窗口（DATA_MAIN_BASE）——端点地址错误 vs 写法（atomic/MTE3/GM store）vs 硬件禁止跨核写，三者定位。
2. **IPC1-3/5-7 的连接对象与方向**（是否预留 AICore↔AICore 通道，还是全部 AICPU↔AICore）。
3. **SCB0..15 短寄存器完整语义**（GroupSync 仅用 scb0，其余 15 个用途与生命周期）。
4. **HSCB GroupSync 多轮 reset/epoch**：同 launch 两轮已过；>10 轮、轮次边界显式 reset、独立 late consumer 未证。
5. **跨 launch/stream late waiter 用 Wait（clearFlag=0）重测**（此前 507046 结论基于 WaitClr，无效）。
6. **AICPU 向任意 AICore IPC 寄存器写的通用性**（当前仅 lifecycle/分发/退出路径验证过）。

## 六、证据文件索引

- 本仓（$WT = /npu/machine/z00880344/a6-swa-port/src/a6-hscb-repo @ ea73b5e22）：
  - `src/a5/platform/include/common/platform_config.h:491-497`（A6 偏移 0x5500/0x5520 及方向注释）
  - `src/a5/platform/onboard/aicore/inner_kernel.h:89-130`（read_dmb_high32→get_ipc_reg_0；SPR 写端口拒绝自写）
  - `src/a5/runtime/host_build_graph/aicore/calendar_loop.h:794/838/1252`（peer-DMB 守卫，blame 9d044ebbb）
  - `src/a5/runtime/host_build_graph/aicpu/supervisor.h:112-148`（peer endpoint 绑定，A6 return false）
  - `src/a5/platform/onboard/aicpu/inner_platform_regs.cpp`（AICPU 64 位 MMIO）；`aicore_lifecycle.cpp:278/290/316`
  - `src/a2a3/runtime/host_build_graph/runtime/scheduler/scheduler.h:965-967`（a2a3 DMB 闸门写）
- PyPTO（只读）：`/npu/l00938747/pypto/framework/src/interface/machine/device/tilefwk/aicore_constants.h`（DAV_9201 寄存器表）、`同目录 aicore_entry.h:116/205/214/368/369`（IPC0/IPC4 用法）
- CANN 9.3.0：`stub_fun.h:7138-7161/7329-7344`（get/set_ipc_reg_0..7、get/set_ipc_scb_0..15）
- 同事仓（只读）：`/npu/w00949861/pypto/simpler` @920161d8（commits a723ae8f/f0c094d4/00c96289/e44a81e5/e4b7e994）；未跟踪 `tests/fdwic/a6_dsv41_scheduler/doc/a6-hscb.md`（本地拷贝 `Temp\opencode\a6-hscb-colleague.md`）
- 本项目：`A6-PORT-LOG.md` §7.44–7.46（A 臂失败定论）；`bluezone-1203/gap-stats-l2-ea73b5e22.md`（hscb 臂实证与双臂数据）
## 12 月 4 日已完成

本仓 `114bb0942` 的 HSCB 六段日历已在 Ascend960DT_966B7 设备 0 跑通。黄区用 x86_64 本机包完成同进程两轮、新进程一轮。每轮六路输出和 padding 均通过，434 个成员全部执行，AICPU 三次均观察到末段完成值 434。原始四个 runtime 文件的摘要、三轮排表签名和间隔保存在本次回执中。[现场回填](https://github.com/HaoZhang1024/simpler-a6/blob/ea73b5e22fb45abb15095e2edc3c757606d04d73/docs/zh-cn/a6-calendar/README.md) · [本仓 L2 对比](comparison.md#own-hscb)

| 执行包 | 在哪一步得到什么结果 |
| --- | --- |
| GitHub r1，Linux AArch64 宿主 | 现场下载校验一致。x86_64 Linux 在执行 `native-runner --describe-layout` 时返回 `[Errno 8] Exec format error`，此时尚未打开 A6。发布页和附件标签已标明宿主架构。[r1 发布页](https://github.com/HaoZhang1024/simpler-a6/releases/tag/a6-hscb-six-stage-r1) |
| 现场留存包，Linux x86_64 宿主 | 相同源码和 PTO-ISA pin，先得到 `offline_pass`，再得到 `a6_pass`。本轮直接使用这一包。打包工具以 x86_64 为黄区目标，在编译前核对宿主，在运行前核对 native-runner、Host runtime、编排库、识别工具和它的宿主侧库共五个 ELF。[打包入口](../../../tests/support/a6_calendar/make_hscb_smoke.py) |

上批 release CDN 受现场代理限制，黄区经 GitHub API 资产端点取得原文件并校验一致。这次只通过 Git 更新测量脚本。

<a id="yellow-next"></a>

## 黄区本轮执行

这批只比较六段链的 **A0（CntNotify，关闭对端提醒）与 B（HSCB，本核 SCB0 轮询）**。沿用上次在 `/npu` 卷本机重建 B 的 checkout、CANN 9.3.0（1022）、Python 3.11 环境和同一张设备 0。分卡入口提供 `TASK_DEVICE`。新批次由 Git 拉取脚本，输入使用现场已有的 x86_64 包。

在上述 checkout 根目录执行下面一段。若上次把本机包另存在其他目录，先把 `B_PYZ` 设为那份已返回 `a6_pass` 的包的绝对路径。输出目录与编译临时目录都放在该 checkout 的 `build/` 下，使用 `/npu` 空间。

```bash
(
  set -e
  git pull --ff-only https://github.com/HaoZhang1024/simpler-a6.git calendar-cntnotify
  TMPDIR="$PWD/build" python3 tests/support/a6_calendar/compare_hscb_a0.py \
    "${B_PYZ:-$PWD/build/a6-hscb-smoke.pyz}" \
    --output "$PWD/build/a6-a0-hscb-$(date +%Y%m%d-%H%M%S)"
)
```

脚本复用包内同一份 runner、callable、输入与参考值。A0 优先取源码、PTO pin 和四份运行库校验匹配的已有构建，缺少时在独立目录只构建 A0。每组先跑一次预热和一次正式 L2，核对实际落核、434 个成员和两种通知通路。两份正式 L2 的排表一致后，按 A0、B、B、A0 跑 L0，每个进程预热 1 轮、正式 5 轮，每组共 10 个正式样本。每轮均核对数值。[执行代码](../../../tests/support/a6_calendar/compare_hscb_a0.py)

## 最新回填区

| 回填项 | 本轮填写 |
| --- | --- |
| 执行状态 | 填 `status`、设备型号和 `build.host_arch`。成功为 `completed`。中途停止则贴 `error`、`log_lines` 与 `runs` 里最后一组的目录名 |
| 两份 L2 | 填 `same_observed_l2_layout`、A0 的 CntNotify 槽数、B 的 `terminal`，以及两组各五个 `gaps_us` 和 `L2_B_minus_A0_gaps_us` |
| 两组 L0 | 从 `feedback.json` 贴 `L0` 和 `B_minus_A0_us`，包含 AICore、Device 的均值和中位数。负差表示 B 用时较短。原始逐轮数据和日志留在该批输出目录 |

<a id="peer-a-check"></a>

## A 组：确认 AIV 向指定后继发提醒的通路

B 组按上面的命令继续运行。A6 的 CP1→核 IPC0、核→CP1 IPC4 已有实卡证据，现有 AIV 对端标量写两次报核异常。GitCode 的 9201 算子有配对 V→C 的硬件 flag 实例，3510 兼容实现给相邻另一组 Cube 发提醒时用 GM 计数。**目前缺的是原生 1C1V 下，AIV 跨组向日历指定后继发送寄存器提醒的接口或成功样例。** [GitCode 调用与适用范围](comparison.md#gitcode-a6-registers) · [正式 A 验收方法](comparison.md#hscb-ab)

**黄区现在可以补什么。** 如果内网已有接口说明或成功样例，请在下表填出处、发送者、目标核选择方式、允许的位宽和可达范围。若只有此前的启停记录、HSCB 回执或 `diag1/diag7`，这些结果已归档。正式 A 的上卡用例由蓝区根据确认的接口准备。

若已有 A 组的原始 L2 或带调度事件的 Perfetto 文件，可以在 B 运行期间用 CPU 检查。将 `A_L2` 指向那份文件或它的批次目录。在 `/npu` 上当前 Simpler checkout 根目录执行下面一段，工具和报告写入新目录。

```bash
(
  set -e
  : "${A_L2:?请指定已有 A 组 L2 文件或该次运行的目录}"
  a_out=$(mktemp -d "$PWD/build/a-peer-offline-XXXXXX")
  git fetch --no-tags https://github.com/HaoZhang1024/simpler-a6.git calendar-cntnotify
  git show FETCH_HEAD:tests/support/a6_calendar/peer_ipc0.py > "$a_out/peer_ipc0.py"
  python3 "$a_out/peer_ipc0.py" audit "$A_L2" --case six-stage --output "$a_out/trace"
  printf 'A 组离线回填文件 %s\n' "$a_out/trace/feedback.json"
)
```

六段链会分别检查 t3→t4 的 V→C 和 t1→t2 的 V→V。四任务菱形用 `--case diamond`。只含业务核条带的 Worker View 会得到 `insufficient`。报告分别列出定向发布、收端读到新序号、首次及后续复查。旧记录的 `count` 是 DONE 读数，当前记录的 `ready_inputs` 是已满足的输入数。

蓝区已完成 CANN 9.3.0 的本核指令对照。若现场编译器版本不同，在含新工具的 checkout 根目录执行 `python3 tests/support/a6_calendar/inspect_ipc_sdk.py --output "build/a-ipc-sdk-$(date +%Y%m%d-%H%M%S)"`，回填 `feedback.json` 中的编译器版本和两种目标的结果。[离线指令检查](../../../tests/support/a6_calendar/inspect_ipc_sdk.py)

| A 组回填项 | 在这里填写 |
| --- | --- |
| 平台接口或已有成功样例 | 型号、CANN 版本、文档或样例位置、核侧 API、写方、目标角色/簇、位宽和发布顺序。若平台明确限定 CP1 为写方，填适用的寄存器和接口范围 |
| 已有 L2 的离线结果 | 填 `status`、`evidence_scope`、边、协议支持的发送方式，以及一条配对样本的 epoch、两端 worker、token、后继复查值。若信息不足，填 `reason` 或该边的 `limitations` |

## 已验证的现场版本

| 项目 | 结果与用途 |
| --- | --- |
| 1C1V 排表 | 蓝区 `56c594e3b` 在现场对应 `227d1c501`。满波 MIX 掩码 3、Vector 掩码 2；带提醒的 SPMD 边数 4 → 3，等待行数 163 → 109。CntNotify 绑定 2 槽，六段链累计 target 为 54、162、216、324、326、434 |
| A0 · 读开写关 | `diag5` 关闭读、写，`diag6` 打开核侧 IPC0 读、保持对端写关闭。两组 L0 都是 1 次预热、1 次正式，六路输出及 padding 均通过。保留 `diag6` 为现场功能基线 |
| A · SRAM DONE + 对端寄存器提醒 | `diag1`、`diag7` 启用 AIV 向对端窗口的标量写时均出现 `EZ9999`，随后看门狗超时并需要复位。本轮结束这条写法的验证，A 组性能栏留空。核侧 IPC0 读、AICPU 绑定和 Host 规划沿用现场已验版本 |
| B · HSCB | 本仓 `114bb0942` 在 x86_64 宿主、A6 设备 0 上三轮通过，五处 L2 间隔已归档。本仓 AICore/Device L0 在本轮 A0/B 任务中测量。其他实现的 L0 按原版本保留在[性能对比](comparison.md#field-009) |

AICPU 能读目标窗口和 AIC 能读自己的 IPC0，分别覆盖两个读端。HAL 给出的是指定目标进程的虚拟地址，本仓对寄存器窗指定 CP1。现有资料与实测支持“该 AIV 标量写路径在此环境不可用”；其他物理接口的能力仍需平台依据。HSCB 的核间通知已有实测。后续发送接口的确认与改动归蓝区。[HAL 地址约定](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h) · [数据与对照范围](comparison.md#field-barm)

## 历史批次的构建与环境

- **现场工作目录。** 当时使用 barm checkout、CANN 9.3.0（1022）和已激活的 Simpler Python 3.11 环境。该批 Python 包和本地 `_task_interface` 来自 barm，解释器来自现场已验证的 venv。现场已用 `build/pybind` 构建绑定。
- **已有产物。** 现场 CntNotify 在 `build/lib/a6/onboard/host_build_graph`，barm 的 `--calendar-hscb` 产物目录名是 `host_build_graph-hscb`。工具可以直接接收包含三个 runtime 文件的目录；沿用原 runner 接受的 runtime 名，在本次输出目录临时对应到原库，原库继续留在现场构建位置。
- **环境修复。** 更新交接记录时，绑定按参与编译的源码检查；六段链按原清单中的后端、runtime 源码、PTO pin 和四个库文件校验，保留原构建提交。后续确有库代码变动时，普通 A6 CntNotify 构建成功会写清单。运行时只读清单。蓝区使用已有 Python 3.11 绑定做过改前、改后对照，原绑定、四个库和原清单均逐文件核验一致。
- **交付。** 环境工具补丁文件为 `a6-env-reuse-3fd0f98d5.patch`，对应蓝区 `3fd0f98d5`。已对上次交付基线 `56c594e3b` 试应用并逐文件核对；`7606d6b1d` 是黄区本地提交。该批上卡使用现场持有 `/tmp/a6-device.lock` 的入口。[工具补丁](https://github.com/HaoZhang1024/simpler-a6/commit/3fd0f98d5ba8fa82665623666c76cd018d1907d3.patch)

### 复用已有记录

原始六段链 L2 可在已有的工具目录用系统 Python 离线读，输出写到新目录；这一动作只在需要核对某一轮时使用。

```bash
python3 tests/support/a6_calendar/hscb_pair.py inspect "$CHAIN_L2_JSON" --output "$OUT"
```

源日志保存在黄区。barm 本批的 `diag1/5/6/7`、绑定明细、库与构建来源见[原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/5323c6281ba0d99bb405bfc20fcfade4769e7018/docs/zh-cn/a6-calendar/README.md#最新回填区)。009 的十轮、五处间隔和统计口径见[已测结果](comparison.md#field-009)。

## 12 月 2 日 · 54 组布局修复已通过实卡验证

| 项目 | 黄区结果 |
| --- | --- |
| 环境 | Ascend960DT_966B7，逻辑卡 0，54 AIC + 54 AIV，CANN 9.3.0（1022），PTO-ISA `d5008d76` |
| 版本与批次 | 首轮 `52dad1f2a`，`build/yellow-20261201/`。补跑用 `26cd74733`，`build/yellow-layout54/`。结果同步到分支的提交为 `c46a4feea`。本批没有测后来加入的本仓 GM 对照 |
| GM 与单核 INC | 从原批次接续 GM 实测、设备识别和 INC 记录。INC 映射读回长度为 4 字节，核向 `SET + 0x20` 写 1，两次启动均读回 `[0,1,2]` |
| 六段 MIX 链 | `chain-dfj4hsys` 为 `ok`。L0 10 轮共 60 份输出校验，L2 1 轮共 6 份，均含 padding。t0–t5 分别执行 54、108、54、108、2、108 个成员，合计 434；绑定槽数为 2 |
| 冻结 SWA | `swa-vwmgsf6k` 为 `ok`。L0、L2 每轮均通过 25 份参考输出，L2 记录 645 次成员执行，绑定槽数为 5。冻结数据来源版本 `2f3053ca0` |
| 首轮错误 | 旧版六段链两次、SWA 一次均在 Host 的 `plan_layout` 返回 `-1000`：把 A6 的 54 个 cluster 与 A5 的 36 组上限比较。补跑将容量改为平台定义后，两项业务均已执行并正常退出 |

本批 L0 预热 2 轮、正式 10 轮，L2 另行预热 2 轮、正式 1 轮。分支里收到的是黄区的文字汇总，逐轮 L0、L2 原始记录与 `feedback.json` 存在黄区批次目录。[当批原文](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#批次与环境) · [时延和交接分解](comparison.md)

### HSCB 回传进度

黄区在 12 月 2 日转交了现场未提交的 `a6-hscb.md`（623 行）的实测摘要。此前登记的现场报告、GroupSync 参考头及两个 SDK 头文件用于核对接口和映射；这次补充的是按新版 GroupSync 邮箱协议编写的指令级探针结果。原始日志和探针源码留在黄区，Git 中可复查的是这份摘要。[本次回填原文](https://github.com/HaoZhang1024/simpler-a6/blob/8f20d26289d0298999ab4ac6513b7ee93a5de375/docs/zh-cn/a6-calendar/README.md#L7-L21)

| 探针场景 | 黄区已观察到 |
| --- | --- |
| 核间收发与到齐 | C→C、V→V、C→V、V→C 四方向 1→1 均通过；54C、54V 各自的组屏障，以及 54C+54V 同组、阈值 108 的屏障均通过 |
| 前驱先完成、后继晚到 | 同 launch 先发 54 次 `Record` 再用 `Wait(clearFlag=0)` 通过。先报到再 `WaitClr(clearFlag=1)` 出现 507046 超时；先登记 `WaitClr` 再上报通过 |
| 复用与版本 | group 0 的 `WaitClr` 在同 launch 两轮、同 stream 两次 launch 通过，每轮清本核回执。009 每轮启动时清组，随后使用普通 Wait。现场 CANN 9.3.0 缺少新版公共 `GroupSync<scb_id>` 封装，探针复刻了参考实现 |

本仓默认日历使用 CntNotify。009 的六段链和跨轮探针结果已归入[性能对比](comparison.md#field-009)。
