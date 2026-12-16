# A6 日历调度交接 · 纯 HSCB 可行性核对

**本轮完成蓝区可行性核对，黄区无需上卡。** [纯 HSCB 方案、适用范围和验证条件](comparison.md) 已更新。蓝区只在隔离副本中试编硬件等待，AIC 和 AIV 的 L0、L2 对象均出现 `WAIT_SPR.S`。当前运行库和已验证的用例包保持原样。

下一步先验证菱形和六段链的严格依赖绑定、异常退出与重复执行。Lowlat 另行处理累计槽容量。以下为已完成的 EXIT 轮询实验记录。

## 已完成的 EXIT 四组对照

24 趟已通过。[四组实测和分析](comparison.md) · [原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/0f24f0062bcac6ba8d01995b55ec11676c9932ba/docs/zh-cn/a6-calendar/README.md) · [前一轮小图分解](https://github.com/HaoZhang1024/simpler-a6/blob/e3e8a12045bcd654fbe299716d2315c119d040c0/docs/zh-cn/a6-calendar/README.md)

| 用例 | A 当前，AICore / Device | B 只放慢退场 | C 只放慢工作核复查 | D 同时放慢两项 |
| --- | ---: | ---: | ---: | ---: |
| 菱形 | 7.436 / 37.193 | 4.868 / 45.310 | 4.564 / 31.986 | 4.018 / 44.247 |
| 六段 MIX 链 | 13.126 / 43.248 | 12.538 / 55.257 | 10.802 / 39.473 | 10.639 / 52.320 |

单位 µs，L0 正逆序共 20 次正式样本的均值。C 的 Device 最短，D 的 AICore 最短。菱形 C 组 L2 有一次设备识别超时，发生在执行前，续跑已完成。

## 交接状态

- 已验证的运行基线是 `f3a254a78`，实验脚本是 `40d1e0d2f`。生产配置保持 A。C 用作低频 EXIT 复查的软件等待对照。
- 请保留原目录 `build/calendar-mix-check/` 及其中的 `exit-poll/arms/`、`exit-poll/runs/`、`exit-poll/details.json` 和 `exit-poll/feedback.md`。本轮无需再上传材料。

<details>
<summary>历史实验设置和复算命令</summary>

### 对照参数

[分析依据](comparison.md) · [实验脚本](../../../tests/support/a6_calendar/exit_poll.py) · [交接分解](../../../tests/support/a6_calendar/inspect_handoffs.py)

| 组 | 空闲及完成任务后的 EXIT 轮询间隔 | 工作核在 HSCB 路径中复查 EXIT 的最短间隔 |
| --- | ---: | ---: |
| A 当前版本 | 384 + 4 × worker 编号 | 384 |
| B 仅放慢退场轮询 | 16,000 | 384 |
| C 仅放慢工作核检查 | 384 + 4 × worker 编号 | 16,000 |
| D 同时放慢 | 16,000 | 16,000 |

单位为系统计数器周期，按 1 GHz 换算，16,000 周期为 16 µs。工作核的参数只限制访问 EXIT 字的频率。HSCB 请求、ACK 轮询、错误检查和超时机制保持原样。D 仅恢复两项轮询节奏，继续使用当前日历代码。

### 1. 下载脚本和脱卡准备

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
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git 40d1e0d2f43f355cde646c61bb5d37774b64e197
  git rev-parse HEAD FETCH_HEAD | tee "$work/revisions.txt"
  for tool in exit_poll.py inspect_handoffs.py; do
    git show "FETCH_HEAD:tests/support/a6_calendar/$tool" > "$work/$tool"
  done
  python3 -B "$work/exit_poll.py" prepare "$batch" 2>&1 | tee "$work/prepare.log"
)
~~~

看到 `READY: A/B/C/D, 2 cases, 4 distinct device images` 再继续。A 组重编后的指令区须与原包一致，B、C、D 各组只替换 AICore 镜像。四组共用原 Host、AICPU、dispatcher、runner、任务图、业务 kernel 和输入数据。

### 2. 同卡执行并汇总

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

</details>
