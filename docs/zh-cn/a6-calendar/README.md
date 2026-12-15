# A6 日历调度交接 · EXIT 轮询四组对照

**本轮只跑菱形和六段 MIX 链。** 在跑过 `f3a254a78` 的原 checkout 开 Bash，沿用 CANN 9.3、原 venv 和设备 0。按顺序执行第 1、2 步。脚本从原用例包复制输入和已验证的二进制，保持当前分支、原运行库和原结果不变。

## 回填位置

将 `build/calendar-mix-check/exit-poll/feedback.md` 全文贴到下面，补一行 CANN 版本、设备号和是否有中断。原始泳道、日志和源码留在黄区。遇到失败时，回填组别、用例、阶段、第一条错误及前后各 5 行。

<!-- EXIT 回执开始 -->

等待 A6 实测。

<!-- EXIT 回执结束 -->

## 这次测什么

[分析依据](comparison.md) · [实验脚本](../../../tests/support/a6_calendar/exit_poll.py) · [交接分解](../../../tests/support/a6_calendar/inspect_handoffs.py)

| 组 | 空闲及完成任务后的 EXIT 轮询间隔 | 工作核在 HSCB 路径中复查 EXIT 的最短间隔 |
| --- | ---: | ---: |
| A 当前版本 | 384 + 4 × worker 编号 | 384 |
| B 仅放慢退场轮询 | 16,000 | 384 |
| C 仅放慢工作核检查 | 384 + 4 × worker 编号 | 16,000 |
| D 同时放慢 | 16,000 | 16,000 |

单位为系统计数器周期，按 1 GHz 换算，16,000 周期为 16 µs。工作核的参数只限制访问 EXIT 字的频率。HSCB 请求、ACK 轮询、错误检查和超时机制保持原样。D 仅恢复两项轮询节奏，继续使用当前日历代码。

## 1. 下载脚本和脱卡准备

确认当前目录所属的 Simpler 中有上次的 `build/calendar-mix-check/prepared/`。下面只下载两个脚本，使用当前 checkout 的 CANN 编译器和 `build/pto-isa`。首轮只构建 AICore，保留原始 A 镜像做基准。重复执行会校验并复用已经准备好的组。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  batch="$PWD/build/calendar-mix-check"
  work="$batch/exit-poll"
  for case in mpmd_diamond full_wave_mix_chain; do
    test -f "$batch/prepared/$case/prepared.json" || { echo "Missing $batch/prepared/$case/prepared.json"; exit 1; }
  done
  export PATH="${VIRTUAL_ENV:?activate the original venv}/bin:$PATH"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  mkdir -p "$work/tmp"
  export TMPDIR="$work/tmp"
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git refs/heads/calendar-cntnotify
  git rev-parse HEAD FETCH_HEAD | tee "$work/revisions.txt"
  for tool in exit_poll.py inspect_handoffs.py; do
    git show "FETCH_HEAD:tests/support/a6_calendar/$tool" > "$work/$tool"
  done
  python3 -B "$work/exit_poll.py" prepare "$batch" 2>&1 | tee "$work/prepare.log"
)
~~~

看到 `READY: A/B/C/D, 2 cases, 4 distinct device images` 再继续。A 组重编后的指令区须与原包一致，B、C、D 各组只替换 AICore 镜像。四组共用原 Host、AICPU、dispatcher、runner、任务图、业务 kernel 和输入数据。

## 2. 同卡执行并汇总

使用同一个 Bash 环境。队列模式默认设备 0，已分配独占卡时沿用 `TASK_DEVICE`。每趟为一个用例的一次独立调用，脚本遇到错误即停止。队列中断后重新执行本段即可跳过同版本同卡的成功项。设备超时先保留现场并回填。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  batch="$PWD/build/calendar-mix-check"
  work="$batch/exit-poll"
  export PATH="${VIRTUAL_ENV:?activate the original venv}/bin:$PATH"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  export ASCEND_GLOBAL_LOG_LEVEL=2 TMPDIR="$work/tmp"
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  python3 -B "$work/exit_poll.py" collect "$batch" --device "$device" 2>&1 | tee -a "$work/collect.log"
  python3 -B "$work/exit_poll.py" report "$batch" --device "$device" 2>&1 | tee "$work/report.log"
)
~~~

每个用例 L0 按 A→B→C→D、D→C→B→A 各测一轮，每组每次预热 3 次、正式 10 次。L2 按 A→B→C→D，每组预热 2 次、正式 5 次。两个用例共 24 趟，在线 PGO 开启。汇总程序按用例核验实际落核、HSCB 等待目标、数值和退场，逐轮数据在 `exit-poll/details.json`。

## 蓝区已验证

- 复用已有两例包，CANN 9.3 下四组脱卡构建通过。A 组重编指令与原包一致，四组指令区不同。重复准备通过。
- 用模拟回执跑通 24 趟的提交顺序、错误停止、断点续跑、跨卡拒绝和表格生成。真机时间和结论以本页回填为准。
- 本轮执行记录和原始包分目录保存。只需回填一份 `feedback.md`，蓝区负责分析。
