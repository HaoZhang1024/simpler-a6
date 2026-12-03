# A6 日历调度 · 黄区交接

## 最新回填区
对应蓝区 12-03 提交 `56c594e3b`（黄区以 patch 文件接收，cherry-pick 为 `227d1c501`）。本文说清：黄区 barm 树现状、黄区全部改动、A/B 两臂各自还差什么、**蓝区下次推什么才能直接用**。

## 1. TL;DR

- 蓝区掩码修复已实装并验证：A6 规划正确（peer_spmd_edges 4→3、wait_rows 163→109），链 target 54/162/216/324/326/434 与 009 一致。
- **A 臂**：读开写关 L0 全 verified；二分定论——AIV 标量原子写对端 `DATA_MAIN_BASE` 窗口 → EZ9999 aicore 异常 + 21s 看门狗 + 整卡强制复位。端点/写法问题在蓝区（§4）。
- **B 臂（HBG-hscb，barm 首跑）**：首跑即败（lane error 6）已由黄区定位并修复——**根因是蓝区掩码修复激活了 A6 peer SPMD 行，而 HSCB 臂不支持 peer 提醒**（`state.h` 的 `enable_peer_hints` 只按平台门控）；黄区加了计数器模式门控后，初始化/规划/107/108 核全部正常，**仅剩 core 0（首行 lane）挂在永不满足的 HSCB 等待上**——属 HSCB 多轮协议实现问题，请蓝区/oahisil 侧修复（§5）。
- 正式配对（`hscb_pair.py run`）前置条件现有两个：A 臂写机制 + B 臂 core-0 挂起。黄区已完成配对全部基础设施，任一修复到位当天出表。

## 2. barm 树现状（基于蓝区分支 `a6-calendar-hscb-port`）

提交栈（线性）：

| 提交        | 内容                                                         |
| ----------- | ------------------------------------------------------------ |
| `d242b1b65` | 蓝区分支基线                                                 |
| `ec7cd764a` | WIP 合并：oahisil HSCB 日历实现（`hscb_sync.h` 等 13 文件）+ 黄区 A 臂 A6 适配 |
| `227d1c501` | 蓝区 `56c594e3b` cherry-pick（掩码修复 + hscb_pair/peer_ipc0/runner + 009 回填） |
| `7606d6b1d` | AARM_interim_read_on_write_off_verified（读开/写关，L0 verified_outputs=6） |

**工作树 2 个未提交改动（均为黄区 12-03 晚间新增，蓝区下次提交请一并收录或告知正解）**：

1. `tests/fdwic/dsv41_scheduler/production/full_wave_mix_chain.py` L98：kernels.txt 模板去掉两处 ` on_return`——native-runner 的 `--assemble-orchestration` 数值解析器拒收该 token（报 "Incomplete native input manifest"）。
2. `src/a5/runtime/host_build_graph/host/state.h`：`enable_peer_hints` 增加 `!PLATFORM_CALENDAR_HSCB_COUNTERS` 门控（+`platform_config.h` include）。SRAM 构建下该常量为 false，行为不变（SRAM 臂无需重编）；HSCB 构建下不再排 peer 行。详见 §5。

## 3. 黄区改动清单（相对蓝区原分支 `d242b1b65`）

**A 臂 A6 适配（设备侧，已在提交栈内）**：`state.h` enable_peer_hints 扩 a6（现叠加 §2-2 门控）；`supervisor.h` 删 A6 拒绝 peer 端点早退；`read_dmb_sample` A6 走 `read_reg(RegId::DATA_MAIN_BASE)`；三处 `__DAV_CUBE__` 守卫解锁；`write_peer_dmb`/`send_prepared_fanout` MTE3 路径排除 A6；两处空端点错误码→UNSUPPORTED_SHAPE；当前 V3 验证态 = 读 ON / 写 OFF（`write_peer_dmb` A6 早退）/ fanout OFF。

**诊断**：`calendar_image.h` 非 HSCB 分支 bind dump（slot/target/defer + wait 明细）。

