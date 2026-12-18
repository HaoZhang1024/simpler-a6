# A6 日历调度交接 · Lowlat 恢复预绑定

**黄区按顺序执行两段 Bash，回填一份 `feedback.md`。** 沿用上轮 W 和 E 的程序包，仅编译 E2。W 是 HSCB + WaitSpr，E 是上轮提前发送的 HWTS，E2 在 E 的基础上恢复屏障前一行的预绑定。

[修改和验收条件](comparison.md#lowlat-恢复屏障前的预绑定) · [执行脚本](../../../tests/support/a6_calendar/prebind_compare.py) · [上轮四组实测](comparison.md#lowlat-hwts-提前同步)

## 本轮回填

将新仓库 `build/prebind-lowlat/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。若未生成报告，贴阶段、组别、第一条错误和前后各 5 行。若出现设备超时则停止，保留现场。原始泳道与 `details.json` 留在黄区。

<!-- Lowlat 预绑定回填开始 -->

等待 W / E / E2 实测。

<!-- Lowlat 预绑定回填结束 -->

## 1. 下载和准备

在已跑完 W/L/P/E 的 `simpler-a6-hwts.*` 仓库根目录执行。使用上轮 CANN 9.3.0 和 Python 3.11 虚拟环境。命令会创建相邻的新仓库，复用原 PTO-ISA、Lowlat 任务图、输入、runner 和业务 kernel。原目录保留。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/hwts-lowlat"
  test -f "$base/hwts.json" || { echo "Open the completed W/L/P/E checkout"; exit 1; }
  for arm in W E; do
    test -f "$base/$arm/prepared/build.json" || { echo "Missing $arm package"; exit 1; }
  done
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-prebind.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/prebind-lowlat"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/prebind_compare.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: W / E / E2, Lowlat prebinding` 后，执行最后一行打印的 `cd` 命令。

## 2. 同卡采集并汇总

在新仓库执行。使用已分配的 A6 设备。队列环境先读完帮助和规则。每个队列任务只运行一组 Lowlat 的一个阶段。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/prebind-lowlat"
  test -f "$out/hwts.json" || { echo "Open the prepared prebinding checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/prebind_compare.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

共 9 趟，关闭在线 PGO。普通队列中断后在原目录同卡续跑，可复用通过校验的结果。仅需重新汇总时用相同设备号，将最后一条 Python 命令的 `collect` 换为 `report`。

| 阶段 | 顺序 | 每组预热 + 正式 | 自动检查 |
| --- | --- | --- | --- |
| L2 | W → E → E2 | 0 + 3 | 逐核顺序、共同交接位置、提前信号和对应等待，报告 E2 实际预绑定行数和从窗口发送信号的行数 |
| L0 正序 | W → E → E2 | 1 + 10 | Host 排表与绑定、数值、AICore 与 Device |
| L0 逆序 | E2 → E → W | 1 + 10 | 交换顺序，分别比较 E2−E、E2−W |

## 蓝区已检查

- 完整 Lowlat 排表中，恢复的 1,018 行全部位于屏障前一行，包含 608 行 O-A。接收行保持独立。已逐行核对 30,171 个执行成员和 38 处屏障的相对位置。
- 新版 A6 三种 HWTS 运行库和 A5 默认日历均已编译。原 W/E 与新版 E2 的打包、反汇编及重复准备校验通过。已用模拟记录验证提前信号、窗口标记、顺序变化、复用和错误处理。
- 8,913 是 Host 允许使用窗口的行数。L2 实际执行数由设备回执确认，按原样回填即可。
