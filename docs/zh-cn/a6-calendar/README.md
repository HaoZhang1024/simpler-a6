# A6 日历调度交接 · Lowlat 和七个标准用例

**黄区执行下方两段 Bash，最后只回填一份 `feedback.md`。** 第一段在 CPU 上准备，第二段使用一张 A6 卡。优先完成 Lowlat，随后运行 SWA、C1A reuse 和其余五例。沿用 12 月 15 日的八例输入和业务二进制。

## 本轮回填

把新目录下 `build/mixed-suite/feedback.md` 全文放在这里，另附 CANN 版本和是否有中断。出错时贴用例、组、阶段、第一条报错及前后各 5 行。若有超时，保留设备状态和现场，停在该项。原始泳道、日志和 `details.json` 留在黄区。

<!-- 本轮结果开始 -->

等待 A6 实测。

<!-- 本轮结果结束 -->

## 1. 下载和准备

进入上次完成八例和 EXIT 实验的 `simpler-a6-suite.*` 仓库，使用原来的 Python 环境、CANN 9.3.0 和 OR-Tools 9.15.6755。仓库下应有 `build/calendar-mix-check/prepared/`、`build/calendar-mix-check/lowlat/prepared/` 和 `build/pto-isa/`。命令在相邻目录新建 checkout，原目录保留。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/calendar-mix-check"
  test -f "$base/lowlat/prepared/build.json" && test -f "$base/prepared/swa/prepared.json" || {
    echo "Open the original eight-case checkout with build/calendar-mix-check"
    exit 1
  }
  test -d "$old/build/pto-isa/.git" || git -C "$old/build/pto-isa" rev-parse --git-dir
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-mixed.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  export ASCEND_GLOBAL_LOG_LEVEL=2
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  out="$PWD/build/mixed-suite"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B -c 'import grid_bounds as g; assert g._optional_solver() is not None, "Activate the original OR-Tools 9.15.6755 environment"; print("Replay tasks", [len(g._frozen_replay_operations(c)[1]) for c in ("swa","c1a_reuse","c1a_reindex","c2a_full","engram")])'
  python3 -B tests/support/a6_calendar/mixed_suite.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: 3 runtimes, 24 packages, Lowlat + 7 standard cases` 后，执行最后一行打印出的 `cd` 命令进入新仓库。检查 N、C 的 `waitspr_sites` 都是 0，W 大于 0。

## 2. 同卡采集与汇总

在新仓库执行。使用原有队列分配的设备号。使用 `task-submit` 时先读完帮助和规则，每个任务只运行一个用例的一个阶段。脚本会检查已完成项，普通队列中断后在同一目录、同一张卡继续。若发生设备错误，先回填报错。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/mixed-suite"
  test -f "$out/matrix.json" || { echo "Open the prepared simpler-a6-mixed checkout"; exit 1; }
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" TMPDIR="$out/tmp"
  export ASCEND_GLOBAL_LOG_LEVEL=2
  unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
  device="${TASK_DEVICE:-0}"
  tool=tests/support/a6_calendar/mixed_suite.py
  if command -v task-submit >/dev/null; then
    task-submit --help || true
    task-submit --skill
  else
    test "${TASK_DEVICE:?select an allocated A6 device}" = "$device"
  fi
  python3 -B "$tool" collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
  python3 -B "$tool" report "$out" --device "$device" 2>&1 | tee "$out/report.log"
)
~~~

`DONE: 48 passes` 表示采集完成。模型在 CPU 上计算。若只需补汇总，在新仓库用同一设备号执行第二段中的环境设置和最后一条 `report` 命令。报告里出现落核变化、等待目标变化或覆盖不足，按原样回填。

## 测试范围

| 组 | 计数与等待 | 核对重点 |
| --- | --- | --- |
| N | CntNotify INC 和读阈值 | 计数槽绑定完整，L2 无 HSCB 等待 |
| C | 通用 HSCB 选链，软件轮询 SCB0 | 记录实际 HSCB 覆盖和等待目标 |
| W | 同一选链，已绑定 HSCB 的业务等待使用 WaitSpr | C/W 保留相同 GM 路径和控制检查间隔，核对实际落核和阈值 |

| 用例 | L2 预热 + 正式 | L0 预热 + 正式 | 反馈内容 |
| --- | ---: | ---: | --- |
| Lowlat 单卡占时回放，PGO 关闭 | 0 + 3 | 1 + 10 | 43 对投影交接的均值、P50、P95，三轮 129 对和 2,580 个 O-B 成员的覆盖，整图核窗口 |
| 六段 MIX 链，PGO 开启 | 2 + 10 | 3 + 10 | 五处间隔、六段错峰、第二处交接拆分和模型 |
| 菱形和五个业务用例，PGO 开启 | 2 + 5 | 3 + 10 | AICore、Device、零间隙下界、1 µs 模型、相对偏差、HSCB 等待次数，菱形另列两次交接 |

每例先采 L2（N→C→W），再采 L0（W→C→N）。这次 W 使用通用分组，和上次只允许全图 HSCB 的 W 分开记录。保留正常输入校验，异常唤醒和漏 Record 另行验证。

## 蓝区已检查

- 已编译 A5 默认日历和 A6 三种运行库。已用八例原始包完成 24 份打包和重复核验。N/C/W 三份设备镜像的 WaitSpr 静态位置数为 0 / 0 / 24。
- Lowlat 的两种 HSCB 排表在蓝区得到相同的 25 个完成槽、8 个 HSCB 组、3,100 个直接 HSCB 等待。实际运行覆盖以本轮 L2 为准。
- 已验证数值检查、日志配置、落核和等待目标对比、失败停止、已完成项复用、模型与报告生成。A6 上卡数据由本轮补齐。

[性能与设计](comparison.md) · [本轮脚本](../../../tests/support/a6_calendar/mixed_suite.py) · [八例输入来源](https://github.com/HaoZhang1024/simpler-a6/blob/b5f05f5925a7c58de4b50fbb9c21f6d87cb85180/docs/zh-cn/a6-calendar/README.md) · [严格模式离线复核](https://github.com/HaoZhang1024/simpler-a6/blob/49c2e95e3f5ee37f3301f6cf764d1ecdc5e6e41b/docs/zh-cn/a6-calendar/README.md)