**B 线基础设施（12-03 晚，含 §2 两个未提交修复）**：native-runner 重编（旧 15:45 二进制不含蓝区 hscb runtime 选项）；`cnt_probe` 编出 `cntnotify_probe`（`--identify` 工具）；`build/lib/a6/onboard/host_build_graph_hscb → host_build_graph-hscb` 符号链接（构建产物连字符、runner/`image_hashes` 按下划线找目录——**建议蓝区统一命名**）；六段链 analytical bundle 烤制（§7）；冒烟脚本 `/tmp/chain_smoke.{py,sh}`。

## 4. A 臂二分定论（同一二进制，L0 warmup=1 rounds=1，六段链 54C+54V）

| 实验                  | IPC0 读  | 对端写        | 结果                          |
| --------------------- | -------- | ------------- | ----------------------------- |
| diag1                 | read_reg | 标量原子写 ON | **崩**：EZ9999 aicore 异常    |
| diag5                 | return 0 | OFF           | verified 6/6                  |
| diag6（=`7606d6b1d`） | read_reg | OFF           | verified 6/6                  |
| diag7                 | read_reg | 标量原子写 ON | **崩**，签名与 diag1 完全一致 |

崩溃签名：core 0；pc start `0x12005c60022c`，current `0x12005c6448e0`；su error info `0x1c0000001efe0000,0x4500040086020002,0xc880000040e`；mte `0x6b051a660025bf9b`；21s 看门狗 + SCHEDULER_TIMEOUT → 507018 → 507015 强制复位整卡。日志 `/tmp/aarm-diag7/host-logs/host.639597.log`。

关键事实：写地址 = `get_reg_ptr(对端核 core_reg_base, RegId::DATA_MAIN_BASE)`（拓扑推导；AICPU bind 时 `reg_load_acquire` 读该窗口正常 → 地址可读）；写指令 = `__atomic_store_n(__gm__ uint32_t*, token, __ATOMIC_RELEASE)`（最保守标量写）。

**给蓝区的精确问题**（与 comparison.md 自述缺口一致）：A6 核→核方向，AIV 作为写方——(1) 对端可读端点是什么（对端 DATA_MAIN_BASE/IPC0？IPC4？还是必须 CP1 中转）；(2) 允许的写法（标量 GM 写？MTE3？专用指令？）；(3) 读侧对应寄存器与实际读回值。

## 5. B 臂（HBG-hscb）barm 首跑定位（12-03 19:19–19:40）

背景：009 的 14.375 µs 数据来自 mihudaner 仓的 `percounter_hscb`（另一 ABI）；barm 的 HBG 化组合（`host_build_graph_hscb`）此前**从未上板**。

**首跑（19:19，peer-gate 修复前）**：立即失败——507018/E39999，supervisor 报 `lane reported error 6 (INVALID_ARGUMENTS); task=0 detail=0`，0/1 sinks。bind 结构正确（全任务共用 slot=4160=segment 26 raw 0，cmd bits 48..63 编码；链 target 与 SRAM 臂一致）。

**定位**：`percounter_fail(result, task_id=-1, detail=0)` + supervisor 按 task_id/detail 原样打印 → 失败点必为 task_id=0 的校验站点。对照 12-03 上午 $R 树 HSCB 库（10:09，掩码修复前）六段链 6 runs 数值全过——差异即**掩码修复**：旧 `active_mask==7U` 在 A6 永不匹配 → peer SPMD 行从不进图；修复后 edges=3/rows=109 的 peer 行排进 HSCB 臂镜像，而 HSCB 设计用硬件 Record/WaitSpr 替代 peer 提醒，lane 校验拒绝 → error 6。`state.h:194` 的 `enable_peer_hints` 只按平台门控是根因。

**修复（黄区已做，§2-2）**：`enable_peer_hints` 叠加 `!PLATFORM_CALENDAR_HSCB_COUNTERS`。重编后二跑（19:40）：error 6 消失；supervisor HSCB 握手过（`topology 54 clusters x 1 AIV`）；slot 自动换段 7200（segment 45，跨进程残留规避生效）；**107/108 核正常收尾，仅 core 0（首行 lane）未退出** → `AICore retirement: core 0 not released`，rc=-1，~10s 后 aicpu 异常。

