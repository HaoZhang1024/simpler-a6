# A6 日历调度 · 黄区交接

## 最新回填区

| 本批回填 | 填写位置 |
| --- | --- |
| 六段链 HSCB / SRAM | 设备及两套镜像标识；三轮数值、成员数、t3→t4 与 t1→t2 间隔；排表是否一致；两组 L0 均值和差值；`feedback.json` 的黄区归档位置 |
| 通知路径 | HSCB Record / Wait、旧 SRAM 和对端提示各自的证据或“未采”；旧 diamond 或双核试验的实际发送、接收值及指令 |

把本次反馈贴在这里，注明设备、版本或产物名。12 月 2 日回填的两轮探针、diamond 和六段链冒烟已归入[性能对比](comparison.md#hscb-evidence)。[12 月 2 日原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/9840992b2cda4c0645a33f27c6f25781a417b4a5/docs/zh-cn/a6-calendar/README.md#最新回填区)

<a id="yellow-next"></a>

## 黄区当前任务 · HSCB 和 SRAM 日历同卡对照

HSCB 已有四方向核间通知、108 成员到齐和 diamond 的实卡结果。54c balanced 的 diamond 中，HSCB 与 SRAM 的 AICore L0 均值分别为 31.98 和 31.48 µs。六段链已有三条启动记录，这一批直接用对应的现场产物验证完整六路输出、连续回放与性能。IPC0 调查和 HSCB 上卡可以独立进行。[既有数据与来源](comparison.md#hscb-evidence)

| 任务 | 黄区执行 | 回填到本页开头 |
| --- | --- | --- |
| 1 · HSCB 六段链功能与多轮 | 同一张 A6 上，HSCB 和 SRAM 各用同一 worker 连续执行 3 轮 L2；每轮校验六路参考输出和 padding，按 block、核型核对 434 次执行 | 设备、两套产物、每轮状态、各阶段成员数。若现场打点有 slot、round、expect、实际贡献，附 t3→t4 连续两轮的值；缺项写“未采” |
| 2 · 两个后端的核间交接 | 复用任务 1 的 6 份 L2，检查 t3 的最后一个成员返回到 t4 第一个成员开始的间隔，同时看 t1→t2 及其余三处 | 两组每轮五处间隔、排表是否一致。用现有事件或与产物匹配的执行路径标明 t3 的 Record、t4 的 Wait、是否仍写/读 SRAM DONE 或写对端 DMB；无法确认的标“未知” |
| 3 · 同卡整链性能 | 仍用同一 bundle 和 runner，按 SRAM → HSCB → HSCB → SRAM 跑 L0；每批 1 轮预热、5 轮正式，每种后端共 10 个正式样本 | 两组 AICore、Device 的逐轮值、均值及 HSCB 减 SRAM 的差值（µs）。先标清 SRAM 是否带对端提示，再解释收益 |
| 4 · A6 寄存器提醒与 diamond | 有 A6 V→C 的双核样例就直接测；同时从旧 SRAM 版 diamond 的 L2 查一次实际收发。归档有完整结果时直接复用 | 双核样例填写端、读端、通知值；diamond 填产物名、哪个 AIV 通知了哪个 AIC、核侧实读值和 DONE 复查证据 |

### 一次执行任务 1–3

使用现场跑过 `fwmc-hscb-smoke1` 的 A6 工具链环境和分配的单卡。将 `CHAIN_BUNDLE` 指向原 54C+54V 的 `full_wave_mix_chain` 分析用例目录（`case.json`、`callable.bin`、六份 reference）；`SRAM_LIBRARIES` 和 `HSCB_LIBRARIES` 分别是现场 SRAM 版和 `onboard-hscb` 的库根目录。`RUNNER` 是与这两套库配套的同一个 `native-runner`，`IDENTIFY` 是已有的 `cntnotify_probe`，这里只调用它的设备识别功能。脚本按 bundle 中的 runtime 名加载二进制。

```bash
OUT="build/hscb-chain-$(date +%Y%m%d-%H%M%S)"
python3 tests/support/a6_calendar/hscb_pair.py \
  --identify "${IDENTIFY:?}" --runner "${RUNNER:?}" --bundle "${CHAIN_BUNDLE:?}" \
  --sram "${SRAM_LIBRARIES:?}" --hscb "${HSCB_LIBRARIES:?}" --output "$OUT"
```

结果写到 `$OUT/feedback.json`。任务 1、2 看两批 `captures` 的 `members`、`gaps_us` 和原始 HSCB 事件；任务 3 看 `samples`、`same_observed_l2_layout`、`l0_mean_us` 和 `hscb_minus_sram_us`。正差表示 HSCB 在该指标上更慢。每批保留 `console.log`、`rank0/result.json` 和原始采样。若失败，回填目录、阶段和首条错误，已完成批次也会保留。三轮输出一致能验证该输入的重复执行；要确认跨轮计数从哪里开始，还需实际的 slot/expect 或带轮次标识的输出。镜像身份和整链通过也不能单独证明某条边已经移除了两种旧访问。

### 任务 4 · diamond 在查什么

`diamond` 是四个计算任务组成的小图。A 在 AIC 上运行，结束后 B、C 可以分别在 AIV 上运行，D 在 AIC 上等两个分支到齐。`b_last` 让 B 晚完成，`c_last` 让 C 晚完成。`54c` 是这批的配置，四个逻辑任务可以各含多个 block。

```text
          ┌→ B（AIV）─┐
A（AIC）──┤           ├→ D（AIC）
          └→ C（AIV）─┘
```

这里查的是现场 SRAM 版在 B/C → D 这条边上有没有做过第二步：AIV 先给 SRAM 完成计数加一，再往 D 的寄存器发提醒，D 收到后提前复查计数。若能配上写方、读方、通知值并核对接收指令，就能给这组时延标明实际通知方式。A6 独立双核样例回答的是硬件能否这样收发。[A5 式基线定义](comparison.md#hscb-ab)

选现场 `sramr` 的 54c `b_last` 或 `c_last`，长短分支让 D 有机会在最后一个 AIV 返回前开始等待。将 `DIAMOND_L2` 指向该版本该变体的原始 L2 目录，`OUT` 用新目录。可用同一条命令另查 `base`，每次单独保存反馈。

```bash
CHECK=tests/support/a6_calendar/peer_ipc0.py
OUT="build/peer-ipc0-$(date +%Y%m%d-%H%M%S)"
python3 "$CHECK" inspect "${DIAMOND_L2:?选择该版本的原始 L2 目录}" --output "$OUT/archive"
```

若只有 Perfetto 导出或缺少原始 L2，用同一套已构建产物在分配的 A6 卡上补一轮。沿用原批次的环境和四个路径：`IDENTIFY` 为已跑过的 `cntnotify_probe`（这里只查设备），`RUNNER` 为匹配的 `native-runner`，`BUNDLE` 为带 `case.json`、`callable.bin` 和 reference 的单个变体，`LIBRARIES` 为该版本包含 runtime 子目录的 onboard 库目录。`RUNTIME` 沿用原批次的 `host_build_graph` 或 `percounter`。

```bash
python3 "$CHECK" run --identify "${IDENTIFY:?}" --runner "${RUNNER:?}" \
  --bundle "${BUNDLE:?}" --libraries "${LIBRARIES:?}" --runtime "${RUNTIME:?}" --output "$OUT/live"
```

将对应输出目录里的 `feedback.json` 摘要贴到页首。`matched_peer_change` 表示同轮、同 token 的 AIV 写和目标 AIC 观察到的变化配上了；`completion_issue` 给出发送前贡献 DONE 的打点，`ready_inputs` 给出后继复查时已满足的输入数。用匹配产物的接收函数或反汇编确认读的是 IPC0 或其他寄存器。`no_peer_events` 表示本次事件流没有记录提醒；`unpaired_events` 表示有相关事件但未配对（含批量发送）；`trace_incomplete` 表示采样内容不足。后两种若源于该版缺少打点，直接回填已有字段。

若现场已有可运行的 **A6 V→C 对端寄存器** SDK 样例或双核探针，优先直接跑它。接收 C 先记录本核初值并就绪；同一次执行中的 V 发布 DONE，按样例的写入顺序向该 C 发一个区别于初值的 token；C 记录实际值及收到后第一次读到的 DONE。回填设备、发送及接收物理核号、端点来源、指令、token 初值/发送值/实读值、DONE 和超时或错误码。已有样例只测通知时，DONE 栏填“未采”。这个结果用于判断 AIV 能否直接发通知，diamond 用于判断已测日历有无实际使用。

若现有实现关闭提醒且现场没有这样的样例，回填 A6 SDK 中 **AIV 写目标核通知端点** 的接口及地址来源，或明确的访问方向说明。已有 A6 `+0x5500` 是 CP1 的映射，A5 双核记录的设备是 Ascend950DT。蓝区根据 A6 端点接独立双核直写测试。已有 INC、HSCB 屏障及 IPC4 退出验证直接复用。[HAL 映射的地址空间](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h) · [A5 双核试验](https://github.com/mihudaner/simpler-a6/blob/cadf847c38c5874d540935b8f4315f72ec8cdeec/tests/fdwic/peer_dmb_ordering/README.zh-CN.md)

本批任务 1–3 使用现场已有 HSCB 版本。若版本中多条边同时切换，整链差值要按这个覆盖范围解释；单边的净收益留给只切 t3→t4 的配对版本。SWA 的 A0 基线可沿用。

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
| 复用与版本 | group 0 的 `WaitClr` 在同 launch 两轮、同 stream 两次 launch 通过，每轮清本核回执。跨轮 `clearFlag=0` 的计数起点和晚等语义见本轮待补项。现场 CANN 9.3.0 缺少新版公共 `GroupSync<scb_id>` 封装，探针复刻了参考实现 |

本仓默认日历仍用 CntNotify。四方向和组屏障结果可直接复用。下一次验证集中在同一 launch 的真实依赖、业务输出可见性和多轮隔离。核号用法、旧接口冲突及 B 组的计时边界见[HSCB 证据与接入判定](comparison.md#hscb-evidence)。

### 工具环境记录

- 旧流程曾遇到外部 GM 源码拉取 404，以及 editable 安装把构建产物写进别的 checkout。现场已移除外来 Host 产物并保留同源缓存；后续使用本仓源码、`.venv` 和 `build/`。
- 在本次补跑版本上，黄区两度需要手工放好 PTO-ISA。一次 NFS 高负载使 `git status --porcelain` 超过 30 秒，旧逻辑重新获取依赖；低负载时同一 checkout 在 4.3 秒完成检查。蓝区已补上“状态检查超时”的处理，先退避重试，仍超时就保留现有 checkout 并报告失败。
- 从 `52dad1f2a` 更新到 `26cd74733` 时，原生 Python 扩展因编译版本不一致被拦截。现场在本项目 venv 重建扩展后通过。

## 蓝区接入顺序

1. 补齐 A 组。按 A6 的 1C1V 生成 A5 同语义的 peer 行、绑定真实端点并适配 AIV 发送和后继读 token。用 L2 逐边对上 sender、receiver 和 DONE 复查。黄区可同时用现成 HSCB 产物跑本批对照。
2. 接入 B 组。复用可核对的 HSCB 原型设计，让目标边从前驱发布到后继放行全程走 HSCB。先看六段链 t3→t4 的 108 个贡献、单个 C 等待者及 SSBUF 放行 V，再在实际有 DMB 提醒的边上作正式对比。共享 DONE 的其他读者要逐一核对，另列 range-tail、生命周期及异步 defer 的用途。
3. 扩到冻结 SWA。先确认数值和每轮 645 次执行，再汇总已迁移的边、仍走原路径的边和同卡 A/B 的整图与关键交接时延。A0 的六段链和 SWA 数值见[整图时延](comparison.md#整图时延)。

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
