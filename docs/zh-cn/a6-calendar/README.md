# A6 日历调度交接 · Lowlat HWTS 提前同步

**当前只需回填 Lowlat HWTS 的 W / L / P / E 四组报告。** 已完成采集时，直接回填现有报告。已完成 12 趟但缺报告时，按第 2 节最后的说明执行 `report`。SWA 和 C2A full 固定排表的 12 趟已通过，无需重跑。

首次执行按下方两段 Bash 操作。用同一张 A6 卡比较四组，最多 12 趟。复用 12 月 16 日八例对照的 W 组 Lowlat 包和 PTO-ISA，原目录保留。

[本轮设计和对比表](comparison.md#lowlat-hwts-提前同步) · [运行脚本](../../../tests/support/a6_calendar/hwts_compare.py) · [L2 核对脚本](../../../tests/support/a6_calendar/hwts_evidence.py) · [固定排表实测](comparison.md#固定排表对照)

## Lowlat HWTS 回填

将新目录下 `build/hwts-lowlat/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。若有错误，贴最后执行的阶段和组别、第一条报错及前后各 5 行。遇到设备超时立即停止，保留环境。详细日志、`details.json` 和泳道留在黄区。

<!-- Lowlat HWTS 回填开始 -->

待回填 `build/hwts-lowlat/feedback.md`，报告标题以「A6 Lowlat」开头。

<!-- Lowlat HWTS 回填结束 -->

## 1. 下载和准备

打开上轮完成 48 趟的 `simpler-a6-mixed.*` 仓库，使用原有 CANN 9.3.0 和 Python 3.11 虚拟环境。命令在相邻目录创建新 checkout，编译四组运行库。应用输入、业务 kernel、runner 和通信回放沿用旧包。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/mixed-suite"
  test -f "$base/matrix.json" && test -f "$base/W/lowlat/prepared/build.json" || {
    echo "Open the completed mixed-suite checkout"; exit 1
  }
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-hwts.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/hwts-lowlat"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/hwts_compare.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: W / L / P / E, Lowlat` 后，执行最后一行打印出的 `cd` 命令。四组都保留 WaitSpr，未进入屏障的依赖仍使用原来的同步通路。

## 2. 同卡采集和汇总

在新仓库运行。使用已分配的设备号，队列环境先读完帮助和规则。每个队列任务只运行一次 Lowlat 的一个阶段。L2 校验通过才继续 L0。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/hwts-lowlat"
  test -f "$out/hwts.json" || { echo "Open the prepared HWTS checkout"; exit 1; }
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" TMPDIR="$out/tmp"
  export ASCEND_GLOBAL_LOG_LEVEL=2
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  python3 -B tests/support/a6_calendar/hwts_compare.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

脚本自动生成报告。若仅在两趟之间中断，继续执行第二段会复用通过校验的记录。完整采集后如需离线汇总，在本次采集的原 checkout 根目录执行 `PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" python3 -B tests/support/a6_calendar/hwts_compare.py report "$PWD/build/hwts-lowlat" --device 0`，设备号与采集时保持一致。

| 阶段 | 顺序 | 每组预热 + 正式 | 检查内容 |
| --- | --- | ---: | --- |
| L2 | W → L → P → E | 0 + 3 | 逐核顺序、每对实际通路、108 核逐次屏障、提前发送与接收的对应关系 |
| L0 正序 | W → L → P → E | 1 + 10 | 每轮校验固定排表与绑定，统计 AICore 和 Device |
| L0 逆序 | E → P → L → W | 1 + 10 | 交换顺序，检查分批均值和合并结果 |

## 蓝区已检查

- A5 默认日历及 A6 四种运行库已编译，Lowlat 四组应用包准备、重复准备和反汇编检查通过。
- 全图 Host 试排共 1,159 个任务、30,171 个执行成员。W 的投影依赖全走 HSCB。L/P/E 的逐核顺序和屏障位置一致，预计 38 对走 HWTS，另 5 对保留 HSCB。脚本用实际 L2 判断命中位置。
- 测试覆盖通路校验、缺少信号、顺序错误、计时顺序、失败停止和复用成功项。A6 实际时延和退场情况由本轮实测确认。
