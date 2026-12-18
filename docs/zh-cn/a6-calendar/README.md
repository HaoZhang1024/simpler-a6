# A6 日历调度交接 · 全图 HWTS

**12 月 18 日，六段 MIX 链 6 趟、Lowlat 9 趟全部通过。当前黄区无需重跑。**

[完整数据和分析](comparison.md#a6-全图-hwts-对照) · [本轮命令](https://github.com/HaoZhang1024/simpler-a6/blob/fcc01e03bc5ed56e9b0f86da7b2a0075cdfb413a/docs/zh-cn/a6-calendar/README.md) · [采集脚本](../../../tests/support/a6_calendar/full_calendar.py) · [L2 核对](../../../tests/support/a6_calendar/full_hwts_evidence.py)

## 本轮回填

运行版本 `fcc01e03b`，回执 `673872643`，已归档。设备 0，Ascend960DT_966B7，54C + 54V，CANN 9.3.0（1022），Python 3.11.14，关闭在线 PGO。两张图均通过落核、核内顺序、绑定和正确性校验，15 趟执行无中断。

| 用例 | W 混合计数 | D 直接 HSCB | F 直接 HSCB + 全图 HWTS | HWTS 相对 D |
| --- | ---: | ---: | ---: | ---: |
| 六段 MIX 链 | 本批未跑 | 8.900 | **6.338** | −28.78% |
| Lowlat | 7139.575 | **6369.409** | 6463.220 | +1.47% |

表中为 AICore L0 均值，单位 µs。Lowlat 以 D 为后续对照，较 W 快 10.79%。F 的 43 对投影平均交接最短，整图时间高于 D。六段链优先看第一次 Cube → MIX 交接。

请保留本批 `build/full-calendar/` 下的 `details.json`、`full.json`、`feedback.md`、日志和原始 L2 泳道，特别是 Lowlat 的 D、F 各 3 轮。后续定位可以复用这些文件。

## 下一轮回填

<!-- 新回执开始 -->

本轮已结束。后续有新任务时，在这里提供执行命令和回填位置。

<!-- 新回执结束 -->
