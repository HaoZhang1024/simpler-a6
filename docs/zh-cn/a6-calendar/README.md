# A6 日历调度 · 黄区交接

## 最新回填区
对应蓝区 12-03 提交 `56c594e3b`（"Fix: plan peer hints for A6 topology and verify calendar comparisons"，黄区以 patch 文件接收，cherry-pick 为 `227d1c501`）。本文目标：说清黄区 barm 树当前长什么样、黄区自己改了什么、A 臂还差什么，以及**蓝区下次推什么、怎么推才能直接可用**。

## 1. TL;DR

- 蓝区的掩码修复（`full_cluster_mask`/`vector_lane_mask`）已在黄区树实装并验证：A6 规划正确（peer_spmd_edges 4→3、wait_rows 163→109），链 target 54/162/216/324/326/434 与 009 一致。
- A 臂六段链在"读开写关"状态下 **L0 全部 verified**（六段输出+padding 校验通过）。
- 二分定论：**A6 上 AIV 用标量原子写对端 `DATA_MAIN_BASE` 窗口 → aicore 异常（EZ9999）+ 21s 看门狗挂死 + 整卡强制复位**；仅关这一处写 → 全过。读侧（AICPU bind 读对端窗口、核侧 `read_reg(DATA_MAIN_BASE)`）全部正常。
- 这正是蓝区 comparison.md 自述的缺口："AIV 作为写方时，另一核可读的端点、允许的写法和实际读回值"。**请下次提交直接带答案或带修复（§4-§5）。**
- B 线正式配对（`hscb_pair.py run`）的 route_checks 要求 SRAM 臂 L2 有真实对端接收事件，**同样被写路径阻塞**；黄区先做基础设施（bundle/runner/双臂库），写机制一到位即可跑正式配对。

## 2. barm 树现状（基于蓝区分支 `a6-calendar-hscb-port`）

提交栈（线性，工作树干净，库已按 HEAD 重编）：

| 提交        | 内容                                                         |
| ----------- | ------------------------------------------------------------ |
| `d242b1b65` | 蓝区分支基线（黄区同步点）                                   |
| `ec7cd764a` | WIP 合并：oahisil 的 HSCB 日历实现（`hscb_sync.h` 等 13 文件）+ 黄区 A 臂 A6 适配 |
| `227d1c501` | 蓝区 `56c594e3b` cherry-pick（掩码修复 + hscb_pair/peer_ipc0/runner 更新 + 009 数据回填） |
| `7606d6b1d` | AARM_interim_read_on_write_off_verified：读开/写关验证态（L0 verified_outputs=6） |

相对 `d242b1b65` 全量差异：24 文件 +1040/−167（含 HSCB 实现、A 臂适配、六段链 production 烤制脚本、swa native runner、hscb_pair.py）。

## 3. 黄区自行改动清单（相对蓝区原分支）

**A 臂 A6 适配（设备侧）**：

- `host/state.h`：`enable_peer_hints` 从 a5 扩到 a5||a6
- `aicpu/supervisor.h`：删除 A6 拒绝非空 peer 端点表的早退（A6 可绑定 peer endpoints）
- `calendar_loop.h percounter_read_dmb_sample()`：A6 走 `read_reg(RegId::DATA_MAIN_BASE)`（A5 内联 asm 的 SPR 等价读）
- 三处 `__DAV_CUBE__` 守卫解锁（A6 1C+1V 拓扑下 vector lane 代码进构建）
- `percounter_write_peer_dmb()` / `percounter_send_prepared_fanout()` 的 MTE3 路径排除 A6（A5 多播宽度 32/64/96 硬编码 + MTE3 写法未验证）
- 两处 peer_endpoints 空检查错误码 INVALID_ARGUMENTS → UNSUPPORTED_SHAPE

**当前 V3 验证态（读开写关）**：

- 读：ON（`read_reg(DATA_MAIN_BASE)`，diag6 实证不崩）
- `percounter_write_peer_dmb()`：A6 早退不写（**唯一阻塞点，等蓝区写机制**）
- `percounter_send_prepared_fanout()`：A6 早退 `return true`（当前排表 peer_single/peer_dual=0，本就不走此路径）

**诊断**：`calendar_image.h` 非 HSCB 分支的 bind dump（task 链 slot/target/defer + wait target 明细），用于核对规划记账。

**蓝区掩码修复的实测效果**：A6 = 54 blockdim ×（1C+1V）→ 掩码 3U/2U（A5 的 7U/6U 行为不变）；旧 `==7U` 在 A6 永不成立（mix handoff 原为死路径），修复后规划 peer_spmd_edges 4→3、peer_spmd_wait_rows 163→109，CntNotify bind slots=2，链 target 与 009 完全一致。

