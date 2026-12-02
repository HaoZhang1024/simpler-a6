# A6 日历调度 · 黄区交接

## 最新回填区

黄区可以直接把新结果贴在这里，原始输出、现象或简短摘录都行。蓝区核对后把批次记录归到本页，把可比较的数据和结论更新到[性能对比](comparison.md)。上一条回填已整理到下方的 12 月 2 日记录。

来源：007 checkout（`a6-migrate-case` @ `2f3053ca0`）**未提交**文档 `tests/fdwic/a6_dsv41_scheduler/doc/a6-hscb.md`（623 行）扫描摘要，转交蓝区避免重复探针。本批任务 2 证据为接口级（参考头/本机 CANN 原语/资源窗）；以下是指令级 probe 实测，两者互补。

**已跑通（手工复刻新版头文件常量的 probe）**：

- A6 GroupSync 协议实测可用：AIC/AIV wait=`0x21C000000 / 0x21C010000 + get_only_coreid()×0x20000`、record=+8、notifyIdx=`groupID+77824+160×acsqId`；旧 `MakeBarrier`（base 0x400000、+0x04/+0x10）在 A6 全挂（507015/507046），勿再用
- 四方向 1→1（C→C、V→V、C→V、V→C）全过；54C barrier、54V barrier、**混合 54C+54V 同组 expect=108** 全过
- 关键语义（对日历 t3→t4 直接相关）：**WaitClr（clearFlag=1）要求至少一笔 Record 在其后到达**（record 先、WaitClr 后 → 507046 超时）；**Wait（clearFlag=0）可当 late waiter**（同 launch 54 record 先、Wait 后 → 通过）；pre-arm + WaitClr 通过
- 身份陷阱：地址步进必须用 `get_only_coreid()`（`get_coreid()` 含 die/槽位编码），C/V 身份用编译宏 `__DAV_CUBE__/__DAV_VEC__`，`get_coreid()>=64` 判型会 producer/consumer 错位

**未完成（B 组接入前置）**：

1. 跨 launch/stream 的 late waiter 此前全部误用 WaitClr（507046），需用 Wait（clearFlag=0）重测后才能下"跨 launch 是否保留 group 状态"的结论
2. 多轮 reset/epoch 未证明（仅同 launch 连续 2 轮通过）
3. 官方 `GroupSync<scb_id>` 公共接口本机 CANN 9.3.0 缺失（probe 为手工复刻；正式接入需 asc-devkit 新版，勿长期依赖 impl 头）
4. t3→t4 接入方案未定：混合组 expect=108（一次叫醒，最接近 A5 DMB 语义）vs 同类型组+跨类型完成计数；聚合 owner 模式可选
5. 建议优先 **Wait 不清零 + 轮次边界显式 reset**，并保留 CntNotify/GM 计数作正确性阈值与 fallback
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

已收到报告摘录。黄区登记了现场报告（4526 B，摘要 `da017a04…`）、GroupSync 参考头（7003 B，`ba3e79ac…`）和本机 CANN 两个 HSCB 接口/实现头。摘录给出了邮箱地址、通知编号、订阅阈值及本核 short register 放行流程。设备资源映射有实测，本批未附 HSCB 跨核收发的指令级实测。蓝区按这一区分记录，[接口细节和证据范围](comparison.md#hscb-evidence)单列。需要继续核对时转交已有原文或可分享的代码段即可。

### 工具环境记录

- 旧流程曾遇到外部 GM 源码拉取 404，以及 editable 安装把构建产物写进别的 checkout。现场已移除外来 Host 产物并保留同源缓存；后续使用本仓源码、`.venv` 和 `build/`。
- 在本次补跑版本上，黄区两度需要手工放好 PTO-ISA。一次 NFS 高负载使 `git status --porcelain` 超过 30 秒，旧逻辑重新获取依赖；低负载时同一 checkout 在 4.3 秒完成检查。蓝区已补上“状态检查超时”的处理，先退避重试，仍超时就保留现有 checkout 并报告失败。
- 从 `52dad1f2a` 更新到 `26cd74733` 时，原生 Python 扩展因编译版本不一致被拦截。现场在本项目 venv 重建扩展后通过。

## 优先级与下一步

| 顺序 | 目标 | 状态与交付 |
| --- | --- | --- |
| 1 · A6 CntNotify 日历基线 | 保留 A5 的 Host 逐核排表与按完成阈值放行，在 A6 上绑定实际的 SET/INC，适配 1C1V | 已在 A6 真机通过六段链（434 次成员执行）和 SWA（645 次、25 份参考）。当前以这套同步完成路径作为 A 组。旧 GM 日历的实现差异见[三版对照](comparison.md#calendar-backends) |
| 2 · HSCB 替代关键依赖的 CntNotify | B 组让前驱通过 HSCB 报到，后继由硬件的到齐回执放行；把这条依赖从常规的 SRAM 计数与轮询路径移出 | [GitCode 接口与接入语义](comparison.md#hscb-evidence)已核对。先在六段链一条边上实现和验证，再把已验证的边型用于 SWA。黄区只需执行蓝区准备好的整组对照 |

首条边可选 t3→t4：有 108 次上报且只有一个后继 MIX block，已有分段打点；t1→t2 的 7.824 µs 也保留为观察点。A/B 共用同一张卡、业务二进制、输入、分块和排表，固定输出屏障、簇内 MIX 和启停协议。核对等待者恰在本轮所有必要前驱完成且结果可见之后放行，再比较 CntNotify 与 HSCB 的收发次数、末前驱返回到后继起核、整链 AICore L0 和波动。若某个 DONE 仍被其他后继或 range-tail 使用，保留对应计数并标明覆盖范围。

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
