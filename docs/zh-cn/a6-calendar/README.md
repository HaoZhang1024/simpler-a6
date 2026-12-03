# A6 日历调度 · 黄区交接

## 最新回填区
配套主回执 §5。现场：barm `7606d6b1d` + 2 个未提交修复（state.h peer-gate / production 脚本 on_return），HSCB 臂库 `build/lib/a6/onboard/host_build_graph-hscb`（19:40 重编），六段链 bundle `/tmp/chain-bundle-a6`（434 executions，analytical），native-runner（19:09）。全部日志在 `/tmp/chain-smoke-hscb/`。

## 1. 现象（run2，19:40，peer-gate 修复后）

- warmup run=0 立即失败：bind→sync 失败间隔约 **10.4 s**（非 45s op 超时，非看门狗）。
- host：`aclrtSynchronizeStreamWithTimeout (AICPU) failed: 507018`、`E39999`；随后 bounded drain 失败 507014 → force reset。
- AICPU 侧 5 线程：4 个 `Kernel execution completed successfully`；**supervisor 线程（29741）未完成**——它打印了握手成功后进入监督循环。
- 关键行（device debug log，`/tmp/chain-smoke-hscb/rank0/ascend/debug/device-0/`）：

```
[aicore_lifecycle.cpp:344] AICore retirement: core 0 not released
[aicore_lifecycle.cpp:379] A5 HBG AICore Scheduler: 107 of 108 cores proved retirement; this run's diagnostics are left unsettled rather than read against a core that may still be executing
[aicpu_executor.cpp:430] A5 HBG AICore Scheduler: task timing is not published for a run whose cores did not prove retirement
[aicpu_executor.cpp:552] aicpu_execute: Thread execution failed with rc=-1
```

- supervisor 握手行正常：`[supervisor.h:231] A5 HBG calendar: topology 54 clusters x 1 AIV`。
- run1（19:19，修复前）对照：`[supervisor.h:403] lane reported error 6 (INVALID_ARGUMENTS); task=0 detail=0; 0 of 1 sinks complete`，rc=-5。error 6 已由 peer-gate 消除（run2 再无 lane_error）。

## 2. 计划与 bind（host log 全量相关行，run2）

```
bind_range_calendar: task 0 slot=7200 target=54  defer=16777216   addr=000003ffffff5000
bind_range_calendar: task 1 slot=7200 target=162 defer=33554432   addr=000003ffffff5000
bind_range_calendar: task 2 slot=7200 target=216 defer=67108864   addr=000003ffffff5000
bind_range_calendar: task 3 slot=7200 target=324 defer=134217728  addr=000003ffffff5000
bind_range_calendar: task 4 slot=7200 target=326 defer=268435456  addr=000003ffffff5000
bind_range_calendar: task 5 slot=7200 target=434 defer=536870912  addr=000003ffffff5000
bind_range_calendar: wait kind=0 index=5 cmd=1c2003ffffff5003 target=21961376178
bind_range_calendar: wait kind=0 index=0 cmd=1c2003ffffff5003 target=402653238
bind_range_calendar: wait kind=0 index=1 cmd=1c2003ffffff5003 target=4714397858
bind_range_calendar: wait kind=0 index=2 cmd=1c2003ffffff5003 target=9026142424
bind_range_calendar: wait kind=0 index=3 cmd=1c2003ffffff5003 target=13337887044
bind_range_calendar: wait kind=0 index=4 cmd=1c2003ffffff5003 target=17649631558
publish_calendar_state: A6 calendar: CntNotify bind add_offset=0x20 slots=2 expected=2
publish_calendar_state: A5 calendar: MISS plan=66e8b1068dec6afe rows=434 pid=712513 kind=outer key=515e90ff25340e29
publish_calendar_state: A5 calendar: peer_single=0 peer_dual=0 peer_spmd_edges=0 peer_spmd_wait_rows=0
publish_calendar_state: A5 calendar: ranges=108 phases=1 graph_invocations=0 counters=1 phase_slots=0 fanin_slots=0 fused_fanins=0 fused_2=0 fused_3=0 fused_4=0
```

