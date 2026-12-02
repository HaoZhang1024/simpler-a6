# A6 日历调度 · 黄区交接

## 最新回填区

黄区可以直接把新结果贴在这里，原始输出、现象或简短摘录都行。蓝区核对后把批次记录归到本页，把可比较的数据和结论更新到[性能对比](comparison.md)。本次补充已归入[HSCB 回传进度](#hscb-回传进度)。

<a id="yellow-next"></a>

## 黄区当前任务 · t3→t4 的 HSCB 对照

**现在可以做（不占卡）：** 如果已有探针记录写了连续两轮之间怎样处理通知组，请在页首贴出“首轮放行 → 处理组状态和本核回执槽 → 次轮第一次 Record”的几行操作与对应读数。如果当时是每轮更换 `groupID`，写明两个组号即可。只需能转述的原文或片段；此前已经回填的四方向、108 核屏障和 54 次先报后等结果直接沿用。

**上卡状态：等待蓝区发布 B 组。** 目前仓库可运行 CntNotify 和两种 GM 后端。`yellow.py hscb` 只登记已有文件或链接。蓝区负责实现 HSCB 日历边、交叉编译，并把固定提交及可直接复制的 A/B 命令补在本节。下表是该版本到位后的单批任务。

| 顺序 | 黄区按蓝区脚本执行 | 回填到页首 |
| --- | --- | --- |
| 1 · 验证 B 组放行 | 在一张 A6 上跑六段链。t3 的 54C+54V 各 Record 一次，t4 的 C 用 `Wait(clearFlag=0)` 等本轮 108 次贡献，再通过 SSBUF 放行 V。覆盖后继晚到和连续回放 | 提交、设备号、实际通知路径；每轮计数组/代际、是否提前放行、六路输出及 padding 校验、434 次成员执行。失败时贴首条错误和对应轮次 |
| 2 · 同卡对照 A/B | A 组用 CntNotify，B 组只替换 t3→t4 的放行条件。复用同一业务 callable 和排表，交替运行；L0 采整链时延，L2 单独采交接。功能阶段可用 CntNotify 对账，计时阶段核对目标边由 HSCB 回执放行 | 两组每轮 AICore L0、各自的 t3→t4 间隔，以及“最后一个前驱返回 → 最后上报 → 后继观察到就绪 → 后继入核”的可用打点；附核上排表是否一致 |

SWA 的 CntNotify 基线已通过。蓝区先用这批结果判断该通知方式是否适合扩到 SWA。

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
| 复用与版本 | 同 launch 连续两轮通过。跨 launch/stream 的晚等测试此前用了 `WaitClr`，无法据此判定不清零 `Wait` 的跨次语义。现场 CANN 9.3.0 缺少新版公共 `GroupSync<scb_id>` 封装，探针复刻了参考实现 |

本仓默认日历仍用 CntNotify。四方向和组屏障结果可直接复用。下一次验证集中在同一 launch 的真实依赖、业务输出可见性和多轮隔离。核号用法、旧接口冲突及 B 组的计时边界见[HSCB 证据与接入判定](comparison.md#hscb-evidence)。

### 工具环境记录

- 旧流程曾遇到外部 GM 源码拉取 404，以及 editable 安装把构建产物写进别的 checkout。现场已移除外来 Host 产物并保留同源缓存；后续使用本仓源码、`.venv` 和 `build/`。
- 在本次补跑版本上，黄区两度需要手工放好 PTO-ISA。一次 NFS 高负载使 `git status --porcelain` 超过 30 秒，旧逻辑重新获取依赖；低负载时同一 checkout 在 4.3 秒完成检查。蓝区已补上“状态检查超时”的处理，先退避重试，仍超时就保留现有 checkout 并报告失败。
- 从 `52dad1f2a` 更新到 `26cd74733` 时，原生 Python 扩展因编译版本不一致被拦截。现场在本项目 venv 重建扩展后通过。

## 优先级与下一步

| 顺序 | 目标 | 状态与交付 |
| --- | --- | --- |
| 1 · A6 CntNotify 日历基线 | 保留 A5 的 Host 逐核排表与按完成阈值放行，在 A6 上绑定实际的 SET/INC，适配 1C1V | 已在 A6 真机通过六段链（434 次成员执行）和 SWA（645 次、25 份参考）。当前以这套同步完成路径作为 A 组。旧 GM 日历的实现差异见[三版对照](comparison.md#calendar-backends) |
| 2 · HSCB 替代关键依赖的 CntNotify | B 组让前驱通过 HSCB 报到，后继由硬件的到齐回执放行；把这条依赖从常规的 SRAM 计数与轮询路径移出 | 新版混合组到齐及同 launch 晚等分别有实卡记录。蓝区优先实现混合组 `expect=108` 的 t3→t4，黄区用一组配对测试验证整条依赖，再判断是否扩到 SWA。[证据与接入判定](comparison.md#hscb-evidence) |

首条候选边 t3→t4 让 54C+54V 各报一次，t4 所在 MIX 组的 C 用不清零的 Wait 等本轮 108 次到齐，再通过 SSBUF 放行 V。先隔离通知组的轮次，验证最后到达者的输出已可见、前一轮不会误放行；t1→t2 的 7.824 µs 也保留为观察点。A/B 共用同一张卡、业务二进制、输入、分块和排表，固定输出屏障、簇内 MIX 和启停协议。核对等待者恰在本轮所有必要前驱完成且结果可见之后放行，再比较 CntNotify 与 HSCB 的收发次数、末前驱返回到后继起核、整链 AICore L0 和波动。若某个 DONE 仍被其他后继或 range-tail 使用，保留对应计数并标明覆盖范围。

Device 首核前后耗时和零间隔模型可以用已有记录另行分析。它们不占用 HSCB 首个对照的准备工期。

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
