# A6 日历调度交接 · 七个标准用例和 Lowlat

## 本轮回填

黄区执行下方两段 Bash。完成后把 `$batch/feedback.md` 全文贴在这里。另写一行设备型号、设备号、CANN 版本和实际日志等级。原始日志、二进制和泳道留在黄区。

<!-- 本轮实测从这里开始 -->

等待 A6 实测。

<!-- 本轮实测到这里结束 -->

[性能对比和历史数据](comparison.md) · [上轮三组对照和早期回执](https://github.com/HaoZhang1024/simpler-a6/blob/14fa3d63c823736143654e45e3f30503db5a6b1c/docs/zh-cn/a6-calendar/README.md)

## 测试内容

本批采用 Simpler 主线 `aa7273519` 的日历 runtime 和 A6 54C + 54V 适配。所有用例共用一套 HSCB runtime 和 native runner。Host 根据任务依赖分配计数槽。黄区直接执行，保留现有 CANN、工具链和 Python 环境。

| 用例 | PGO | L0 预热 + 正式 | L2 预热 + 正式 | 额外采集 |
| --- | --- | --- | --- | --- |
| SWA、C2A full、C1A reindex、C1A reuse、Engram、MPMD 菱形 | 开 | 2 + 10 | 2 + 5 | 每例单独启动进程跑 2 轮，记录 Host 候选模型 |
| 六段 MIX 链 | 开 | 1 + 10 | 1 + 10 | 同上，另从 L2 提取五处交接间隔 |
| DS4.1 Lowlat 单卡占时回放 | 关 | 1 + 10 | 0 + 3 | 1 轮漏通知，核验超时和清理 |

七例保持原有 A6 输入、分块和数值校验。Lowlat 沿用 [#3605](https://github.com/hw-native-sys/simpler/pull/3605) 的任务图和占时回放，方便对照上轮。它保留 1,159 个任务、2,233 条依赖、95 个 `sync_start` 和 1,005 个提前派发标记。三轮 L2 都采全图，43 对投影交接只在汇总时筛选。[#3617 的真实模型 kernel](../../../tests/st/a5/host_build_graph/ds4_1_lowlat_1card/README.md) 属于另一套 A5 测试。

## 1. 下载并脱卡构建

在上次跑通的 A6 checkout 里打开 Bash，加载 CANN 9.3 和原 venv。命令在相邻目录下载 `calendar-cntnotify`，复用已有 PTO-ISA 缓存。新入口会重新生成当前 ABI 的 callable，检查每个 kernel 的指令对齐和签名。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-suite.XXXXXXXX") || exit 1
export a6_checkout
export batch="$a6_checkout/build/calendar-suite"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  git rev-parse HEAD
  test -f tests/support/a6_calendar/run_suite.py
  export PYTHONPATH="$PWD/python:$PWD"
  mkdir -p "$batch/tmp"
  export TMPDIR="$batch/tmp"
  pin=$(cat pto_isa.pin)
  if git -C "$A6_PTO_CACHE" cat-file -e "$pin^{commit}" 2>/dev/null; then
    git init -q build/pto-isa
    git -C build/pto-isa fetch --no-tags --depth 1 "$A6_PTO_CACHE" "$pin"
    git -C build/pto-isa switch --detach FETCH_HEAD
  fi
  python3 -c 'import ortools; print("OR-Tools", ortools.__version__)' || true
  python3 tests/support/a6_calendar/run_suite.py prepare "$batch" --jobs 4 2>&1 | tee "$batch/prepare.log"
)
~~~

看到 `Ready: 7 standard cases + Lowlat` 后执行下一段。零间隙求解使用 OR-Tools `9.15.6755`。环境缺少该版本时先采集，之后在装有该版本的环境里运行 `report` 即可补表。

## 2. 同卡执行并汇总

保持同一终端。排队执行时默认设备 0，已有独占分配时沿用 `TASK_DEVICE`。有 `task-submit` 的环境先核对下方帮助和设备参数。脚本按用例和采集等级分别提交，合计 24 趟，求解在卡外完成。

~~~bash
(
  set -eo pipefail
  cd "$a6_checkout"
  export PYTHONPATH="$PWD/python:$PWD" TMPDIR="$batch/tmp"
  tool=tests/support/a6_calendar/run_suite.py
  device="${TASK_DEVICE:-0}"
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  rc=0
  python3 "$tool" collect "$batch" --device "$device" 2>&1 | tee -a "$batch/collect.log" || rc=1
  python3 "$tool" report "$batch" --solver-seconds 20 2>&1 | tee "$batch/report.log" || rc=1
  exit "$rc"
)
~~~

- **完成或部分完成**。回填 `$batch/feedback.md`。某项缺失时，在下方附用例、阶段、第一条错误及前后各 5 行。任务中断后保留目录，重复第 2 步会跳过已通过且同版本同卡的采集。
- **只补表**。同一终端执行 `(cd "$a6_checkout" && PYTHONPATH="$PWD/python:$PWD" python3 tests/support/a6_calendar/run_suite.py report "$batch" --solver-seconds 20)`，复用已采集的数据。
- **日志位置**。七例详表在 `$batch/results/summary.md`，逐轮模型在 `$batch/results/<case>/grid.json`。Lowlat 三轮逐对间隔在 `$batch/lowlat/l2/handoffs.json`，各阶段日志在 `$batch/lowlat/{normal,l2,drop}/`。

## 蓝区已检查

- Linux aarch64、CANN 9.3.0、PTO-ISA `b226bae3f`。A5 和 A6 的 Host、AICPU、AICore 脱卡编译通过。七个标准用例和 Lowlat 共用同一份 A6 运行库和 runner，八份 callable 均通过布局检查。
- 旧 SWA 包缺少 kernel 指令对齐值，按当前设备注册要求检查时失败。将 ELF 中的对齐值写入 callable 后，八例通过同一检查。重复执行 `prepare` 可以使用本轮已有产物。
- 反汇编核对 A6 L0 和 L2，AIC、AIV 均包含 `ST_HSCB`，最终链接的设备镜像和用例包内镜像一致。Host 完整 Lowlat 图检查得到 8 组 HSCB、860 个 O-B 等待成员。
- 332 项 Python 测试及 33 个子测试、7 项 C++ 日历测试通过。覆盖 1C1V 落核、独立依赖和多前驱汇合、泳道转换、三轮统计、调度模型与结果表。

[统一入口](../../../tests/support/a6_calendar/run_suite.py) 校验共用的运行库、runner 和输入版本。[排表](../../../src/a5/runtime/host_build_graph/host/calendar_image.cpp) 只读任务与依赖，普通调用和预绑定调用共用[完成通知](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h)。[Lowlat 汇总](../../../tests/support/a6_calendar/lowlat.py) 按成员核验 HSCB 事件。硬件上的实际等待路径、校验结果和时间以上方回填为准。
