# A6 HSCB 日历调度 · 黄区交接

12 月 8 日黄区已完成七例、21 趟采集。数据对应 `019cbf428` 加黄区现场两处构建补丁。蓝区交付 `ff4f1003c` 已处理这两处，使用现有 CANN、Python 和 PTO-ISA 缓存通过脱卡组包。下面保留正式交付的复跑命令。[本轮七例与 A5 对比](comparison.md#重基后-a6-七例验收) · [黄区逐项回执](https://github.com/HaoZhang1024/simpler-a6/blob/6f11be6b65bb266c897878f6d738e59598a65e9e/docs/zh-cn/a6-calendar/README.md)

复跑采用下载版 **`ff4f1003c`**，覆盖同一套七个固定切片。运行时基于官方主线 `d99a2dcfa`，PTO-ISA pin 为 `b226bae3f`。12 月 7 日的七例数据保留为前一版基线。[12 月 7 日七例验收表](comparison.md#本仓-a6-七例验收表)

| 顺序 | 执行项 | 产出 |
| ---- | ------ | ---- |
| 1 | 在 CPU 一次构建 HSCB runtime 和七例，逐个检查 prepared | 一个批次目录 |
| 2 | 六段链先验输入、HSCB 等待和退场，随后同卡完成七例的 L0、L2 和冷 PGO | 七例逐轮日志与数值校验 |
| 3 | CPU 离线复算并汇总 | `a6-calendar-table.md` 和 `summary.md` |

七例为 SWA、C2A full、C1A reindex、C1A reuse、Engram、六段 MIX 链和均衡 MPMD 菱形。采集入口先跑六段链，再跑菱形及五个业务用例。

## 1. 复用原环境并准备七例

在黄区**上一轮已经能跑的 Simpler 目录和终端**执行。沿用该终端的 CANN 9.3.0、Python/venv、CMake、Ninja 和 OR-Tools。新目录只拉 Simpler 交付提交，脚本从该 checkout 导入 Simpler 工具。已确认七例的冻结任务、设备 C++、边界输入和参考输出与旧验收版一致，备齐的文件随仓库下载。蓝区已在原有 CANN 9.3.0 和 venv 下编出运行库、native-runner 和七例。

下面的命令会优先用当前 checkout 的 PTO-ISA 本地 Git 对象。已有其他本地镜像时，可把 `A6_PTO_CACHE` 指向它。缓存内没有新 pin 时，准备入口按交付 pin 下载对应 PTO-ISA。安装环境和原批数据保留在原位置。

~~~bash
a6_old=$(git rev-parse --show-toplevel) || exit 1
a6_rev=ff4f1003c5272df0bd3f983448d5c2c2c141888a
a6_checkout="$(dirname "$a6_old")/simpler-a6-hscb-dec08-fixed"

if [ "$(git -C "$a6_old" rev-parse HEAD)" = "$a6_rev" ]; then
  a6_checkout="$a6_old"
else
  if [ ! -e "$a6_checkout" ]; then
    git init -q "$a6_checkout" || exit 1
  fi
  if [ "$(git -C "$a6_checkout" rev-parse --show-toplevel 2>/dev/null)" = "$a6_checkout" ] &&
     ! git -C "$a6_checkout" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$a6_checkout" fetch --no-tags --depth 1 \
      https://github.com/HaoZhang1024/simpler-a6.git "$a6_rev" || exit 1
    git -C "$a6_checkout" switch --detach FETCH_HEAD || exit 1
  fi
fi

cd "$a6_checkout" || exit 1
if [ "$(git rev-parse --show-toplevel 2>/dev/null)" != "$a6_checkout" ] ||
   [ "$(git rev-parse HEAD 2>/dev/null)" != "$a6_rev" ]; then
  printf 'Expected A6 checkout %s in %s\n' "$a6_rev" "$a6_checkout" >&2
  exit 1
fi

export PYTHONPATH="$PWD/python:$PWD"
export batch="$PWD/build/hscb-limits-dec08-fixed"
mkdir -p "$batch/tmp" || exit 1
export TMPDIR="$batch/tmp"
a6_pto_pin=$(cat pto_isa.pin)
a6_pto_cache="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
if [ ! -e build/pto-isa ] && git -C "$a6_pto_cache" cat-file -e "$a6_pto_pin^{commit}" 2>/dev/null; then
  a6_isa_tmp=$(mktemp -d "$TMPDIR/pto-isa.XXXXXX") || exit 1
  git init -q "$a6_isa_tmp" || exit 1
  git -C "$a6_isa_tmp" fetch --no-tags --depth 1 "$a6_pto_cache" "$a6_pto_pin" || exit 1
  git -C "$a6_isa_tmp" switch --detach FETCH_HEAD || exit 1
  mv "$a6_isa_tmp" build/pto-isa || exit 1
fi

python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --jobs 8
~~~

准备成功应打印七行 `prepared`。本轮主线改了日历布局并更新 PTO-ISA，四份运行时产物和目标 callable 由入口在现有工具链下重建。重复执行同一批次时，复用本次已准备好的包。当前交付已同步主线的 A6 设备 include 和 native-runner 平台源码位置。

## 2. 同卡完成七例

设备 0、CANN 全局日志等级 WARNING。有 `task-submit` 的机器在提交端执行，脚本按一个用例的一趟分别申请、执行和释放。现场已有独占分卡终端时，由该终端提供 `TASK_DEVICE=0`。

~~~bash
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT

python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0 \
  --case full_wave_mix_chain --pass l0 --pass l2
python3 tests/support/a6_calendar/field_hscb.py report-chain "$batch"

python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0
~~~

六段链在 L0 与 L2 各用 1 轮预热、10 轮正式。其余六例每趟预热 2 轮，L0 正式 10 轮、L2 正式 5 轮。已有正确 L0/L2 的六段链会跳过这两趟，第二条采集命令会补它的冷 PGO，再完成其他用例。遇到失败先保留该趟 `feedback.json` 和日志，可在同一批次目录继续采其余用例。

- L0 是首个业务核开始至末个业务核结束，记录正式轮均值和 P50。Device wall 另列。六段链 L2 逐轮核对 434 次成员执行、五个 HSCB 阈值 54/162/216/324/326 和终点 434/434。
- 冷 PGO 另起进程，第一轮收集排表成本，第二轮验证缓存排表。保留 `IDEAL_TRIAL` 和 `IDEAL_BEST`。零间隙与 1 µs 各自从同批 Host 候选取最小值。1 µs 回放在有前序的组满足依赖且核可用后加一次开销。候选可改变落核和顺序，分别保留胜者及排表编号。该流程和当前 A5 的 Host 候选回放口径一致。用例规模和正式轮数按 A6 固定切片批次记录。[A5 当前测量方法](https://github.com/hw-native-sys/simpler/blob/d99a2dcfa6577adbfe9892e9ede8f853373e8e24/.claude/skills/dsv41-scheduler-benchmark/SKILL.md) · [A5 #3454 实测](https://github.com/hw-native-sys/simpler/pull/3454)

## 3. 生成表格并回填

沿用黄区已安装的 OR-Tools 9.15.6755。已有采集可以反复离线复算。

~~~bash
python3 tests/support/a6_calendar/hscb_suite_report.py "$batch/results" --solver-seconds 30
cat "$batch/results/a6-calendar-table.md"
~~~

- `a6-calendar-table.md` 为七例五列正式表，沿用前一批和 A5 #3410 的固定切片口径。PGO L0 取 AICore 正式轮均值。零间隙列取 100 ns 格点下界，1 µs 列固定实测落核和核内顺序。未证明最优的轮次保留可行上界和证明轮数。[A5 固定切片模型说明](https://github.com/hw-native-sys/simpler/pull/3410)
- `summary.md` 给出 AICore、Device 的均值/P50，HSCB 覆盖和 Host 冷 PGO 候选表。对照当前 A5 时读 Host 候选表，零间隙与 1 µs 分别记录。若一个用例产生多个排表 key，按 key 回填。六段链的五处交接见同目录的独立摘要及总报告。
- 交接回填七例 `a6-calendar-table.md` 全表、`summary.md` 中的 L0/L2 及 Cold Host 区段，再注明实测提交、设备和 CANN 版本。哪一趟缺测或失败，就附该趟的状态和首条错误。

## 本轮黄区回填

- 实测提交、设备、CANN、七例构建状态
- `a6-calendar-table.md`
- `summary.md` 中的 L0/L2 计时和 Cold Host 候选表
