# A6 HSCB 日历调度 · 六段链 L2 黄区交接

12 月 11 日黄区六段链 L2 已完成，10 个正式轮全部通过。设备运行版本为 `6c1a7e3a1`，原工具的 HSCB 事件导出遗漏已在 `bcbae1bf7` 修复。黄区已用现场补丁完成导出并保存全量结果。下文保留执行和离线复现方法。[本次数据及与上轮对比](comparison.md#12-月-11-日-a6-六段链-l2) · [黄区完整回执](https://github.com/HaoZhang1024/simpler-a6/blob/5738ff2a4/docs/zh-cn/a6-calendar/README.md) · [导出修复](https://github.com/HaoZhang1024/simpler-a6/commit/bcbae1bf73b3eb3e5b39df33f0bf70dd2dce3e25)

12 月 11 日本轮实测代码固定为 **`6c1a7e3a1`**，已合入主线 `95686e481`。A6 继续采用 54C+54V、HSCB 任务交接和 CntNotify 启停。PTO-ISA 仍固定为 `b226bae3f`。蓝区已用原 CANN 9.3 和 Python 环境脱卡编译运行库、native-runner 和六段链。12 月 8 日的七例验收表和原始回执仍可查看。[六段链与七例历史结果](comparison.md) · [上一轮黄区回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

## 本轮同步的相关主线改动

| 主线改动 | 这轮关注的行为 |
| -------- | -------------- |
| #3490、#3506、#3510、#3526 | 日历 lane 内调用业务核，复用预取的函数入口和 Host 已知的 wait/MIX 信息，减少后继封装过程中的 GM 读取 |
| #3446、#3514 | 表打包到执行镜像，Graph 在 START 前展开为连续 lane，执行镜像与 profiling 区域各自持有 |
| #3440、#3536 | eager Calendar 可以在普通执行中训练 PGO，Worker 有单独的 PGO 开关。本轮使用默认 PGO |
| #3518、#3519、#3467 | callable 尊重 ELF .text 对齐，寄存器初始化重构，平台通信默认构建项调整 |
| #3540 | Scheduler View 按前驱收尾、后继准备和等待输入归属同核交接，互斥分项之和与交接时长对应 |

A6 随主线更新了 1C1V 落核和簇内 MIX 汇合、HSCB 分组和 GM 回退，并从独立的执行区读取终点水位。重建的 callable 保留 ELF 对齐和同步返回声明。A6 RDMA 能力按原平台配置，Host 构建沿用原 CANN 环境。[上游同步范围](https://github.com/hw-native-sys/simpler/compare/d99a2dcfa...95686e481de4877a76174f8b1523453d7844ce17) · [Scheduler View 分项说明](https://github.com/hw-native-sys/simpler/pull/3540) · [A6 合入提交](https://github.com/HaoZhang1024/simpler-a6/commit/6c1a7e3a108956de382922ee3f222de70dc1d619)

## 1. 在已有环境准备六段链

从上一轮已经能跑 A6 的终端和 checkout 执行，沿用 CANN、Python/venv、CMake 和 Ninja。PTO-ISA 使用上一轮同 pin 的本地 Git 仓，其他现成镜像可通过 `A6_PTO_CACHE` 传入。若本地没有该 pin，准备入口按 pin 获取。命令在旧 checkout 旁保留本次源码和构建。沿用上轮 venv 中的 CMake 和 Ninja，保持其 bin 目录在 PATH 前面。AICore 构建要求 CMake 3.20 或更新版本。

~~~bash
a6_old=$(git rev-parse --show-toplevel) || exit 1
a6_rev=6c1a7e3a108956de382922ee3f222de70dc1d619
a6_checkout="$(dirname "$a6_old")/simpler-a6-hscb-dec11-l2"
if [ "$(git -C "$a6_old" rev-parse HEAD)" = "$a6_rev" ]; then
  a6_checkout="$a6_old"
else
  if [ ! -e "$a6_checkout" ]; then
    git init -q "$a6_checkout" || exit 1
  fi
  if [ "$(git -C "$a6_checkout" rev-parse --show-toplevel 2>/dev/null)" = "$a6_checkout" ] &&
     ! git -C "$a6_checkout" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$a6_checkout" fetch --no-tags --depth 1       https://github.com/HaoZhang1024/simpler-a6.git "$a6_rev" || exit 1
    git -C "$a6_checkout" switch --detach FETCH_HEAD || exit 1
  fi
fi
cd "$a6_checkout" || exit 1
test "$(git rev-parse --show-toplevel)" = "$a6_checkout" && test "$(git rev-parse HEAD)" = "$a6_rev" || exit 1
export PYTHONPATH="$PWD/python:$PWD"
export batch="$PWD/build/hscb-dec11-l2"
mkdir -p "$batch/tmp" || exit 1
export TMPDIR="$batch/tmp"
a6_pin=$(cat pto_isa.pin)
a6_cache="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
if [ ! -e build/pto-isa ] && git -C "$a6_cache" cat-file -e "$a6_pin^{commit}" 2>/dev/null; then
  a6_stage=$(mktemp -d "$TMPDIR/pto-isa.XXXXXX") || exit 1
  git init -q "$a6_stage" || exit 1
  git -C "$a6_stage" fetch --no-tags --depth 1 "$a6_cache" "$a6_pin" || exit 1
  git -C "$a6_stage" switch --detach FETCH_HEAD || exit 1
  mv "$a6_stage" build/pto-isa || exit 1
fi
python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --six-stage-only
~~~

看到 `full_wave_mix_chain: 6 references, prepared` 后，进入上卡步骤。

## 2. 跑一趟六段链 L2

设备 0，WARNING，预热 1 轮、正式 10 轮。机器有 `task-submit` 时在提交端执行。现场使用独占终端时，由终端提供 `TASK_DEVICE=0`。统计和泳道导出在占卡结束后执行。

~~~bash
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0   --case full_wave_mix_chain --pass l2
python3 tests/support/a6_calendar/field_hscb.py report-chain "$batch"
~~~

## 3. 从已采集的 L2 离线导出分项

从上面的实测 checkout 执行。导出使用含修复的脚本，读取同一个批次的 raw trace 和 deps.json。

~~~bash
a6_export="$(dirname "$PWD")/simpler-a6-hscb-dec11-export"
a6_export_rev=bcbae1bf73b3eb3e5b39df33f0bf70dd2dce3e25
if [ ! -e "$a6_export" ]; then
  git fetch --no-tags --depth 1 https://github.com/HaoZhang1024/simpler-a6.git "$a6_export_rev" || exit 1
  git worktree add --detach "$a6_export" FETCH_HEAD || exit 1
fi
test "$(git -C "$a6_export" rev-parse HEAD)" = "$a6_export_rev" || exit 1
PYTHONPATH="$a6_export/python:$a6_export" \
  python3 "$a6_export/tests/support/a6_calendar/field_hscb.py" report-chain "$batch" --handoffs
cat "$batch/results/full_wave_mix_chain/rebase-summary.md"
~~~

## 本轮回填（已完成）

实测报告、代表泳道和逐条记录均已生成。完整数值已回填到本页顶部链接的原始回执。报告覆盖以下内容。

| 统计表 | 字段 |
| ------ | ---- |
| 真机验收 | 数值、每轮 434 次成员执行、五个 HSCB 阈值、434/434 终点、落核形状 |
| 六段与五条依赖边 | 最慢成员、阶段跨度、段内错峰、前段末次返回到后段首核、后继各成员放行延迟 P50/P95、五处空白合计 |
| #3540 同核交接分项 | 按同核前后任务分组，统计样本数、间隔均值/P50/P95、前驱收尾、后继准备、等输入、其他及未归属。另给最长样本的 task/block、worker 和事件数 |

报告从正式轮中选择最接近核窗口中位数的一轮生成 `swimlane-L2-run*.json`。全部同核交接明细在 `l2-handoffs.json`，原始 trace 留在批次目录。若采集或导出失败，贴 `feedback.json` 的首个错误或转换报错，以及已有摘要。上轮基准五处段间空白合计 **3.548 µs**，段内错峰 **5.183 µs**，L2 核窗口 **12.658 µs**。[12 月 8 日逐边回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md#6-六段链分解对比前版与-011)