**剩余问题（请蓝区/oahisil 接）**：core 0 首行 lane 挂在永不满足的 HSCB 等待上——HSCB 多轮/首等协议实现问题（候选：首行等待在无人 Record 前武装、`hscb_round` 初值边界、leader 自等 target 口径），非黄区适配层。证据：`/tmp/chain-smoke-hscb/`（两轮 console.log、host log、plog 均在）。已知 12-03 上午记录的"跨进程窗口残留 + hscb_round 重置失配"属同族。

## 6. 对蓝区下次提交的要求（确保推过来即可用、避免挂死）

1. **A 臂写机制**：改 `calendar_loop.h percounter_write_peer_dmb()` 的 A6 分支（当前早退处，基线 `7606d6b1d`）；读侧/规划侧已验证请勿动。若 A6 不支持核→核直写请明说，黄区保持写关（A 臂=A0 语义，功能已 verified）。
2. **B 臂 core-0 挂起**：HSCB 实现侧修复（§5）；若已有修好的 HBG-hscb 版本请直接推。
3. **安全红线**：现状下打开 A6 peer 写 = 21s 看门狗挂死 + 整卡强制复位；HSCB 臂未修前跑六段链 = ~10s aicpu 异常 + 强制复位。**任何脚本/默认配置都不要打开这两条路径**；已验证安全的只有 SRAM 臂读开写关形态。设备锁约定 `/tmp/a6-device.lock`。
4. 每次提交后重编 python 绑定：`cd build/pybind && cmake . && cmake --build . --target _task_interface`（`.so` 内嵌 commit 戳校验，不重编报 "must be rebuilt"）。
5. 交付通道：box 无 GitHub 凭据（12-03 fetch 直连失败），请继续 patch 文件（`git format-patch`/`git diff` 均可）。
6. 验收标准：A 臂 = 仅回开 `write_peer_dmb` 标量路径 → L0 verified 且 L2 t3→t4 出现真实对端收发（`ordered_ready_pairs > 0`），diag7 为现成失败用例；B 臂 = 六段链 L0 108/108 核收尾 + 数值全过（含跨进程复跑）。

## 7. B 线进展与正式配对前置

已就绪：native-runner（含 hscb 选项）✓；cntnotify_probe ✓；六段链 bundle `/tmp/chain-bundle-a6` ✓（case=full_wave_mix_chain、a6、host_build_graph、434 executions、analytical、六段 padding reference 尺寸核对全对）；SRAM 臂库（`7606d6b1d`）✓；HSCB 臂库（同基线+peer-gate）✓；下划线链接 ✓。

冒烟结果：HSCB 臂两轮见 §5；**SRAM 臂冒烟未跑**（冒烟脚本 set -e，被 HSCB 失败中断）——下一步补，顺带用 native-runner 路径验证 bundle（此前 SRAM 臂 verified 均走 run_full_wave 路径）。

正式配对（`hscb_pair.py run --identify build/cnt-probe/cntnotify_probe --runner build/hscb-runner/native-runner --bundle /tmp/chain-bundle-a6 --sram build/lib/a6/onboard --hscb build/lib/a6/onboard --hscb-runtime host_build_graph_hscb`）前置：§6-1 + §6-2。流程已核对：jobs [(L2,sram),(L2,hscb),(L0,sram),(L0,hscb),(L0,hscb),(L0,sram)]；job2 前查 SRAM 臂路由（cntnotify_bind、ordered_peer_receive、events_complete——**前一项即依赖 A 臂写**）；job3 前查 HSCB 臂路由（same_layout、events_complete、t4_wait）。L2 3 轮 / L0 1+5 轮，单作业 120s 超时。任务 4（diamond + peer_ipc0）排配对之后。

## 8. 环境备注

- 黄区主战场 `$B=/npu/machine/z00880344/a6-swa-port/src/simpler-a6-barm`；设备 Ascend960DT_966B7（54C+54V，`cntnotify_probe 0 --identify` 实测）。
- 构建/运行：`ASCEND_HOME_PATH=/npu/cann/1022/cann-9.3.0` + `set_env.sh`；绑定构建树 `build/pybind`；HSCB 臂 `build_runtimes.py --platforms a6 --runtime host_build_graph --calendar-hscb`。
- 保留证据：`/tmp/aarm-diag1|5|6|7`（A 臂二分）、`/tmp/chain-smoke-hscb`（B 臂两轮）、`/tmp/chain-bundle-a6`（bundle）、`/tmp/chain_smoke.{py,sh}`、`/tmp/bake_fix.py`、`/tmp/hscb_peer_gate.py`、`/tmp/aarm_run.sh`、`/tmp/bluezone-fix.patch`；`/tmp/ab-dmb-diag21`（162 证据）与 `agg006.json`（B 臂回执数据）保留。