**wait 描述符解码（黄区已核对，按 `range_completion_wait` 的打包式）**：target = `(task<<32) | ((24+task)<<24) | 链阈值`，cmd 高 16 位 = slot 7200，tag = DEFER：

| 行（index） | target 原值                | task | defer bit 位 | 期望计数 |
| ----------- | -------------------------- | ---- | ------------ | -------- |
| 0           | 402653238 (0x18000036)     | 0    | 24           | 54       |
| 1           | 4714397858 (0x1_190000A2)  | 1    | 25           | 162      |
| 2           | 9026142424 (0x2_1A0000D8)  | 2    | 26           | 216      |
| 3           | 13337887044 (0x3_1B000144) | 3    | 27           | 324      |
| 4           | 17649631558 (0x4_1C000146) | 4    | 28           | 326      |
| 5           | 21961376178 (0x5_1D0001B2) | 5    | 29           | 434      |

链阈值 54/162/216/324/326/434 与排表、009 一致。HSCB DEFER 分支取 `target & CALENDAR_COUNT_MASK` → 期望计数正确（不会把 defer 位算进期望）。

**peer-gate 生效证据**：run2 中 `peer_spmd_edges=0 peer_spmd_wait_rows=0`（SRAM 臂同基线为 3/109）；`counters=1`（单计数器链式累积）、`fanin_slots=0 fused_fanins=0`。

## 3. hscb_sync.h 全文要点（barm `src/a5/runtime/host_build_graph/runtime/scheduler/hscb_sync.h`）

设计注释（原文要点）：每核一个 0x20000 步进命令窗（0x21C000000 区，AIC 半页 +0x0、AIV 半页 +0x10000）；record 写 +0x8、wait 写 +0x0；wait 载荷 clr 位保持 0 时计数永不清零、跨轮累积，期望按 `target × (round + 1)`；notifyIdx = `77824 + slot + 160×acsqId`，slot 编码在日历命令 bits 48..63；段选择：命令 slot 字段携带 `segment*160 + raw`，段 0 保留给旧构建；SCB short reg 武装前、每次 WaitSpr 后清零。

```cpp
// 常量（L42-61）
HSCB_AIC_RECORD_BASE = 0x00021C000008ULL;   HSCB_AIC_WAIT_BASE   = 0x00021C000000ULL;
HSCB_AIV_RECORD_BASE = 0x00021C010008ULL;   HSCB_AIV_WAIT_BASE   = 0x00021C010000ULL;
HSCB_CORE_STRIDE = 0x20000;  HSCB_NOTIFY_IDX_BASE = 77824;  HSCB_NOTIFY_IDX_STRIDE = 160;
HSCB_NOTIFY_IDX_SEGMENTS = 0x80;  HSCB_SLOT_MASK = 0xFFFF;  HSCB_SLOT_SHIFT = 48;

// L65-74：每核窗口（get_only_coreid；__DAV_CUBE__ 走 AIC 半页，否则 AIV 半页）
// L81-91：hscb_arrive(slot)
//   payload = (segment << 25) | (HSCB_NOTIFY_IDX_BASE + raw + HSCB_NOTIFY_IDX_STRIDE * segment);
//   __st_hscb(payload, record, 0, static_cast<bisheng::cce::HscbReqType>(1));
//   其中 segment = slot/160, raw = slot%160  （即 notifyIdx = 77824 + slot）
// L93-108：hscb_wait(slot, target)
//   payload = 同 arrive； payload |= (8 & 0x1F) << 17;  payload |= (uint64_t)target << 32;
//   set_ipc_scb_0(0); pipe_barrier(PIPE_ALL);
//   __st_hscb(payload, wait, 0, HscbReqType(1));
//   __wait_ast_scb(0, 1, PIPE_S);
//   set_ipc_scb_0(0);
// L112-123：hscb_slot_of_command / hscb_address_of_command / hscb_command_with_slot
```

