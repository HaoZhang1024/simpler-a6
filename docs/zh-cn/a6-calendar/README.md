# A6 日历调度交接 · 12 月 17 日

**八例同卡对照和离线复核均已完成。黄区本轮无待执行命令，无需重新采集。** 原始数据、程序包和泳道保留在原来的 `build/mixed-suite/`。

[性能对比与结论](comparison.md) · [离线回执和命令](https://github.com/HaoZhang1024/simpler-a6/blob/ba97f763fc1c2bc255c2a5024eb84e767d2a51b9/docs/zh-cn/a6-calendar/README.md) · [48 趟实测与采集命令](https://github.com/HaoZhang1024/simpler-a6/blob/9ce9e27999feabc4c982a62c9d0e2f095dc39c49/docs/zh-cn/a6-calendar/README.md)

| 已核对 | 结果 |
| --- | --- |
| Lowlat 的 43 对投影交接 | 以同一对的三轮均值比较，硬件等待 W 全部短于软件确认 C。差值中位数为 −139 ns |
| 五个业务图的 L2 | 每组内部各有一种落核，C/W 没有共有落核，五例都是 0/5 轮可匹配。去掉核号后，C2A full 和 Engram 的等待组合相同 |
| 八例 AICore L0 | W 的均值和中位数均低于 C。L0 按 W→C→N 采集，各组只跑一个批次 |

后续如需单独测量 WaitSpr 对业务图的贡献，蓝区先准备固定排表和交换运行顺序的对照，优先选 SWA 与 C2A full。黄区沿用已验证的 Python 3.11 虚拟环境。

## 下一轮回填

<!-- 新回执开始 -->

新任务发布后，在此处回填对应报告。

<!-- 新回执结束 -->
