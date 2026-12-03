# A6 日历调度 · 黄区交接

## 最新回填区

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