**排查关注点（黄区视角）**：wait 载荷的 `(8 & 0x1F) << 17`（clr/标志位值 8）与 12-02 探针结论（WaitClr=武装时清组 vs Wait=不清组跨轮累积）的对应关系——本设计意图是"永不清零+递增期望"，若 8 的编码实际是 clr=1（武装清组），跨轮/首轮语义都会变；`__wait_ast_scb(0, 1, PIPE_S)` 的 A6 行为；`HscbReqType(1)` 的含义。

## 4. calendar_loop.h HSCB 分支摘录（设备侧）

```cpp
// L82-87 percounter_hscb_wait_rounded：
const uint64_t round = percounter_gm_read(cfg.control->hscb_round);
hscb_wait(slot, target * (round == 0 ? 1 : round));
//   run2 为新进程首轮：round=1（见 §5），期望 = target × 1

// L88-107 percounter_calendar_wait_threshold：HSCB 分支先查 slot != 0xFFFF 再 wait_rounded
// L115-127 percounter_calendar_add：HSCB 分支仅 hscb_arrive(slot_of_command(command))，
//   不写 SoC SRAM 字（"nothing writes the SoC SRAM word"）
// L319-332 percounter_calendar_poll_completion：HSCB 下 NOTIFY 非阻塞读不存在，直接 fail（run2 未触发）
// L394-412 wait_list 的 DEFER 分支：HSCB 下 slot 检查后 percounter_hscb_wait_rounded(slot, target & CALENDAR_COUNT_MASK)
```

## 5. supervisor.h 关键摘录（AICPU 侧）

```cpp
// L221-230 percounter_post_handshake_init（lane 释放前）：
//   "The HSCB notify counters never reset, so every round the slots serve
//    scales the armed expectations by the round count; the increment pairs
//    with the SoC SRAM reset above, ahead of the lane release."
if constexpr (PLATFORM_CALENDAR_HSCB_COUNTERS) {
    control->hscb_round += 1;            // run2（新进程首轮）→ round=1 → 期望×1
    cache_flush_range(&control->hscb_round, sizeof(control->hscb_round));
}
// L425-445 停滞扫描（未触发——run2 没有 stall scan 行输出）
```

注意：跨进程时 `hscb_round` 随 control 块归零，而 HSCB 硬件计数器残留——设计用随机段规避（`calendar_hscb_slot_block()`：`1 + random_device() % 126`，run2 段 45；run1 段 26）。**若硬件计数器实际跨进程复位（与注释假设相反），则残留假设的规避逻辑无意义；若不复位，段 45 曾被历史进程用过的概率仍非零**——可作为排除项核对。

## 6. add 命令的槽位包装（host 侧，calendar_image.h L836-905）

```cpp
calendar_counter_add_command(address, slot = HSCB_SLOT_MASK):
    add = a5_soc_sram_add_address(address);
    HSCB: return add == 0 ? 0 : hscb_command_with_slot(add, slot);
range_add_command(counter):
    return calendar_counter_add_command(counter.completion_notify_address, counter.completion_notify_slot);
```

即 add 命令与 wait 同槽包装（都带 `completion_notify_slot`）。**但 bind dump 不打印 add/order 表行**——"arrive 实际携带的槽位"没有直接证据，这是排查项 ①。

## 7. 挂起候选（按黄区判断排序，供蓝区排查）

