# A6 HSCB 日历调度 · 黄区交接

12 月 7 日七例验收完成。[A6 正式五列表与参考批次对比](comparison.md#本仓-a6-七例验收表)

| 交付项 | 现场结果 |
| ------ | -------- |
| 七例 PGO L0、零间隙下界、固定 1 µs 模型及偏差 | 7/7 齐全，40 个 L2 正式样本中 38 个证明最优。两项 C1A 各 4/5 轮最优，表注保留上下界 |
| 六段链计时边界 | 含预热 11/11 轮通过端点校验，正式轮 Device / AICore 均值 527.8248 / 9.9741 µs |
| 六段链 Device 日志对照 | INFO / WARNING 两臂 Device 均值 518.781 / 64.900 µs，各 10 个正式样本 |
| 当前结论 | 原批高 Device 时延已经定位到日志配置。七例验收采用原批 AICore L0，WARNING 整轮数据仅覆盖六段链 |

原始运行版本为 `f377a7cd1`，离线复算和对照脚本版本为 `153a28c80`。黄区保存逐轮原始日志；回填中的各项数值和再现命令可在下列固定版本查看。后续若专题分析核间交接，优先检查六段链 t0→t1、t1→t2、t3→t4 的等待；本轮七例保持结项。

[黄区完整回执](https://github.com/HaoZhang1024/simpler-a6/blob/bf0722ab333e9fabfd1b576388f1593622ce69aa/docs/zh-cn/a6-calendar/README.md) · [复算及上卡命令](https://github.com/HaoZhang1024/simpler-a6/blob/153a28c80fc19a8c83f73ada248cab5a0f31849f/docs/zh-cn/a6-calendar/README.md)
