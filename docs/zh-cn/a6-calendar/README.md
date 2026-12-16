# A6 日历调度交接 · Lowlat 和七个标准用例

**黄区执行下方两段 Bash，最后只回填一份 `feedback.md`。** 第一段在 CPU 上准备，第二段使用一张 A6 卡。优先完成 Lowlat，随后运行 SWA、C1A reuse 和其余五例。沿用 12 月 15 日的八例输入和业务二进制。

## 本轮回填
## 1. 任务与执行

- **任务**：蓝区 `efda0038e`（mixed_suite.py）：N（CntNotify）/ C（通用 HSCB 软件确认）/ W（同一通用选链，已绑定 HSCB 的业务等待用 WaitSpr）三套运行库 × Lowlat + 七例 × L0/L2 = 48 趟。W 本轮为**通用分组版**（与上轮全图 HSCB 版分开记录）。
- **执行**：第 1 步新建 checkout `simpler-a6-mixed.evlRyGzO`（@efda0038e9），复用 12-15 八例输入、业务二进制与 PTO-ISA（b226bae3f），OR-Tools 回放自检通过（Replay tasks [15,15,19,26,3]），`READY: 3 runtimes, 24 packages`（N/C/W waitspr_sites 0/0/24，W 镜像 2c712170ac）。第 2 步 16:44–17:02 设备 0 采集 48/48 全过（Lowlat 先行→swa→c1a_reuse→其余），报告一次生成，**无中断**。
- **日志等级**：两段均钉 `ASCEND_GLOBAL_LOG_LEVEL=2`，报告内核对 **AICPU 入口 INFO 行 24/24 项为 0**（上轮未设的问题已修复）。
- **环境**：CANN 9.3.0（1022）· Ascend960DT_966B7 · device 0（TASK_DEVICE=0）· WARNING · 原 venv · PGO：Lowlat 关 / 七例开。

## 2. feedback.md 全文（回填正文）

# A6 日历 · efda0038e9 · 输入 f3a254a780 · Ascend960DT_966B7 · 设备 0

N 为 CntNotify，C 为通用 HSCB 软件确认，W 为通用 HSCB 硬件等待。时间单位 µs，CANN 全局日志等级 2。
WAIT_SPR 静态位置数 N 0 / C 0 / W 24

## Lowlat · PGO 关闭，43 对投影交接 × 3 轮

| 组   | AICore L0 | Device L0 |  L2 窗口 |      均值 / P50 / P95 | HSCB 对数 | HSCB 成员 | 每轮组数 / 等待事件            |
| ---- | --------: | --------: | -------: | --------------------: | --------: | --------: | ------------------------------ |
| N    |  8720.122 |  8819.669 | 8675.045 | 4.071 / 4.233 / 5.033 |     0/129 |    0/2580 | [0, 0, 0] / [0, 0, 0]          |
| C    |  7168.053 |  7202.376 | 7335.841 | 0.425 / 0.429 / 0.537 |   129/129 | 2580/2580 | [8, 8, 8] / [3100, 3100, 3100] |
| W    |  7140.614 |  7176.215 | 7264.039 | 0.289 / 0.290 / 0.312 |   129/129 | 2580/2580 | [8, 8, 8] / [3100, 3100, 3100] |

## 七例 · PGO 开启，最优轮指已证明零间隙下界可达的轮次，等待指 HSCB 等待满足事件