1. **arrive 槽位/载荷与 wait 不匹配**：order/credit 表里的 add 命令是否全部带 slot 7200 且 `a5_soc_sram_add_address` 在 HSCB 下返回非 0？建议在 bind dump 补打 add 行（或 dump notify_slots_offset 表）。
2. **首行自等时序**：core 0（block0 AIC，t0 行 leader）等链阈值 54，54 个 arrive 需全部发出。SRAM 臂同构通过，但 HSCB 臂的 add 是否真的执行（hscb_arrive 是否被调、次数是否足）未证——若 leader 在自己 arrive 前进入 wait 且其余 53 个成员的 arrive 因任何原因未发，即死锁。可在 arrive 路径加 GM 侧计数（SRAM 镜像字仍可写，见 platform_config.h 注释"SRAM words still mirror every arrival"——但 calendar_add HSCB 分支明确不写镜像）。
3. **wait 载荷标志位 `(8 & 0x1F) << 17`**：若在 A6 上实际编码为"武装时清组"（WaitClr 语义），首轮等待可能在清组后等一个永不重新到达的计数；对照 12-02 探针的 WaitClr/Wait 载荷编码。
4. **`__wait_ast_scb(0, 1, PIPE_S)` / `HscbReqType(1)` 在 A6 的行为**。
5. **AICPU 完成观察链**：t5=434 后收尾核应把水位发布到 GM（009 语义）；run2 中 107 核已收尾而 supervisor 未完成——不能区分"core 0 挂→水位未到→supervisor 等"还是"水位通路本身也未实现/未触发"。
6. 段残留（§5 尾注）——概率低但可换固定段复测排除。

## 8. 复现命令与产物位置

