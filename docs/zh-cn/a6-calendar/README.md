# A6 日历调度交接 · EXIT 轮询四组对照

**本轮只跑菱形和六段 MIX 链。** 在跑过 `f3a254a78` 的原 checkout 开 Bash，沿用 CANN 9.3、原 venv 和设备 0。按顺序执行第 1、2 步。脚本从原用例包复制输入和已验证的二进制，保持当前分支、原运行库和原结果不变。

## 回填位置
## 1. 任务与执行

- **任务**：蓝区 `40d1e0d2f`（exit_poll.py 四组对照：A 当前 / B 放慢退场轮询 16,000 / C 放慢工作核 EXIT 检查 16,000 / D 两者都放慢），只跑菱形+六段链，在 f3a254a78 原 checkout 上复用已验证二进制构建四组 AICore 镜像。
- **执行**：第 1 步 prepare 一次过（`READY: A/B/C/D, 2 cases, 4 distinct device images`，A 组重编指令区与原包一致，C a69a55da9b / D 283c8f660c）。第 2 步 24 趟（每例 L0 A→B→C→D、D→C→B→A 各 3 预热+10 正式，L2 A→B→C→D 各 2 预热+5 正式，在线 PGO）。
- **中断 1 次（README 要求注明）**：第 19/24 趟 `mpmd_diamond C l2` 进程最开始的 `cntnotify_probe 0 --identify` 30 秒超时（feedback.json 无任何执行记录）。**断点续跑一次即过**（自动跳过前 18 趟成功项），后续 19–24 全部正常——判定为偶发（C 组此前 L0 已 4 次通过 identify），非二进制问题。最终 24/24 全过，落核与 HSCB 等待目标各例一致。
- **环境**：CANN 9.3.0（1022）· Ascend960DT_966B7 · device 0（TASK_DEVICE=0）· WARNING（ASCEND_GLOBAL_LOG_LEVEL=2）· 原 venv · 工作树保持 f3a254a78，脚本取自 FETCH_HEAD @40d1e0d2f。

## 2. feedback.md 全文（回填正文）

# A6 EXIT · f3a254a780 · Ascend960DT_966B7 · device 0

单位 µs。每组每例 L0 正逆各 10 轮，L2 5 轮，差值为均值之差。
A 当前，B 放慢退场轮询，C 放慢工作核 EXIT 检查，D 两项都放慢。
AICore 指令区 A d77cddbbea、B 439e3c4c66、C a69a55da9b、D 283c8f660c

## mpmd_diamond · 落核与 HSCB 等待目标一致

| 组   | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |
| ---- | -----------------: | ----------------: | ----------------: | ---------: |
| A    |      6.859 / 8.013 |     7.436 / 7.369 |   37.193 / 37.003 |     29.757 |
| B    |      4.949 / 4.787 |     4.868 / 4.811 |   45.310 / 44.757 |     40.442 |
| C    |      4.500 / 4.627 |     4.564 / 4.635 |   31.986 / 32.022 |     27.422 |
| D    |      4.178 / 3.857 |     4.018 / 4.148 |   44.247 / 44.356 |     40.229 |

| 仅调整 | 组间差 | AICore L0 | Device L0 |  窗口外 |
| ------ | ------ | --------: | --------: | ------: |
| 退场   | B−A    |    -2.568 |    +8.116 | +10.684 |
| 退场   | D−C    |    -0.546 |   +12.262 | +12.807 |
| 工作核 | C−A    |    -2.872 |    -5.207 |  -2.335 |
| 工作核 | D−B    |    -0.850 |    -1.062 |  -0.212 |
| 两项   | D−A    |    -3.418 |    +7.054 | +10.472 |

L2 第二处交接为 t1∥t2 → t3，首末启动差取 两路 Vector。

| 组   | 核窗口 | 错峰合计 | 间隔合计 | 第一处 | 第二处 | 等待前 / 等输入 / 就绪后 / 未归属 | 首末启动差 |
| ---- | -----: | -------: | -------: | -----: | -----: | --------------------------------: | ---------: |
| A    |  7.051 |    0.275 |    5.058 |  2.638 |  2.420 |     0.000 / 2.359 / 0.061 / 0.000 |      0.299 |
| B    |  5.540 |    0.456 |    3.288 |  2.312 |  0.976 |     0.000 / 0.909 / 0.067 / 0.000 |      0.517 |
| C    |  4.394 |    0.267 |    2.300 |  1.538 |  0.762 |     0.000 / 0.706 / 0.056 / 0.000 |      0.283 |
| D    |  5.149 |    0.225 |    3.205 |  2.383 |  0.822 |     0.000 / 0.763 / 0.060 / 0.000 |      0.265 |