## 9. 附记：蓝区 19:52 推送已收到（评估，20:0x fetch 成功）

`calendar-cntnotify` 分支 `56c594e3b..860db411d`，3 个提交：`5323c6281`（README）、`3fd0f98d5`（工具链复用修复 = a6-env-reuse 补丁：绑定按源码版本校验替代 commit 戳、六段链按清单校验保留原构建提交、runtime 目录名临时映射）、`860db411d`（归档 barm 基线）。**`src/` 零改动，不影响 A/B 设备行为。**

- **A**：蓝区已把 diag1/diag7 归档为负例（"该 AIV 标量写路径在此环境不可用"），A 组性能栏留空，diag6 记为 barm 官方 A0 功能结果；发送接口确认挂蓝区（"待蓝区提供"）。与我方 §4 结论一致——A 保持 `7606d6b1d` 读开写关，无新东西可跑。
- **B**：无任何 HSCB 改动；其文档只记录了 diag1/5/6/7 读写矩阵，**未包含我方 19:19-19:40 的 B 臂首跑定位**（peer-gate 修复 + core-0 挂起，见 §5）——该部分仍待转达，B 依旧跑不通。
- 现场处置：按其指示"补丁可留到下次需要更新工具时再用"，**不应用**工具补丁；保持 `7606d6b1d` + 2 个未提交改动（§2）不变；后续上卡沿用 `/tmp/a6-device.lock`。
- 远端变化：`a6-calendar-hscb-port` 已从远端移除，`calendar-cntnotify`（tip `860db411d`）为正典分支，后续同步以它为准；fetch 当前可用（仓库开放窗口）
12 月 3 日 barm 回填已归档。黄区本轮待执行项为 **0**。现场保留已验证的 `7606d6b1d`（IPC0 读开、对端写关）、现有 Python 3.11 环境、runner、bundle、runtime 库和清单。正式配对等待蓝区确认受支持的 AIV 发送接口。[本批原文](https://github.com/HaoZhang1024/simpler-a6/blob/5323c6281ba0d99bb405bfc20fcfade4769e7018/docs/zh-cn/a6-calendar/README.md#最新回填区)

| 下一次有新证据时填写 | 结果 |
| --- | --- |
| 蓝区从平台资料确认的 A6 发送方、接收端点、访问方向和版本 | 待蓝区提供 |
| 蓝区提供对应实现后，单条边的发送值、后继实读值及 DONE 复查 | 待接口明确后安排 |

<a id="yellow-next"></a>

## 已验证的现场版本

| 项目 | 结果与用途 |
| --- | --- |
| 1C1V 排表 | 蓝区 `56c594e3b` 在现场对应 `227d1c501`。满波 MIX 掩码 3、Vector 掩码 2；带提醒的 SPMD 边数 4 → 3，等待行数 163 → 109。CntNotify 绑定 2 槽，六段链累计 target 为 54、162、216、324、326、434 |
| A0 · 读开写关 | `diag5` 关闭读、写，`diag6` 打开核侧 IPC0 读、保持对端写关闭。两组 L0 都是 1 次预热、1 次正式，六路输出及 padding 均通过。保留 `diag6` 为现场功能基线 |
| A · SRAM DONE + 对端寄存器提醒 | `diag1`、`diag7` 启用 AIV 向对端窗口的标量写时均出现 `EZ9999`，随后看门狗超时并需要复位。本轮结束这条写法的验证，A 组性能栏留空。核侧 IPC0 读、AICPU 绑定和 Host 规划沿用现场已验版本 |
| B · HSCB | 009 的 Record/WaitSpr 已过板，六段链 AICore L0 均值 14.375 µs。现场 barm 合入的 HSCB 实现及其构建状态另外记录。009 的数值归给 009；本次回填没有新增 barm HSCB 的正式配对值 |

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
