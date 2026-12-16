# A6 日历调度交接 · CntNotify、HSCB 软件确认、HSCB WaitSpr

**本轮只测菱形和六段 MIX 链，按下方两段 Bash 执行。** 从上轮 `f3a254a78` 用例目录开始，在相邻目录检出新版运行库。脚本直接使用上轮两例的 runner、输入、参考输出、callable 和 C 组软件确认包。保留原 checkout 与 EXIT 四组数据。

## 本轮回填

将 `$ws_out/feedback.md` 全文贴在这里，附设备号、型号、CANN 版本、是否有中断。如果失败，回填组别、用例、阶段、第一条报错及前后 5 行。若有 `A6 WaitSpr:`、`A6 HSCB:`、`lane reported`、`retirement`，各附第一行。详细日志与泳道保留在黄区。

<!-- N C W 回填开始 -->

等待 A6 实测。

<!-- N C W 回填结束 -->

## 三组有什么区别

| 组 | 前驱完成 | 后继等待 | 用途 |
| --- | --- | --- | --- |
| N | A6 CntNotify INC | 读取业务计数阈值 | A5 式调度在 A6 的同卡基准 |
| C | HSCB Record | 轮询本核 SCB0，工作核 EXIT 复查门槛 16 µs | 复用上轮已验证的 C 镜像，本轮重新计时 |
| W | 全部业务完成走 HSCB Record | 普通 HSCB Wait + 本核 `WAIT_SPR.S` | 测量硬件等待在两张图上的效果 |

三组保留现有的整图 START/EXIT 和 MIX 簇内 SSBUF 协同。W 对业务依赖禁用 GM、CntNotify 回退。组初始化和终点控制仍可轮询，采用与 C 一致的 16 µs 工作核 EXIT 复查门槛。终点 GM 水位供 AICPU 观察。W 当前仅用于已验证的同步任务图，硬件等待期间没有 Scalar 轮询超时检查。缺失 Record 的异常恢复尚待独立验证，本轮只运行正常输入。若出现设备超时，停止该批，保留现场并回填。

## 1. 下载和脱卡准备

在原来完成 EXIT 四组的 `f3a254a78` checkout 打开 Bash，加载相同 CANN 9.3 和 venv。目录应有 `build/calendar-mix-check/exit-poll/arms/C/`。脚本复用原 PTO-ISA Git 对象，构建 N、W 的 Host、AICPU、AICore 和 dispatcher。无需重新生成业务 kernel 或构建 PyPTO。

~~~bash
ws_base=$(git rev-parse --show-toplevel)
export ws_batch="$ws_base/build/calendar-mix-check"
ws_repo=$(mktemp -d "$(dirname "$ws_base")/simpler-a6-waitspr.XXXXXXXX") || exit 1
export ws_repo
export ws_out="$ws_repo/build/waitspr-run"
export PATH="${VIRTUAL_ENV:?activate the original venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  test -n "$ws_repo"
  for case in mpmd_diamond full_wave_mix_chain; do
    for prefix in prepared exit-poll/arms/C; do
      test -f "$ws_batch/$prefix/$case/prepared.json" || { echo "Missing $ws_batch/$prefix/$case/prepared.json"; exit 1; }
    done
  done
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$ws_repo"
  cd "$ws_repo"
  git rev-parse HEAD
  test -f tests/support/a6_calendar/waitspr.py
  export PYTHONPATH="$PWD/python:$PWD"
  mkdir -p "$ws_out/tmp"
  export TMPDIR="$ws_out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$ws_base/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/waitspr.py prepare "$ws_out" "$ws_batch" 2>&1 | tee "$ws_out/prepare.log"
)
~~~

看到 `READY: N / C / W, diamond and six-stage chain` 后执行第 2 步。应有三份不同的设备指令区摘要，W 的 `waitspr_sites` 大于 0，N、C 均为 0。准备完成的组可复用。

## 2. 同卡执行和离线汇总

保持同一终端和已分配的设备。每趟只有一个用例的一次调用。脚本先在每例验证 N、C、W 的 L2，每组预热 2 轮、正式 5 轮。随后每例按 N→C→W、W→C→N 做两段独立 L0，每段 3 轮预热、10 轮正式。共 18 趟，默认 PGO 开启。首项失败停止，队列中断后可复用同版本、同卡的成功项。

~~~bash
(
  set -eo pipefail
  cd "${ws_repo:?run step 1 first}"
  export PYTHONPATH="$PWD/python:$PWD" TMPDIR="$ws_out/tmp"
  tool=tests/support/a6_calendar/waitspr.py
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  python3 -B "$tool" collect "$ws_out" --device "$device" 2>&1 | tee -a "$ws_out/collect.log"
  python3 -B "$tool" report "$ws_out" --device "$device" 2>&1 | tee "$ws_out/report.log"
)
~~~

只补汇总时，在同一终端执行 `(cd "$ws_repo" && PYTHONPATH="$PWD/python:$PWD" python3 -B tests/support/a6_calendar/waitspr.py report "$ws_out" --device "${TASK_DEVICE:-0}")`。逐轮明细在 `$ws_out/details.json`，运行记录在 `$ws_out/runs/<用例>/<组>/<阶段>/`。

## 蓝区已检查

- A5 默认日历、A6 N 和 W 的 Host、AICPU、AICore 编译通过。C 使用上轮软件确认包。三组两例的实际打包和重复准备均通过。最终链接镜像中，W 有 24 处 `WAIT_SPR`，N 和 C 为 0。这是静态指令位置数。
- 严格绑定测试覆盖菱形、六段链、多前驱、超组数、完成声明缺失和不可达阈值。模拟回执检查了 18 趟顺序、失败停止、断点续跑、设备一致性与汇总。
- 本轮收集数值校验、L0 核窗口和 Device、L2 分段、等待满足事件和终点观测。若实际落核或两组 HSCB 等待目标不一致，汇总会标明并省略组间差值。

[性能对比与设计](comparison.md) · [上轮 EXIT 结果](https://github.com/HaoZhang1024/simpler-a6/blob/0f24f0062bcac6ba8d01995b55ec11676c9932ba/docs/zh-cn/a6-calendar/README.md) · [本次测试入口](../../../tests/support/a6_calendar/waitspr.py)
