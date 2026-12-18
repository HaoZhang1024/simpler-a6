# A6 日历调度交接 · Lowlat HWTS 对照已完成

**12 月 18 日已收到四组报告，12 趟全部通过。当前无待执行或补采任务。** SWA 和 C2A full 固定排表实验已单独回填，两例也已结束。

[HWTS 完整对比与分析](comparison.md#lowlat-hwts-提前同步) · [本轮原始回执及复现命令](https://github.com/HaoZhang1024/simpler-a6/blob/827d5e976a128840989f94b120fe43e7831e2236/docs/zh-cn/a6-calendar/README.md) · [固定排表结果](comparison.md#固定排表对照)

| 核对项 | 结论 |
| --- | --- |
| 通路 | L/P/E 在相同的 38 对交接上使用 HWTS，其余 5 对保留 HSCB。E 每核 38 次提前发送和等待逐代匹配 |
| 提前发送 | 共同位置从 P 的 929 ns 缩短至 E 的 279 ns。38 对都更快 |
| 与 WaitSpr 比较 | E 的交接均值比 W 短 12 ns，P95 长 113 ns。整图 AICore L0 比 W 多 6.470 µs，保留 W 作为当前 Lowlat 基准 |

原来的 `build/hwts-lowlat/` 和 `build/fixed-compare/` 在黄区保留，包含报告、明细和原始泳道。

## 下一轮回填

<!-- 新回执开始 -->

有新任务时在这里更新执行命令和报告位置。

<!-- 新回执结束 -->