## 4. 二分定论（同一二进制，L0 warmup=1 rounds=1，六段链 54C+54V）

| 实验                  | IPC0 读  | 对端写        | 结果                          |
| --------------------- | -------- | ------------- | ----------------------------- |
| diag1                 | read_reg | 标量原子写 ON | **崩**：EZ9999 aicore 异常    |
| diag5                 | return 0 | OFF           | verified 6/6                  |
| diag6（=`7606d6b1d`） | read_reg | OFF           | verified 6/6                  |
| diag7                 | read_reg | 标量原子写 ON | **崩**，签名与 diag1 完全一致 |

崩溃签名（diag7=diag1）：core 0；pc start `0x12005c60022c`，current `0x12005c6448e0`（diag1 为 `0x12005c646474`）；su error info `0x1c0000001efe0000,0x4500040086020002,0xc880000040e`；mte error info `0x6b051a660025bf9b`；21s 看门狗 + `SCHEDULER_TIMEOUT`（shared scheduler header not read）→ 507018 → 507015 强制复位整卡。日志：`/tmp/aarm-diag7/host-logs/host.639597.log`（diag1 在 `/tmp/aarm-diag1/`）。

关键事实：

1. 写地址 = `get_reg_ptr(对端核 core_reg_base, RegId::DATA_MAIN_BASE)`（拓扑推导，非 A5 硬编码）；AICPU bind 阶段 `reg_load_acquire` 读该窗口正常 → **地址可读**。
2. 写指令 = `__atomic_store_n(__gm__ uint32_t*, token, __ATOMIC_RELEASE)`（最保守标量写，MTE3 已排除）。
3. 写开关只改这一处，其余二进制一致 → 崩因锁定在"AIV 写对端窗口"本身。

**给蓝区的精确问题**：A6 核→核方向，AIV 作为写方：(1) 对端可读的端点是什么（对端 DATA_MAIN_BASE/IPC0？IPC4？还是必须经 CP1 中转）；(2) 允许的写法（标量 GM 写？MTE3？专用 `__st_hscb`/IPC 指令？）；(3) 读侧对应寄存器与实际读回值是什么。

## 5. 对蓝区下次提交的要求（确保推过来即可用、避免挂死）

1. **写机制修复**：请直接改 `calendar_loop.h percounter_write_peer_dmb()` 的 A6 分支（当前早退处，7606d6b1d 基线），给出正确端点+写法；读侧与规划侧已验证，**请勿动**。若 A6 确认不支持核→核直写，请明确说明，黄区保持写关闭（此时 A 臂语义 = A0 对照，功能已 verified）。
2. **切勿在脚本/默认配置打开 A6 写路径**：现状下打开即触发上述 aicore 异常 + 21s 看门狗 + 整卡强制复位（设备毒化，影响同卡一切任务）。黄区侧运行一律走 barm 树 + 设备锁（`/tmp/a6-device.lock`）；蓝区脚本若要在这台卡上跑，请遵守同一约定。
3. **每次提交后需重编 python 绑定**（`.so` 内嵌 commit 戳，`source_python --require-binding` 严格校验）：
   `cd build/pybind && cmake . && cmake --build . --target _task_interface`
   否则报 `_task_interface ... must be rebuilt at <commit>`（黄区已踩过）。
4. 运行清单（黄区验证可用）：构建 `python simpler_setup/build_runtimes.py --platforms a6 --runtime host_build_graph`（HSCB 臂加 `--calendar-hscb`，产物在 `build/lib/a6/onboard/host_build_graph-hscb`）；六段链运行走 `tests/support/a6_calendar/run_full_wave.py`（先 `r._seal_runtime("cntnotify")` 刷 manifest，否则 `a6-runtime.json` 校验失败——黄区已踩过）。
5. **交付通道**：box 无 GitHub 凭据（12-03 `git fetch` 直连失败），请继续以 patch 文件给（`git format-patch` 或 `git diff` 均可），黄区 cherry-pick。
6. **验收标准**：在 `7606d6b1d` 基础上仅回开 `percounter_write_peer_dmb`（标量路径）→ L0 verified 且 L2 的 t3→t4 出现真实对端收发事件（`ordered_ready_pairs > 0`）。diag7 即现成失败用例。

## 6. B 线现状与计划（黄区推进中）

