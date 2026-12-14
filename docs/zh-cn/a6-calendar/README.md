# A6 日历调度 · DS4.1 Lowlat 单卡回放

本轮在同一张 A6 上运行三项检查，回填本页顶部。重点是 43 次 `proj_o_a_quant → proj_o_b` 交接的实测时间，以及其中有多少次观察到了 HSCB 等待。[A5/A6 调度对比](comparison.md) · [上游 #3605 合入版](https://github.com/hw-native-sys/simpler/commit/f979c1c8b221524588b5d4356a5c17cc39cf9cec)

## 黄区回填区

待回填。把第 2 步生成的 `$batch/feedback.md` 六行摘要贴在这里。若有失败，填执行项、首条错误和已通过的项即可。保留黄区的 `feedback.json`、`console.log`、`l2/handoffs.json` 和原始泳道，便于离线分析。

## 1. 下载和准备

从前一次能跑 A6 的 Simpler 仓库根目录开始，使用已加载 CANN 9.3、已激活 venv 的 Bash 终端。下面的命令在旧目录旁新建本次目录，复用现有 Python、CMake、Ninja 和 PTO-ISA。它只编译 HSCB 运行库、单卡用例及辅助工具。脚本核验 54C + 54V 配置所需的编译产物，运行时再核验核数。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
export a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-lowlat.XXXXXXXX")
export batch="$a6_checkout/build/lowlat"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD"
  mkdir -p "$batch/tmp"
  export TMPDIR="$batch/tmp"
  pin=$(cat pto_isa.pin)
  if git -C "$A6_PTO_CACHE" cat-file -e "$pin^{commit}" 2>/dev/null; then
    git init -q build/pto-isa
    git -C build/pto-isa fetch --no-tags --depth 1 "$A6_PTO_CACHE" "$pin"
    git -C build/pto-isa switch --detach FETCH_HEAD
  fi
  python3 tests/support/a6_calendar/lowlat.py prepare "$batch"
)
~~~

看到 `Ready ... 1159 tasks, 30171 executions, 43 projection pairs` 后，在同一终端继续。若准备被中断，可在本次目录重用相同的 `$batch` 执行 `prepare`。

## 2. 同卡运行并汇总

| 执行项 | 内容 | 核验 |
| ------ | ---- | ---- |
| `normal` | L0 连续 3 轮，每轮换 tag 并清空计数 | 每轮 30,171 条执行记录、646 个包、计数快照和复位 |
| `l2` | 单独运行 1 轮，采集泳道和依赖 | 2,233 条边、95 个同步起跑任务、43 对投影交接和 HSCB 事件 |
| `drop` | 单独运行 1 轮，保留首包，只跳过来源 1 的第一次 Mesh 通知 | 计数 87/88，缺 5,240 条 Mesh 执行记录，首批 1 至 40 个块报告超时，末尾清理完成 |

默认设备 0。在原独占终端使用已有的 `TASK_DEVICE`。有任务队列时每项各提交一次，沿用相同设备号。三个结果都保留在本次目录中。已通过项可跳过，若需重跑某项，先在黄区给该项旧目录改名留存。

~~~bash
(
  set -eo pipefail
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD"
  export TMPDIR="$batch/tmp"
  tool="$PWD/tests/support/a6_calendar/lowlat.py"
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?use an allocated A6 device}" = "$device"
  fi
  for pass in normal l2 drop; do
    if [ -f "$batch/$pass/feedback.json" ] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["passed"] else 1)' "$batch/$pass/feedback.json"; then
      continue
    fi
    if command -v task-submit >/dev/null; then
      printf -v cmd '%q ' "$(command -v python3)" "$tool" "$pass" "$batch"
      task-submit --device "$device" --env ASCEND_HOME_PATH --env ASCEND_OPP_PATH --env LD_LIBRARY_PATH --env PYTHONPATH --env ASCEND_GLOBAL_LOG_LEVEL --run "$cmd"
    else
      python3 "$tool" "$pass" "$batch"
    fi
  done
  python3 "$tool" report "$batch"
)
~~~

## 3. 怎样看结果

[任务表](../../../tests/support/a6_calendar/lowlat_1card/schedule.csv) 与上游一致，保留 1,159 个任务、2,233 条依赖、原 block 数和 1,005 个提前派发标记。[调度入口](../../../tests/support/a6_calendar/lowlat_1card/schedule.cpp) 将 MIX 从 1C2V 映射到 1C1V，Vector 取两个原始占时预算的较大值。145 个 60 或 64 块的 Vector 任务允许分批执行。95 个 `sync_start` 任务各用 20 或 32 个 MIX 块。

[单卡通信](../../../tests/support/a6_calendar/lowlat_1card/vector.cpp) 在本卡 GM 上执行 `TPUT`、`TNOTIFY` 和 `TTEST`，模拟七个对端。丢通知时各块共享一轮的超时状态。业务计算用原始角色的时长模拟，通信计入占时。结果用于分析调度与本地同步，跨卡链路延迟和模型精度另测。

[native-runner](../../../tests/support/a6_calendar/swa/runner.cpp) 在本用例的 `ChipWorker::init` 关闭在线 PGO。[L2 统计](../../../tests/support/a6_calendar/lowlat.py) 对每对任务取 O-B 的 20 个 Cube 块中最早的开始时刻，减去 O-A 的 16 个 MIX 块共 32 个执行成员中最晚的返回时刻。均值、P50、P95 都在同一轮的 43 对上统计。P95 取升序第 41 个数。

蓝区用这份图和当前 Host 代码离线排表，得到 108 个 worker、7 个 HSCB 组。43 个 O-A 的累计槽都与多前驱汇合的生产者共用，[绑定逻辑](../../../src/a5/runtime/host_build_graph/host/calendar_bind.cpp) 将这些槽留在 GM。黄区以实际 L2 为准。`hscb_waits` 统计整图的等待满足事件，`projection_hscb_pairs` 只统计 O-B 有 `hscb_wait_satisfied` 记录的交接对数。若后者为 0，按当前排表下的交接时间记录，保留这一结果。`direct_cnt_notify` 是通用等待标签，具体通路看组号和阈值。

## 蓝区验证与历史记录

蓝区在 Linux aarch64、CANN 9.3 和 PTO-ISA `b226bae3f` 上完成脱卡编译。三项用例的 callable 都已核过两类 kernel、入口参数和同步返回声明。A6 Python 测试 110 项通过，1 项可选 OR-Tools 测试跳过。原六段链准备和 callable 组装测试通过。CPU 模拟验证了正常三轮、独立一轮和漏通知时的执行记录、数据包与计数。设备时延及 HSCB 等待数据取自黄区实测。

[12 月 11 日六段链命令与交接记录](https://github.com/HaoZhang1024/simpler-a6/blob/373f24beb68bb75b0b230a553525df480d43fe89/docs/zh-cn/a6-calendar/README.md) · [六段链 L2 原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md) · [12 月 8 日七例原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)
