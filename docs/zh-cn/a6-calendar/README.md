# A6 日历调度交接 · SWA 和 C2A full 固定排表对照

**黄区按顺序执行两段 Bash，回填一份 `feedback.md`。** 沿用上轮 `efda0038e` 八例对照的 C/W 设备产物、实际 runner、业务二进制和输入。准备阶段只构建两份 Host 库。采集用一张 A6 卡，最多 12 趟。

[对比文档与验收条件](comparison.md) · [本轮脚本](../../../tests/support/a6_calendar/fixed_compare.py) · [上轮离线核对](https://github.com/HaoZhang1024/simpler-a6/blob/ba97f763fc1c2bc255c2a5024eb84e767d2a51b9/docs/zh-cn/a6-calendar/README.md)

## 本轮回填

把新仓库 `build/fixed-compare/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。出现“未通过固定排表校验”时保留原文。若出错且没有报告，贴用例、组别、阶段、第一条报错和前后各 5 行，若有 `A6 static calendar` 也贴首行。出现设备超时就停止，保留现场。完整日志、`details.json` 和泳道留在黄区。

<!-- 固定排表结果开始 -->

待回填。

<!-- 固定排表结果结束 -->

## 1. 下载和准备

进入上轮完成 48 趟的 `simpler-a6-mixed.*` 仓库根目录。沿用当时的 CANN 9.3.0 和 Python 3.11 虚拟环境。本段在相邻目录新建 checkout，复用本地 PTO-ISA 和 `build/mixed-suite/`，保留上轮目录。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/mixed-suite"
  test -f "$base/matrix.json" || { echo "Open the completed mixed-suite checkout"; exit 1; }
  for arm in C W; do
    for case in swa c2a_full; do
      test -f "$base/$arm/prepared/$case/prepared.json" || { echo "Missing $arm/$case"; exit 1; }
    done
  done
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-fixed.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/fixed-compare"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/fixed_compare.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: SWA + C2A full, C/W, static calendar` 后，执行最后一行打印出的 `cd` 命令进入新仓库。

## 2. 同卡执行和汇总

使用已分配的 A6 设备。在队列环境先读完 `task-submit` 的帮助和规则。保持相同终端环境和设备号。每个队列任务只运行一个用例的一个阶段。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/fixed-compare"
  test -f "$out/fixed.json" || { echo "Open the prepared simpler-a6-fixed checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/fixed_compare.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

脚本自动生成报告。普通队列中断后，在同一目录和设备继续执行第二段即可复用成功项。只重做汇总时，将最后一条 Python 命令里的 `collect` 换为 `report`，这一步只读已有样本。

## 执行顺序和已检查内容

每例先核对 L2，再跑正序和逆序 L0。C 是 HSCB 软件确认，W 是通用 HSCB 硬件等待。SWA 完成后按相同步骤测 C2A full。

| 每例阶段 | 顺序 | 每组预热 + 正式 | 脚本检查 |
| --- | --- | ---: | --- |
| L2 排表检查 | C → W | 1 + 3 | Host 排表和绑定、实际落核、核内执行顺序、HSCB 组与阈值。两组不匹配时跳过该例 L0 |
| L0 正序 | C → W | 3 + 10 | 每轮核对排表及绑定与 L2 一致，记录 AICore 和 Device |
| L0 逆序 | W → C | 3 + 10 | 再核对一次，分顺序和合并报告均值、中位数与日志行数 |

蓝区已在隔离目录编译两份 Host 库，使用上轮四份用例包完成准备和重复核验。逐文件检查确认仅替换 Host 库，C/W 的 WaitSpr 静态指令位置数仍为 0 / 24。模拟回执覆盖了 12 趟顺序、日志和数值校验、落核或阈值不同、跳过计时、断点续跑与设备失败停止。实际调度结果由本轮 A6 回填。