- 蓝区 `56c594e3b` 已提供配对测量框架：`hscb_pair.py run`（--runner/--bundle/--sram/--hscb/--hscb-runtime）+ `swa/runner.cpp` 的 `--runtime=host_build_graph_hscb/percounter_hscb` 支持；作业序列 [(L2,sram),(L2,hscb),(L0,sram),(L0,hscb),(L0,hscb),(L0,sram)]，L2 3 轮 / L0 1+5 轮。
- **依赖说明**：`hscb_pair` 在第 2 个作业前检查 SRAM 臂路由——`cntnotify_bind`、`ordered_peer_receive`（t3→t4 真实对端接收）、`sram_events_complete`——任一不满足即 `routes_unverified` 中止。**前两项中的对端接收依赖 A 臂写路径**，故正式配对在写机制修复后进行；这是设计使然（A/B 须在同边看到真实收发才能归因收益）。
- 黄区先完成：六段链 analytical bundle 烤制（case=full_wave_mix_chain、434 executions、含 padding 的 reference）、native runner 构建、双臂库在 `7606d6b1d` 基线重编（sram 臂已完成、hscb 臂进行中）。写机制到位后当天可出正式配对表。
- diamond + `peer_ipc0.py`（任务 4）排在正式配对之后。

## 7. 环境备注

- 黄区主战场：`/npu/machine/z00880344/a6-swa-port/src/simpler-a6-barm`（`$B`）；干净基线仓 `/npu/machine/z00880344/a6-swa-port/src/simpler-a6` 在 `d242b1b65` 带本地构建配置改动。
- 构建/运行环境：`ASCEND_HOME_PATH=/npu/cann/1022/cann-9.3.0` + `set_env.sh`；python 绑定需 3.11（`$R/.venv/bin/python`）。
- 保留证据：`/tmp/ab-dmb-diag21/`（162=54+108 链累积实证）、`/tmp/aarm-diag1|5|6|7/`（二分矩阵）、`agg006.json`（B 臂回执数据）；`/tmp/aarm-diag*` 与 `bluezone-fix.patch` 均为 12-03 当天产物
黄区本轮只需补 A6 **AIV → 后继 AIC** 的通知端点资料。优先复用已有双核记录或实际使用该路径的日历 L2。请在此填写：设备和版本、发送核、目标核、写端接口或厂商说明、接收指令、初值/发送值/实读值。如任务先发布 DONE，一并贴接收后观察到的计数。现有资料仅覆盖 CP1 写 IPC0 时，注明“写方为 CP1”即可。

<a id="yellow-next"></a>

## 12 月 3 日 · 六段链已测，正式对照还缺 A 组

| 对照 | 已有证据 | 当前安排 |
| --- | --- | --- |
| A0 · CntNotify SRAM | 本仓在 A6 上跑通 54C+54V 六段链和 SWA；A6 构建关闭对端提醒 | 沿用已有结果 |
| A · SRAM 加对端寄存器提醒 | 1C1V 选边在蓝区 CPU 验证。硬件资料已验证 CP1 写 IPC0，尚缺 AIV 向后继核写提醒的 A6 端点及实读记录 | 黄区补现成资料；蓝区负责端点绑定、发送/接收实现及单边验证。正式 L0 待此路径打通后再测 |
| B · HSCB Record / WaitSpr | 009 的 `df670bf05` 已在 A6 通过六段链，L0、L2 各 10 轮。每轮 434 个成员，整链 AICore L0 均值 14.375 µs | 直接引用 009；基础探针、六段链正确性、五处间隔和本版性能已归档 |

