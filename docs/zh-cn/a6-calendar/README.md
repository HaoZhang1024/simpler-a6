# A6 日历调度交接 · WaitSpr 离线复核已完成

**黄区本轮已完成，无需重新上卡或重复回填。** [性能对比](comparison.md)已合入菱形和六段链的零间隙下界、1 µs 模型、A5/A6 分段时间和 Device 核对结果。

| 核对项 | 结果 |
| --- | --- |
| W 硬件等待 | 菱形 AICore L0 为 3.875 µs，比 1 µs 模型多 0.155 µs。六段链为 9.117 µs，多 0.837 µs |
| 调度间隔 | 六段链五次交接合计 2.857 µs，段内错峰另计 4.838 µs。最长交接是 t1→t2，共 1.175 µs |
| Device 异常 | 两批端点误差最多 1 ns。N/C/W 采集时未设置 WARNING，每例每组有 130 条入口 INFO 日志。上轮 C 明确设置 WARNING，入口日志为 0 |

## 后续使用

- 保留原 N/C/W 的 `build/waitspr-run/` 和 EXIT 的 `build/calendar-mix-check/exit-poll/`，其中包含按轮记录和泳道。已有数据可供蓝区继续设计段内错峰分析。
- 新版 [waitspr.py](../../../tests/support/a6_calendar/waitspr.py) 在每个实际采集进程里设置 WARNING，汇总时打印采集记录中的日志配置。旧记录用 `report` 或 [waitspr_audit.py](../../../tests/support/a6_calendar/waitspr_audit.py) 读取。新采集使用独立目录，避免不同配置混在一起。
- 下次如果需要比较 Device，再随同一轮性能测试采集 WARNING 下的 N/C/W。当前没有新的设备任务。

## 下一轮回填

<!-- 新回执开始 -->

下一轮执行命令和回填内容在这里更新。

<!-- 新回执结束 -->

[离线复核原始结果](https://github.com/HaoZhang1024/simpler-a6/blob/49c2e95e3f5ee37f3301f6cf764d1ecdc5e6e41b/docs/zh-cn/a6-calendar/README.md) · [N/C/W 逐段结果](https://github.com/HaoZhang1024/simpler-a6/blob/364df18fc5c9cb4e1105164c072075742171f4d3/docs/zh-cn/a6-calendar/README.md) · [EXIT 四组结果](https://github.com/HaoZhang1024/simpler-a6/blob/0f24f0062bcac6ba8d01995b55ec11676c9932ba/docs/zh-cn/a6-calendar/README.md)
