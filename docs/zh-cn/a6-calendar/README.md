# A6 日历调度交接 · Lowlat 恢复预绑定

**12 月 18 日 W / E / E2 同卡对照已完成，9 趟全部通过。黄区本轮无需重新采集。**

[完整结果和归因](comparison.md#lowlat-恢复屏障前的预绑定) · [原始回执与复现命令](https://github.com/HaoZhang1024/simpler-a6/blob/07f93ad4e9ab10162ebff427923793f67188bad9/docs/zh-cn/a6-calendar/README.md) · [上轮 HWTS 四组对照](comparison.md#lowlat-hwts-提前同步)

| 项目 | 核对结果 |
| --- | --- |
| 预绑定 | E2 三轮 L2 每轮实际预绑定 8,913 行，1,018 行由窗口提前发送信号，其中 O-A 有 608 行 |
| 投影交接 | 共同 38 对平均时延 W 291 ns、E 279 ns、E2 257 ns。E2 的共同位置 P95 为 270 ns，全部 43 对 P95 为 291 ns |
| 整图 | E2 的 AICore L0 比本批 E 多 3.007 µs，比 W 多 0.423 µs。E2 与 W 正反两批方向不同，当前保留 W 作为整图基准 |

保留原 `build/prebind-lowlat/` 和 `build/hwts-lowlat/` 的程序包、`details.json`、日志及泳道，便于复核。

## 下一轮回填

<!-- 新回执开始 -->

有新任务时在这里更新命令和报告位置。

<!-- 新回执结束 -->