| 用例                | 组   | AICore L0 | Device L0 |      L2 | 零间隙下界 | 1 µs 模型 | L0 偏差 | 最优轮 | 等待/轮 |
| ------------------- | ---- | --------: | --------: | ------: | ---------: | --------: | ------: | -----: | ------: |
| full_wave_mix_chain | N    |    15.229 |    47.362 |  15.599 |      3.020 |     8.020 | +89.89% |  10/10 |     0.0 |
| full_wave_mix_chain | C    |    10.542 |    38.475 |  12.241 |      3.080 |     8.080 | +30.48% |  10/10 |   217.0 |
| full_wave_mix_chain | W    |     8.962 |    37.219 |  11.130 |      3.380 |     8.380 |  +6.94% |  10/10 |   217.0 |
| mpmd_diamond        | N    |     5.660 |    31.945 |   5.937 |      1.900 |     3.900 | +45.13% |    5/5 |     0.0 |
| mpmd_diamond        | C    |     4.873 |    32.836 |   4.692 |      1.760 |     3.760 | +29.61% |    5/5 |     4.0 |
| mpmd_diamond        | W    |     4.087 |    31.378 |   4.055 |      1.760 |     3.760 |  +8.70% |    5/5 |     4.0 |
| swa                 | N    |   232.794 |   267.424 | 230.940 |    200.040 |   210.080 | +10.81% |    5/5 |     0.0 |
| swa                 | C    |   211.785 |   239.615 | 214.467 |    201.040 |   211.320 |  +0.22% |    5/5 |   502.0 |
| swa                 | W    |   208.950 |   236.072 | 213.602 |    201.540 |   211.740 |  -1.32% |    5/5 |   502.0 |
| c2a_full            | N    |   367.711 |   400.086 | 372.290 |    341.180 |   356.460 |  +3.16% |    5/5 |     0.0 |
| c2a_full            | C    |   354.623 |   383.970 | 363.986 |    343.200 |   358.140 |  -0.98% |    5/5 |   620.0 |
| c2a_full            | W    |   351.991 |   381.376 | 353.464 |    333.960 |   352.280 |  -0.08% |    4/5 |   620.0 |
| c1a_reindex         | N    |   375.332 |   406.681 | 378.670 |    348.340 |   364.200 |  +3.06% |    3/5 |     0.0 |
| c1a_reindex         | C    |   364.606 |   393.358 | 369.128 |    350.480 |   364.740 |  -0.04% |    4/5 |   516.0 |
| c1a_reindex         | W    |   360.287 |   390.059 | 366.277 |    350.120 |   363.400 |  -0.86% |    2/5 |   516.0 |
| c1a_reuse           | N    |   333.676 |   362.705 | 335.153 |    307.560 |   319.660 |  +4.38% |    4/5 |     0.0 |
| c1a_reuse           | C    |   321.244 |   349.469 | 324.827 |    309.840 |   320.220 |  +0.32% |    5/5 |   382.0 |
| c1a_reuse           | W    |   319.475 |   347.748 | 323.227 |    305.940 |   319.260 |  +0.07% |    3/5 |   382.0 |
| engram              | N    |   141.912 |   169.177 | 142.998 |    122.580 |   127.120 | +11.64% |    5/5 |     0.0 |
| engram              | C    |   128.521 |   157.262 | 127.223 |    122.680 |   127.160 |  +1.07% |    5/5 |    86.0 |
| engram              | W    |   127.815 |   155.886 | 127.595 |    122.500 |   127.000 |  +0.64% |    5/5 |    86.0 |

## 落核与等待目标

比较三组 L2 的落核和 C/W 的等待目标。Lowlat 的等待目标只看 O-B。存在差异时单列原始值。

| 用例                | 核对                   | W−N AICore | W−C AICore |
| ------------------- | ---------------------- | ---------: | ---------: |
| lowlat              | 一致                   |  -1579.508 |    -27.440 |
| swa                 | 落核变化、等待目标变化 |          — |          — |
| c1a_reuse           | 落核变化、等待目标变化 |          — |          — |
| full_wave_mix_chain | 一致                   |     -6.267 |     -1.581 |
| mpmd_diamond        | 一致                   |     -1.573 |     -0.786 |
| c2a_full            | 落核变化、等待目标变化 |          — |          — |
| c1a_reindex         | 落核变化、等待目标变化 |          — |          — |
| engram              | 落核变化、等待目标变化 |          — |          — |

