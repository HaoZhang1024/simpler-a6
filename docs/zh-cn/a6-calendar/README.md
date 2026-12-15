# A6 日历调度交接 · 六段链和菱形已完成离线分析

**本轮已完成。黄区保留现有采集目录，无需重编或上卡。** [最新性能分析](comparison.md) · [离线原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/e3e8a12045bcd654fbe299716d2315c119d040c0/docs/zh-cn/a6-calendar/README.md) · [八例实测回执](https://github.com/HaoZhang1024/simpler-a6/blob/b5f05f5925a7c58de4b50fbb9c21f6d87cb85180/docs/zh-cn/a6-calendar/README.md)

| 阶段 | 结果 |
| --- | --- |
| 黄区采集 | `f3a254a78`，八例 24 趟通过 |
| 黄区离线复算 | 脚本 `1bbe10a79`，六段链 10 轮、菱形 5 轮，间隔与阶段跨度逐轮相加均与 L2 窗口一致 |
| 蓝区分析 | 六段链优先看 t1 → t2 等待前准备和 t3 启动分散，菱形优先看两路输入汇合时的计数等待 |

## 下一步

蓝区准备对照方案，分别检验单行预绑定和多输入计数等待。黄区保留 `build/calendar-mix-check/` 中的运行日志、泳道与 `handoff-feedback.md`。后续执行命令与回填位置统一在本页更新。

<details>
<summary>本轮离线复算方法，供查阅</summary>

在 **原来跑过 `f3a254a78` 的 checkout** 打开 Bash，沿用原 venv。以下命令只提取一个 Python 文件，保留原工作树、用例包和结果。工作目录下应有 `build/calendar-mix-check/results/`。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  batch="$PWD/build/calendar-mix-check"
  test -d "$batch/results/full_wave_mix_chain"
  test -d "$batch/results/mpmd_diamond"
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git 1bbe10a79b8f1fe51076b2b11ae9fa6ac6977317
  git show FETCH_HEAD:tests/support/a6_calendar/inspect_handoffs.py > "$batch/inspect_handoffs.py"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  python3 -B "$batch/inspect_handoffs.py" "$batch"
)
~~~

[离线脚本](../../../tests/support/a6_calendar/inspect_handoffs.py) 生成 `build/calendar-mix-check/handoff-feedback.md`。

- **真实核时间**来自各次运行的 `aicore_wall`。诊断进程额外开启 DEBUG 日志，两轮单列。Host 零间隙和 1 µs 候选是根据实测行成本回放得到的估值。
- **阶段跨度**取最早启动到最后返回，菱形中间两路 Vector 按同一阶段合并。六段链保留每个阶段的首末启动差和最慢成员时长。
- **交接间隔**取前段最后返回到后段第一个成员启动。每轮把该成员的输入等待区间与交接间隔取交集，分成等待前、等待中和就绪后。缺失打点的样本将整个间隔记为未归属。所有阶段跨度和交接间隔相加必须等于该轮核窗口。
- **发布滞后**取前段最后一次记录完成发布与最后一次业务返回之差，可能和接收侧等待重叠。HSCB 证据按任务、worker、块号匹配等待满足事件。

</details>
