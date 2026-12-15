# A6 日历调度交接 · 六段链和菱形离线分析

## 本轮只读已有结果

`f3a254a78` 的八个用例和 24 趟采集已经通过。[性能对比和初步定位](comparison.md) · [完整实测回执](https://github.com/HaoZhang1024/simpler-a6/blob/b5f05f5925a7c58de4b50fbb9c21f6d87cb85180/docs/zh-cn/a6-calendar/README.md)

本轮只取两个小图的已有日志和 L2 泳道。优先看六段链 t1 → t2 的 1.821 µs、t3 段内跨度 2.149 µs，以及菱形的两处交接。蓝区已写好[离线脚本](../../../tests/support/a6_calendar/inspect_handoffs.py)，并用模拟记录检查了两张图的时间加总、并行分支、缺失打点和冷进程计时。本轮无需编译、申请设备或重跑用例。

## 黄区执行

在 **原来跑过 `f3a254a78` 的 checkout** 打开 Bash，沿用原 venv。以下命令只提取一个 Python 文件，保留原工作树、用例包和结果。工作目录下应有 `build/calendar-mix-check/results/`。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  batch="$PWD/build/calendar-mix-check"
  test -d "$batch/results/full_wave_mix_chain"
  test -d "$batch/results/mpmd_diamond"
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git refs/heads/calendar-cntnotify
  git show FETCH_HEAD:tests/support/a6_calendar/inspect_handoffs.py > "$batch/inspect_handoffs.py"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  python3 -B "$batch/inspect_handoffs.py" "$batch"
)
~~~

## 结果回填

把 `build/calendar-mix-check/handoff-feedback.md` 全文贴在这里。如果文件缺失或校验失败，贴出第一条错误和缺少的相对路径。仅保留已有材料，原始日志和泳道留在黄区。

<!-- 本轮回填开始 -->

待回填。

<!-- 本轮回填结束 -->

## 怎么读结果

- **真实核时间**来自各次运行的 `aicore_wall`。诊断进程额外开启 DEBUG 日志，两轮单列。Host 零间隙和 1 µs 候选是根据实测行成本回放得到的估值。
- **阶段跨度**取最早启动到最后返回，菱形中间两路 Vector 按同一阶段合并。六段链保留每个阶段的首末启动差和最慢成员时长。
- **交接间隔**取前段最后返回到后段第一个成员启动。每轮把该成员的输入等待区间与交接间隔取交集，分成等待前、等待中和就绪后。缺失打点的样本将整个间隔记为未归属。所有阶段跨度和交接间隔相加必须等于该轮核窗口。
- **发布滞后**取前段最后一次记录完成发布与最后一次业务返回之差，可能和接收侧等待重叠。HSCB 证据按任务、worker、块号匹配等待满足事件。