008 的 GM 镜像加 HSCB 软件等待与 009 的 WaitSpr 对照已回答这两种实现在 A6 上各跑多久。008 的另一组是普通 GM；A5 的 CntNotify+DMB 数字来自另一款芯片。正式问题仍是同一张 A6 上的 A 对 B。[已测数字与版本](comparison.md#field-009) · [009 板端原表](https://github.com/mihudaner/simpler-a6/blob/0dc76cbb6c9c73ebfc6d503f32be3079e5795fe8/tests/fdwic/a6_dsv41_scheduler/results/009-calendar-hscb-waitspr/readme.md)

### 复用已有记录

本仓新增的离线入口可直接读一份归档六段链 L2。使用原始 `chip_swimlane_records.json`，结果写进新的输出目录。已归档的 009 十轮数据直接用原表；只有需要对具体轮作核对时才执行。

```bash
python3 tests/support/a6_calendar/hscb_pair.py inspect "$CHAIN_L2_JSON" --output "$OUT"
```

结果里 `runtime` 是原始 L2 的 runtime 名；`t4_waits` 是实际收到的组号和累计阈值。009 的 t3 贡献 108 次，t4 等待同组累计 324 次。A 组看 `t3_t4_peer` 的来源核、目标核、token 和 DONE 复查。历史 percounter 记录使用 `percounter_task_events`，本仓 HBG 使用 `calendar_task_events`。旧格式缺少平台字段时用原批次设备记录确认来源。

### 基线就绪后的同卡配对

A 组接通后，蓝区提供经验证的 A6 镜像及匹配的 runner 和 callable。现场 009 使用 `percounter_hscb`；迁入 HBG 后的入口名为 `host_build_graph_hscb`，两者应各自配套使用经过验证的 ABI。本仓默认构建提供 CntNotify。以下命令用于已经备齐 A、B 产物的新对照。

```bash
python3 tests/support/a6_calendar/hscb_pair.py run \
  --identify "$IDENTIFY" --runner "$RUNNER" --bundle "$CHAIN_BUNDLE" \
  --sram "$SRAM_LIBRARIES" --hscb "$HSCB_LIBRARIES" --hscb-runtime "$HSCB_RUNTIME" --output "$OUT"
```

脚本先跑 A 的三轮 L2，核对 CntNotify 绑定、t3 的完成上报及后继对通知值的复查。A 组证据不足即写 `routes_unverified` 或 `missing_l2` 并结束。通过后才检查 B 的 HSCB 等待和排表；均通过才采正式 L0。报告保存在 `$OUT/feedback.json`。HSCB 等待事件可证明后继走了这条通路；区分 008 的镜像写和 009 的纯硬件等待，还要核对具体构建版本。

### diamond 的用途

diamond 是 AIC → 两个并行 AIV → AIC 的四任务菱形图。已有 diamond 原始 L2 可以用 `peer_ipc0.py inspect` 查实际收发，不占卡；结果只代表该图及该版本。六段链正式对照使用六段链自己的事件。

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

本仓默认日历使用 CntNotify。12 月 3 日的 009 六段链复测与跨轮探针已归入[性能对比](comparison.md#field-009)。

### 工具环境记录

- 旧流程曾遇到外部 GM 源码拉取 404，以及 editable 安装把构建产物写进别的 checkout。现场已移除外来 Host 产物并保留同源缓存；后续使用本仓源码、`.venv` 和 `build/`。
- 在本次补跑版本上，黄区两度需要手工放好 PTO-ISA。一次 NFS 高负载使 `git status --porcelain` 超过 30 秒，旧逻辑重新获取依赖；低负载时同一 checkout 在 4.3 秒完成检查。蓝区已补上“状态检查超时”的处理，先退避重试，仍超时就保留现有 checkout 并报告失败。
- 从 `52dad1f2a` 更新到 `26cd74733` 时，原生 Python 扩展因编译版本不一致被拦截。现场在本项目 venv 重建扩展后通过。

## 蓝区接入顺序

1. A 组在蓝区已验证 54 组的满波 V→MIX 通知选边。剩余工作是按平台合同接到目标核、在同一条边上核对完成上报和接收值。
2. B 组采用实测 009 为参照。移入本分支时须同时对齐 callable 的同步返回声明、Host 的槽分组、核侧 Record/WaitSpr 和 AICPU 的收尾水位，再复用板端验证。已有黄区 009 镜像与本仓默认镜像分别记录版本。
3. 六段链的正式 A/B 成立后再扩到 SWA，用 645 次成员执行和 25 份参考输出核对功能。

## 需要新对照时的入口

在本仓加载现场 CANN 9.3.0 和项目自己的 `.venv`。源码和运行包均由本仓及 `pto_isa.pin` 固定的 PTO-ISA 构建。下面是未来需要同版本 GM 与 CntNotify 对照时的命令，使用新的批次目录。

```bash
source /usr/local/Ascend/cann-9.3.0/set_env.sh
source .venv/bin/activate
export BATCH="$PWD/build/yellow-$(date +%Y%m%d-%H%M%S)"
python tests/support/a6_calendar/yellow.py prepare "$BATCH" --compare-gm
python tests/support/a6_calendar/yellow.py run "$BATCH" --device "${TASK_DEVICE:?填写分配的逻辑卡号}"
```

`--compare-gm` 选择普通设备读，`--compare-gm gm-atomic` 选择原子加零。省略选项使用默认 CntNotify。结果写入 `$BATCH/feedback.json`。跨提交继续未完成批次时，用新目录及 `--resume-from "$OLD_BATCH"` 导入经校验的独立记录。新回填贴在[页首](#最新回填区)即可。
