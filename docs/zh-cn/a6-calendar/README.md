# A6 日历调度交接 · 1C1V MIX 修复验证

## 本轮回填

按下面两段 Bash 执行。先验证六段链 L0、L2 和 HSCB 终点。通过后，同一段命令会接着跑完七个标准用例和 Lowlat，复用已采集的六段链数据。

- 跑完后把 `$batch/feedback.md` 贴在这里，注明设备号、型号、CANN 版本和日志等级。
- 如果六段链失败，就在这里贴版本、失败阶段、第一条报错及前后 5 行。若有 `A6 HSCB:`、`lane reported` 或 `retirement`，各附第一行。脚本在失败处停止，保留采集目录。
- 旧批次 `a4b23a4e1` 的二进制包含错误的 MIX 读取逻辑。本次从第 1 步开始，沿用 CANN、venv 和 PTO-ISA 缓存，使用新的运行库和输出目录。

<!-- 本轮实测从这里开始 -->

等待 A6 实测。

<!-- 本轮实测到这里结束 -->

[故障定位与性能对比](comparison.md) · [a4b23a4e1 黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/5399f8ecbb30f98bd1bf125cc80179fe05f54061/docs/zh-cn/a6-calendar/README.md)

## 测试内容

本批采用 Simpler 主线 `aa7273519` 的日历 runtime 和 A6 54C + 54V 适配。所有用例共用一套 HSCB runtime 和 native runner。Host 根据任务依赖分配计数槽。黄区直接执行，保留现有 CANN、工具链和 Python 环境。

| 用例 | PGO | L0 预热 + 正式 | L2 预热 + 正式 | 额外采集 |
| --- | --- | --- | --- | --- |
| SWA、C2A full、C1A reindex、C1A reuse、Engram、MPMD 菱形 | 开 | 2 + 10 | 2 + 5 | 每例单独启动进程跑 2 轮，记录 Host 候选模型 |
| 六段 MIX 链 | 开 | 1 + 10 | 1 + 10 | 同上，另从 L2 提取五处交接间隔 |
| DS4.1 Lowlat 单卡占时回放 | 关 | 1 + 10 | 0 + 3 | 1 轮漏通知，核验超时和清理 |

七例保持原有 A6 输入、分块和数值校验。Lowlat 沿用 [#3605](https://github.com/hw-native-sys/simpler/pull/3605) 的任务图和占时回放，方便对照上轮。它保留 1,159 个任务、2,233 条依赖、95 个 `sync_start` 和 1,005 个提前派发标记。三轮 L2 都采全图，43 对投影交接只在汇总时筛选。[#3617 的真实模型 kernel](../../../tests/st/a5/host_build_graph/ds4_1_lowlat_1card/README.md) 属于另一套 A5 测试。

## 1. 下载修复版，先构建运行库和六段链

在上次跑通的 A6 checkout 里打开 Bash，加载 CANN 9.3 和原 venv。命令在相邻目录下载 `calendar-cntnotify`，复用已有 PTO-ISA 缓存。新入口会重新生成当前 ABI 的 callable，检查每个 kernel 的指令对齐和签名。

~~~bash
a6_old=$(git rev-parse --show-toplevel)
a6_checkout=$(mktemp -d "$(dirname "$a6_old")/simpler-a6-suite.XXXXXXXX") || exit 1
export a6_checkout
export batch="$a6_checkout/build/calendar-mix-check"
export A6_PTO_CACHE="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
export PATH="${VIRTUAL_ENV:?activate the existing venv}/bin:$PATH"
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
(
  set -eo pipefail
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$a6_checkout"
  cd "$a6_checkout"
  git rev-parse HEAD
  git grep -q 'MixLeaderWaitsForPeerOrdinalInInlineAndTableRows' -- tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar.cpp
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
  python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --host-arch "$(uname -m)" \
    --six-stage-only --jobs 4 2>&1 | tee "$batch/prepare-chain.log"
)
~~~

看到 `full_wave_mix_chain: 6 references, prepared` 后执行下一段。零间隙求解使用 OR-Tools `9.15.6755`。环境缺少该版本时先采集，之后在装有该版本的环境里运行 `report` 即可补表。

## 2. 验证六段链，通过后自动完成全套采集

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
  chain=tests/support/a6_calendar/field_hscb.py
  python3 "$chain" collect "$batch" --device "$device" --case full_wave_mix_chain \
    --pass l0 --pass l2 2>&1 | tee -a "$batch/collect-chain.log"
  python3 "$chain" report-chain "$batch" 2>&1 | tee "$batch/report-chain.log"
  cat "$batch/results/full_wave_mix_chain/rebase-summary.md"
  python3 "$tool" prepare "$batch" --jobs 4 2>&1 | tee "$batch/prepare.log"
  rc=0
  python3 "$tool" collect "$batch" --device "$device" 2>&1 | tee -a "$batch/collect.log" || rc=1
  python3 "$tool" report "$batch" --solver-seconds 20 2>&1 | tee "$batch/report.log" || rc=1
  exit "$rc"
)
~~~

- **完成或部分完成**。回填 `$batch/feedback.md`。某项缺失时，在下方附用例、阶段、第一条错误及前后各 5 行。队列中断时，重复第 2 步会跳过已通过且同版本同卡的采集。设备超时则先回填。
- **只补表**。同一终端执行 `(cd "$a6_checkout" && PYTHONPATH="$PWD/python:$PWD" python3 tests/support/a6_calendar/run_suite.py report "$batch" --solver-seconds 20)`，复用已采集的数据。
- **日志位置**。七例详表在 `$batch/results/summary.md`，逐轮模型在 `$batch/results/<case>/grid.json`。Lowlat 三轮逐对间隔在 `$batch/lowlat/l2/handoffs.json`，各阶段日志在 `$batch/lowlat/{normal,l2,drop}/`。

## 蓝区检查

- 在 1C1V CPU 运行测试中复现了旧版首次 MIX 汇合读取空指针的问题。修正后原测试和序号边界测试通过，覆盖默认计数和两种 GM 读取方式。
- Linux aarch64、CANN 9.3.0 下重新编译 A5、A6，核对 A6 L0 和 L2 产物都含 `ST_HSCB`，六段链脱卡打包通过。333 项 Python 测试及 33 个子测试通过。
- [执行入口](../../../tests/support/a6_calendar/run_suite.py) 会核验同一版本、同一运行库和设备。任一采集失败即停止后续派发。[回归测试](../../../tests/ut/cpp/a5/runtime/host_build_graph/test_hbg_a6_calendar.cpp) 覆盖行内和查表两种同步序号。