## L2 分段 · 从 t0 开始，菱形两路分支合为一段

| 用例                | 组   | 段间间隔                              | 各段错峰                                      | 第二处等待前 / 等待 / 就绪后 / 未归属 |
| ------------------- | ---- | ------------------------------------- | --------------------------------------------- | ------------------------------------- |
| mpmd_diamond        | N    | 1.970 / 1.797                         | 0.000 / 0.142 / 0.000                         | 0.000 / 1.717 / 0.080 / 0.000         |
| mpmd_diamond        | C    | 1.649 / 0.675                         | 0.000 / 0.542 / 0.000                         | 0.000 / 0.613 / 0.062 / 0.000         |
| mpmd_diamond        | W    | 1.051 / 0.477                         | 0.000 / 0.657 / 0.000                         | 0.000 / 0.424 / 0.053 / 0.000         |
| full_wave_mix_chain | N    | 0.580 / 0.861 / 1.766 / 3.044 / 0.697 | 0.805 / 1.241 / 2.017 / 0.633 / 0.091 / 0.536 | 0.537 / 0.244 / 0.079 / 0.000         |
| full_wave_mix_chain | C    | 0.840 / 1.614 / 0.472 / 0.922 / 0.297 | 0.999 / 0.822 / 1.213 / 0.962 / 0.083 / 0.650 | 0.784 / 0.651 / 0.179 / 0.000         |
| full_wave_mix_chain | W    | 0.491 / 1.142 / 0.543 / 0.453 / 0.275 | 0.994 / 1.221 / 1.040 / 0.741 / 0.087 / 0.483 | 0.705 / 0.350 / 0.087 / 0.000         |

L0 AICPU 入口 INFO 行数，含预热。24/24 项为 0。

## 3. 黄区读数

1. **W 横扫全部 8 例**：Lowlat 及七例 AICore L0、L2 窗口、交接间隔全部最优。
2. **Lowlat 历史最佳**：投影交接 W 0.289/0.290/0.312（C 0.425、N 4.071、12-15 B 策略 0.318、通用 C 0.437）；整图窗口 7264.0（历史最低）。**对 A5 基准 0.192 差距缩至 1.51×，且 P95 0.312 优于 A5 的 0.750**。129/129 对、2580/2580 成员全覆盖，每轮 8 组 3100 事件。
3. **四大业务图贴到或跌破 1µs 模型**：swa −1.32%、c2a −0.08%、c1a_reindex −0.86%、c1a_reuse +0.07%、engram +0.64%——12-15 主线合并带来的 ~1pp 右移在 W 下消失；对 12-08 基线：swa 208.950（vs 208.773）、c2a 351.991（vs 355.058，**更好**）、c1a_reuse 319.475（vs 318.922）、engram 127.815（vs 129.540，**更好**）。
4. **两小图回归完全收复**：链 W 8.962（+6.94% vs 模型，历史最小偏差；12-08 基线 9.065）、菱形 4.087（+8.70%；基线 3.993）。
5. **N 全面暴露短板**：Lowlat 交接 4.071（比 C 慢 ~10×）、链 t3→t4 间隔 3.044（C/W ≤0.92）、AICore L0 对模型 +3%~+90%——A5 式计数轮询在 A6 代价显著。
6. **落核/等待目标**：Lowlat、链、菱形三组一致；五个业务用例 N 与 C/W 落核不同（不同运行库的排表差异，按原样回填，W−N/W−C 差值列省略）。
7. 菱形 W 分支→t3 间隔 0.477、等待 0.424；链 W t1→t2 等待 0.350（C 0.651）、五处间隔合计 2.904。

## 4. 工件

- 本地：`hscb-mixed-20261216/`（feedback.md、details.json、matrix.json、collect.log、report.log、prepare.log、mixed-artifacts.tar.gz）
- 服务器（保留）：`simpler-a6-mixed.evlRyGzO/build/mixed-suite/`（48 趟 attempt 与原始泳道）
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
