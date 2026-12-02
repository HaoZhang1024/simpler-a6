# A6 日历调度 · 黄区交接

## 最新回填区

黄区可以直接把新结果贴在这里，原始输出、现象或简短摘录都行。蓝区核对后把批次记录归到本页，把可比较的数据和结论更新到[性能对比](comparison.md)。上一条回填已整理到下方的 12 月 2 日记录。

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

## 下一步

1. **先复用已有 L0 日志，拆设备运行中首核前、末核后的时间。** 取六段链、SWA 两个批次的每轮 `device_wall`、`aicore_wall` 及已有的设备子阶段，排除两轮预热，检查启动、调度和退出分别覆盖哪些区间。下面的命令只读原日志，使用本仓 Python 模块：

   ```bash
   batch=build/yellow-layout54
   .venv/bin/python -s tests/support/a6_calendar/source_python.py --module simpler_setup.tools.strace_timing -- "$batch/chain-dfj4hsys/capture/L0/host-logs" --tree
   .venv/bin/python -s tests/support/a6_calendar/source_python.py --module simpler_setup.tools.strace_timing -- "$batch/swa-vwmgsf6k/capture/L0/rank0/host" --tree
   ```

   `--tree` 用于找已有的阶段和打点；正式轮均值沿用批次脚本排除预热后的样本。回填可用阶段的输出即可。
2. **同源码 GM/CntNotify 对照。** 上述补跑与已存 GM 数字来自不同版本。如需归因于通知后端，用本仓同一提交、设备、输入和业务 callable，先核对核上排表，再比较六段链的五处交接和 AICore L0。已有结果足以把 t1→t2 一并列入观察。
3. **HSCB 沿已有发现做一次有明确目标的验证。** 若既有证据足以支持，把首个端到端对照放在开销集中的实际依赖边，记录最后前驱完成、接收核看到到齐、后继起核和整链时延。用黄区已有材料先核准发送/接收角色、阈值和跨轮复用语义。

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