| 组   | L2 观察终点到设备结束 | 有效轮 |    菱形两次确认及收尾 | 有效轮 |
| ---- | --------------------: | -----: | --------------------: | -----: |
| A    |                19.803 |      5 | 0.528 / 1.784 / 0.048 |      5 |
| B    |                28.976 |      5 | 0.286 / 0.568 / 0.055 |      5 |
| C    |                20.265 |      5 | 0.214 / 0.444 / 0.049 |      5 |
| D    |                31.996 |      5 | 0.290 / 0.423 / 0.050 |      5 |

## full_wave_mix_chain · 落核与 HSCB 等待目标一致

| 组   | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |
| ---- | -----------------: | ----------------: | ----------------: | ---------: |
| A    |    13.065 / 13.186 |   13.126 / 12.988 |   43.248 / 43.349 |     30.122 |
| B    |    12.154 / 12.921 |   12.538 / 12.643 |   55.257 / 54.751 |     42.719 |
| C    |    10.691 / 10.914 |   10.802 / 10.844 |   39.473 / 39.346 |     28.671 |
| D    |    10.591 / 10.686 |   10.639 / 10.640 |   52.320 / 52.505 |     41.681 |

| 仅调整 | 组间差 | AICore L0 | Device L0 |  窗口外 |
| ------ | ------ | --------: | --------: | ------: |
| 退场   | B−A    |    -0.588 |   +12.009 | +12.597 |
| 退场   | D−C    |    -0.164 |   +12.846 | +13.010 |
| 工作核 | C−A    |    -2.323 |    -3.774 |  -1.451 |
| 工作核 | D−B    |    -1.899 |    -2.937 |  -1.038 |
| 两项   | D−A    |    -2.487 |    +9.072 | +11.559 |

L2 第二处交接为 t1 → t2，首末启动差取 t3。

| 组   | 核窗口 | 错峰合计 | 间隔合计 | 第一处 | 第二处 | 等待前 / 等输入 / 就绪后 / 未归属 | 首末启动差 |
| ---- | -----: | -------: | -------: | -----: | -----: | --------------------------------: | ---------: |
| A    | 14.144 |    7.293 |    3.419 |  0.818 |  1.359 |     0.325 / 0.856 / 0.177 / 0.000 |      1.785 |
| B    | 14.253 |    7.185 |    3.572 |  0.690 |  1.306 |     0.173 / 1.078 / 0.054 / 0.000 |      1.795 |
| C    | 12.329 |    4.791 |    4.105 |  0.955 |  1.567 |     0.722 / 0.687 / 0.157 / 0.000 |      1.155 |
| D    | 11.992 |    4.840 |    3.572 |  0.853 |  1.390 |     0.660 / 0.675 / 0.054 / 0.000 |      1.113 |

| 组   | L2 观察终点到设备结束 | 有效轮 | 菱形两次确认及收尾 | 有效轮 |
| ---- | --------------------: | -----: | -----------------: | -----: |
| A    |                19.241 |      5 |                  — |      — |
| B    |                34.534 |      5 |                  — |      — |
| C    |                18.015 |      5 |                  — |      — |
| D    |                35.021 |      5 |                  — |      — |

## 3. 黄区读数

1. **回归主因锁定：工作核在 HSCB 路径中每 384 周期复查一次 EXIT**。仅放慢它（C）就让菱形 AICore 7.436→4.564（−2.87）、链 13.126→10.802（−2.32）；D 再叠加放慢退场轮询，菱形 4.018（**已回到 12-08 基线 3.993 水平**，D−A −3.418 ≈ 本批对 12-08 的 +3.413 增量，几乎完全对上）、链 10.639（12-08 为 9.065，收回 2.85/4.42）。
2. **离线分解的"等输入"实为 EXIT 检查开销**：菱形 L2 第二处交接 2.420→0.762（C），等输入 2.359→0.706（−1.65）——工作核频繁查 EXIT 挤占了 HSCB/输入处理；链 L2 段内错峰 7.293→4.791、首末启动差 1.785→1.155——起跑分散同样源于 EXIT 检查。
3. **退场轮询放慢（B/D）的代价**：Device +8~13 µs，观察终点到设备结束 A 19.2–19.8 → B/D 29–35 µs（末核要等最多 16 µs 才发现 EXIT）。若只取 C（保持退场轮询 384+4×worker）可兼顾：AICore 收益保住大半、Device 反而最低（菱形 31.986、链 39.473）。
4. A 组正逆序基本对称（最大差 1.15，菱形 A 6.859/8.013），无顺序漂移；两组落核与 HSCB 等待目标一致，数值校验全过。

## 4. 工件

- 本地：`hscb-exitpoll-20261215/`（feedback.md、details.json、collect.log、report.log、revisions.txt、exitpoll-artifacts.tar.gz）
- 服务器（保留）：`simpler-a6-suite.HJj28fFz/build/calendar-mix-check/exit-poll/`（四组镜像、24 趟 attempt、失败趟 vangbnct 现场一并保留）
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