- 冒烟（双臂，set -e，HSCB 先跑）：`bash /tmp/chain_smoke.sh`（内部：设备锁 /tmp/a6-device.lock、TASK_DEVICE=0、run_native L0 warmup=1 rounds=1，单作业 120s 超时）
- 日志：`/tmp/chain-smoke-hscb/console.log`、`rank0/host/host.*.log`、`rank0/ascend/debug/device-0/*.log`、`rank0/ascend/debug/plog/*.log`
- run1（error 6 证据）已被 run2 覆盖（同名目录），error 6 行已在 §1 留档；如需原始 run1 日志可重放（去掉 state.h 门控重编即复现）。
- 绑定细节：plog 中 `soName=simpler_inner_b28401fc1e214620_0.so, funcName=simpler_aicpu_exec, argsSize=6848, aicpuKernelType=TS_AICPU_KERNEL_AICPU(2)`
12 月 3 日晚间回执已归档。本轮黄区待执行项为 **0**。沿用 barm 的 `7606d6b1d`、现场两个未提交改动和已有构建产物。环境补丁已收到，现场继续使用原环境。正式 A/B 等待两个独立问题解决。[晚间原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/9f7c2dd3e5dd7974dddd332e209dbdee36619216/docs/zh-cn/a6-calendar/README.md#最新回填区)

| 项目 | 当前结果 | 下次有现成资料时的回填位置 |
| --- | --- | --- |
| A · SRAM 完成计数加对端提醒 | 读开写关已验证；AIV 向现用对端窗口标量写会触发核异常。保留 A0，正式 A 的时延留空 | 若蓝区找到受支持的 AIV 写端点，在这里填写来源与访问方向 |
| B · barm `host_build_graph_hscb` | 排除 peer 行后，首次的 `error 6` 消失。第二次运行有 107/108 个 worker 获得退场确认，worker 0 未释放，整轮未通过 | 若能取到既有材料，在这里填第二轮最早的 supervisor 结果、末端水位及对应的初始化/等待/收尾函数片段。原始包和完整日志留在现场 |

<a id="yellow-next"></a>

## 本轮处置

- 现场的两处改动保留在原树。旧版 runner 配套的六段链清单使用其原生数字格式；010 的 runner 会把 `on_return` 写进 callable 的同步返回声明，010 须配套该版本生成的包。HSCB 构建单独关闭 peer hints，SRAM 读开写关仍沿用原配置。
- 六段链 bundle、runner、两臂库和设备识别程序都已准备好。SRAM 的六路正确性来自 `run_full_wave`；本次 native-runner 冒烟因前一作业失败尚未执行。现场可直接保留两个结果各自的状态。
- 蓝区下一步对照 worker 0 最后走到的等待分支、终点 434 的发布及退出 ACK。优先用已有日志和同次构建的源码定位；现阶段没有新的上卡命令或下载包。[源码核对与版本边界](comparison.md#barm-hbg-evening)

## 已验证的现场版本

| 项目 | 结果与用途 |
| --- | --- |
| 1C1V 排表 | 蓝区 `56c594e3b` 在现场对应 `227d1c501`。满波 MIX 掩码 3、Vector 掩码 2；带提醒的 SPMD 边数 4 → 3，等待行数 163 → 109。CntNotify 绑定 2 槽，六段链累计 target 为 54、162、216、324、326、434 |
| A0 · 读开写关 | `diag5` 关闭读、写，`diag6` 打开核侧 IPC0 读、保持对端写关闭。两组 L0 都是 1 次预热、1 次正式，六路输出及 padding 均通过。保留 `diag6` 为现场功能基线 |
| A · SRAM DONE + 对端寄存器提醒 | `diag1`、`diag7` 启用 AIV 向对端窗口的标量写时均出现 `EZ9999`，随后看门狗超时并需要复位。本轮结束这条写法的验证，A 组性能栏留空。核侧 IPC0 读、AICPU 绑定和 Host 规划沿用现场已验版本 |
| B · HSCB | 009 的 Record/WaitSpr 已过板，六段链 AICore L0 均值 14.375 µs。现场 barm 的 HBG 版本见晚间回执；14.375 µs 归给 009 |

AICPU 能读目标窗口和 AIC 能读自己的 IPC0，分别覆盖两个读端。HAL 给出的是指定目标进程的虚拟地址，本仓对寄存器窗指定 CP1。现有资料与实测支持“该 AIV 标量写路径在此环境不可用”；其他物理接口的能力仍需平台依据。HSCB 的核间通知已有实测。后续发送接口的确认与改动归蓝区。[HAL 地址约定](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h) · [数据与对照范围](comparison.md#field-barm)

## 复用环境与补丁

- **现场工作目录。** 继续使用 barm 现有 checkout、CANN 9.3.0（1022）和已激活的 Simpler Python 3.11 环境。Python 包和本地 `_task_interface` 从 barm 取，解释器可以沿用已验证的 venv。现场已用 `build/pybind` 构建绑定。
- **已有产物。** 现场 CntNotify 在 `build/lib/a6/onboard/host_build_graph`，barm 的 `--calendar-hscb` 产物目录名是 `host_build_graph-hscb`。工具可以直接接收包含三个 runtime 文件的目录；沿用原 runner 接受的 runtime 名，在本次输出目录临时对应到原库，原库继续留在现场构建位置。
- **环境修复。** 更新交接记录时，绑定按参与编译的源码检查；六段链按原清单中的后端、runtime 源码、PTO pin 和四个库文件校验，保留原构建提交。后续确有库代码变动时，普通 A6 CntNotify 构建成功会写清单。运行时只读清单。蓝区使用已有 Python 3.11 绑定做过改前、改后对照，原绑定、四个库和原清单均逐文件核验一致。
- **交付。** 环境工具补丁文件为 `a6-env-reuse-3fd0f98d5.patch`，对应蓝区 `3fd0f98d5`。已对上次交付基线 `56c594e3b` 试应用并逐文件核对；`7606d6b1d` 是黄区本地提交。补丁可留到下次需要更新工具时再用。后续上卡沿用现场持有 `/tmp/a6-device.lock` 的入口。[工具补丁](https://github.com/HaoZhang1024/simpler-a6/commit/3fd0f98d5ba8fa82665623666c76cd018d1907d3.patch)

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
