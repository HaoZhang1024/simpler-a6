# A6 日历调度交接 · 全图 HWTS

**本轮在同一张 A6 卡上先跑六段 MIX 链，再跑 Lowlat，按下方两段 Bash 执行。** 脚本自动提交 15 趟，核对数据并生成一份报告。蓝区已编译 Host、AICPU 和 AICore，完成五个包的脱卡准备，核对过两张图的静态排表。

[对照设计和静态结果](comparison.md#a6-全图-hwts-对照) · [执行脚本](../../../tests/support/a6_calendar/full_calendar.py) · [L2 核对脚本](../../../tests/support/a6_calendar/full_hwts_evidence.py) · [上轮预绑定结果](comparison.md#lowlat-恢复屏障前的预绑定)

## 本轮回填

把新目录下 `build/full-calendar/feedback.md` 全文贴到这里，附 CANN 版本和中断情况。脚本完成六段链后先保存一次，Lowlat 完成后更新同一份报告。遇到设备超时立即停下，保留现场。若中途报错，贴已生成的报告、最后执行的用例和组别、第一条报错及前后各 5 行。原始日志、`details.json` 和泳道留在黄区。

<!-- 全图 HWTS 回填开始 -->

等待 A6 实测。

<!-- 全图 HWTS 回填结束 -->

## 1. 下载和准备

打开 12 月 16 日完成 48 趟的 `simpler-a6-mixed.*` 仓库，启用当时的 CANN 9.3.0 和 Python 3.11 虚拟环境。这一步从 `build/mixed-suite/W` 复用六段链、Lowlat 的输入、业务 kernel 和 runner，并复用 W 的原版 Lowlat 运行库。脚本在相邻目录下载新代码，仅为 D、F 编译运行库。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/mixed-suite"
  test -f "$base/matrix.json" && test -f "$base/W/lowlat/prepared/build.json" && \
    test -f "$base/W/prepared/full_wave_mix_chain/prepared.json" || {
    echo "Open the completed mixed-suite checkout"; exit 1
  }
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-full.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/full-calendar"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/full_calendar.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: six-stage D/F, Lowlat W/D/F` 后，执行最后一行打印的 `cd` 命令，进入新目录。

## 2. 同卡执行和汇总

在新目录执行。使用已分配的设备号，沿用队列要求。每个任务只跑一个用例的一组、一个阶段。两张图都关闭在线 PGO。每张图先通过 L2 的正确性和排表检查，再跑两批 L0。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/full-calendar"
  test -f "$out/full.json" || { echo "Open the prepared HWTS checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/full_calendar.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

| 用例 | L2 顺序 | L2 每组预热 + 正式 | L0 正序、逆序 | L0 每组每批预热 + 正式 |
| --- | --- | ---: | --- | ---: |
| 六段 MIX 链 | D → F | 2 + 10 | D → F，F → D | 3 + 10 |
| Lowlat | W → D → F | 0 + 3 | W → D → F，F → D → W | 1 + 10 |

W 是之前的混合计数基准。D 和 F 都让剩余业务依赖直接走 HSCB，F 开启全图 HWTS。重点看 F−D 的两批 AICore L0 差值，再看 F−W。报告同时列出六段链的五处间隔、Lowlat 全卡空白、预绑定和 43 对投影交接。

若只在两趟之间中断，在同一新目录、同一设备上再次执行第二段即可复用已通过校验的数据。全部跑完后，把第二段的 `collect` 改成 `report` 可离线重新汇总。
