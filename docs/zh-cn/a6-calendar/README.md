# A6 日历调度交接 · HWTS 四项独立对照

**本轮只执行第 1 节的一段 Bash。** 从上次全图 HWTS 的目录启动，脚本创建新目录，准备各组程序，自动跑完六段链和 Lowlat。原包保留。请将最后生成的 `build/hwts-factors/feedback.md` 全文贴在下方。

[上次结果和本轮比较方法](comparison.md#a6-hwts-四项独立对照) · [运行脚本](../../../tests/support/a6_calendar/hwts_factors.py) · [L2 检查](../../../tests/support/a6_calendar/full_hwts_evidence.py)

## 本轮回填

附 CANN 版本、是否中断。脚本完成六段链会先生成一份报告，Lowlat 完成后会更新该文件。报错时贴已生成的报告、阶段、组别、首条错误及前后各 5 行。设备超时立即停止并保留现场。原始 L2、`details.json`、`factors.json` 和日志留在黄区。

<!-- 四项独立对照回填开始 -->

等待 A6 实测。

<!-- 四项独立对照回填结束 -->

## 1. 在上次跑完 15 趟的仓库执行

进入上轮 `simpler-a6-full.*` 仓库，启用原有 CANN 9.3.0 和 Python 3.11 环境。沿用上次的设备 0，其他已分配设备使用实际 `TASK_DEVICE`。脚本优先使用任务队列，独占卡环境需事先设置 `TASK_DEVICE`。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/full-calendar"
  test -f "$base/full.json" && test -f "$base/F/lowlat/prepared/build.json" &&
    test -f "$base/F/prepared/full_wave_mix_chain/prepared.json" || {
    echo "Open the completed full-calendar checkout"; exit 1
  }
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select the allocated A6 device}" = "$device"
  fi
  python3 -c 'import sys; print(sys.executable, sys.version)'
  command -v bisheng
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-factors.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  out="$PWD/build/hwts-factors"
  mkdir -p "$out/tmp"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" TMPDIR="$out/tmp"
  export ASCEND_GLOBAL_LOG_LEVEL=2
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  test -z "$(git -C build/pto-isa status --porcelain)"
  driver=tests/support/a6_calendar/hwts_factors.py
  python3 -Bu "$driver" prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  python3 -Bu "$driver" collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
  echo "Report: $out/feedback.md"
)
~~~

出现 `READY: chain B/F/S/I, Lowlat B/F/V/I/R` 后，脚本自动继续上卡。两张图共 27 趟，每趟一个用例、一个组、一个级别。在线 PGO 关闭，每张图先验 L2，再跑正反两批 L0。

| 用例 | L2 顺序 | L0 正序 / 逆序 | 每组 L2 预热 + 正式 | 每批 L0 预热 + 正式 |
| --- | --- | --- | ---: | ---: |
| 六段 MIX 链 | B → F → S → I | BFSI / ISFB | 2 + 10 | 3 + 10 |
| Lowlat | B → F → V → I → R | BFVIR / RIVFB | 0 + 3 | 1 + 10 |

## 2. 蓝区已准备的内容

- B 复用上轮 F 原包，F 为本次重新编译、关闭四项改动的基准。比较 B、F 可以看到重新构建和本批环境的影响。
- S 恢复 START 前的整核预绑定，I 开启 kernel 指令预取，R 每 16 次 Record 检查一次进度时钟，V 使用 V0 模拟时长。四项分别与 F 对比。
- 蓝区已用 CPU 和 CANN 编译并打包，核对了改动文件范围、HWTS 和 WaitSpr 指令、I 组的 PRELOAD 指令。自动流程已进行脱卡测试。A6 实机性能以本次回填为准。

## 3. 中断恢复与离线汇总

仅当两趟之间中断时，在终端打印的**新仓库**中执行下方命令，保持设备和环境相同。已完成的记录会重新校验并复用。若单趟内部失败，保留目录和日志，先回填错误。全部跑完后，把最后一行的 `collect` 换成 `report` 可离线汇总。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/hwts-factors"
  test -f "$out/factors.json"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" TMPDIR="$out/tmp"
  export ASCEND_GLOBAL_LOG_LEVEL=2
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  python3 -Bu tests/support/a6_calendar/hwts_factors.py collect "$out" --device "${TASK_DEVICE:-0}" 2>&1 | tee -a "$out/collect.log"
)
~~~
