# A6 日历调度交接 · CntNotify、HSCB 软件确认、HSCB WaitSpr

**本轮只测菱形和六段 MIX 链，按下方两段 Bash 执行。** 从上轮 `f3a254a78` 用例目录开始，在相邻目录检出新版运行库。脚本直接使用上轮两例的 runner、输入、参考输出、callable 和 C 组软件确认包。保留原 checkout 与 EXIT 四组数据。

## 本轮回填
## 1. 任务与执行

- **任务**：蓝区 `83edbc957`（waitspr.py 三组对照）。N=A6 CntNotify INC+读计数阈值（A5 式基准）；C=HSCB Record+软件确认轮询 SCB0（复用上轮 EXIT 实验已验证的 C 镜像，工作核 EXIT 复查门槛 16 µs）；W=业务全走 HSCB Record+普通 HSCB Wait+本核 `WAIT_SPR.S` 硬件等待（业务依赖禁用 GM/CntNotify 回退，组初始化/终点控制仍轮询）。只测菱形+六段链。
- **执行**：第 1 步新建 checkout `simpler-a6-waitspr.aAg6HRQk`（构建 83edbc957c），复用 f3a254a78 的用例包、C 组软件确认包与 PTO-ISA（b226bae3f）。三组就绪：N 2265b4d56c（waitspr_sites 0）、C a69a55da9b（0，与上轮 C 镜像哈希一致）、W 71b6b9062d（**24 处 WAIT_SPR**，与蓝区静态核对一致）。第 2 步 18 趟（每例先 N/C/W L2 验证 2+5，再两段独立 L0：N→C→W、W→C→N，各 3+10，PGO 开）。
- **无中断**：18/18 全过，无设备超时（W 无 Scalar 轮询超时保护下正常退场），数值校验、落核一致性与 C/W 等待目标一致性全部通过。等待满足事件/轮：菱形 N 0 / C 4 / W 4，链 N 0 / C 217 / W 217。
- **环境**：CANN 9.3.0（1022）· Ascend960DT_966B7 · device 0（TASK_DEVICE=0）· WARNING · 原 venv · 2026-12-16 14:20–14:32。

## 2. feedback.md 全文（回填正文）

# A6 WaitSpr · Ascend960DT_966B7 · device 0 · 构建 83edbc957c · 用例 f3a254a780

N 为 CntNotify，C 为 HSCB 软件确认，W 为 HSCB 硬件等待。单位 µs，L0 每组 20 轮，L2 每组 5 轮。
指令区 N 2265b4d56c、C a69a55da9b、W 71b6b9062d

## mpmd_diamond · 落核一致，C/W 等待目标一致

| 组   | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |
| ---- | -----------------: | ----------------: | ----------------: | ---------: |
| N    |      5.114 / 5.214 |     5.164 / 5.244 | 537.145 / 537.913 |    531.981 |
| C    |      4.715 / 4.377 |     4.546 / 4.482 | 499.979 / 500.197 |    495.433 |
| W    |      3.924 / 3.826 |     3.875 / 3.879 | 533.433 / 544.024 |    529.558 |

| 均值之差 | AICore L0 | 相对变化 | Device L0 |  窗口外 |
| -------- | --------: | -------: | --------: | ------: |
| W−N      |    -1.289 |  -24.96% |    -3.712 |  -2.423 |
| W−C      |    -0.671 |  -14.76% |   +33.454 | +34.125 |
| C−N      |    -0.618 |  -11.97% |   -37.165 | -36.547 |

| 组   | L2 核窗口 | 段内错峰 | 间隔合计 | t0→分支 / 分支→t3 | 等待满足事件/轮 |
| ---- | --------: | -------: | -------: | ----------------: | --------------: |
| N    |     5.919 |    0.466 |    3.405 |     1.727 / 1.678 |               0 |
| C    |     4.669 |    0.491 |    2.244 |     1.548 / 0.695 |               4 |
| W    |     4.190 |    0.459 |    1.911 |     1.410 / 0.502 |               4 |

| 组   | 第二处等待前 / 等待 / 就绪后 / 未归属 | 两路 Vector 首末启动差 |            菱形确认及收尾 |  终点到结束 |
| ---- | ------------------------------------: | ---------------------: | ------------------------: | ----------: |
| N    |         0.000 / 1.601 / 0.077 / 0.000 |                  0.604 |                         — | 385.827 (5) |
| C    |         0.000 / 0.641 / 0.054 / 0.000 |                  0.545 | 0.146 / 0.448 / 0.047 (5) | 374.040 (5) |
| W    |         0.000 / 0.448 / 0.054 / 0.000 |                  0.461 | 0.181 / 0.227 / 0.040 (5) | 377.126 (5) |

## full_wave_mix_chain · 落核一致，C/W 等待目标一致

| 组   | AICore 正序 / 逆序 | AICore 均值 / P50 | Device 均值 / P50 | 窗口外均值 |
| ---- | -----------------: | ----------------: | ----------------: | ---------: |
| N    |    14.964 / 14.952 |   14.958 / 14.823 | 547.406 / 555.098 |    532.447 |
| C    |    10.651 / 10.782 |   10.717 / 10.642 | 540.216 / 551.081 |    529.499 |
| W    |      9.038 / 9.197 |     9.117 / 9.072 | 542.513 / 549.337 |    533.395 |

| 均值之差 | AICore L0 | 相对变化 | Device L0 | 窗口外 |
| -------- | --------: | -------: | --------: | -----: |
| W−N      |    -5.841 |  -39.05% |    -4.893 | +0.948 |
| W−C      |    -1.599 |  -14.92% |    +2.297 | +3.896 |
| C−N      |    -4.242 |  -28.36% |    -7.190 | -2.948 |

| 组   | L2 核窗口 | 段内错峰 | 间隔合计 | t0→t1 / t1→t2 / t2→t3 / t3→t4 / t4→t5 | 等待满足事件/轮 |
| ---- | --------: | -------: | -------: | ------------------------------------: | --------------: |
| N    |    15.266 |    4.834 |    7.009 | 0.683 / 0.894 / 2.009 / 2.738 / 0.685 |               0 |
| C    |    12.396 |    5.397 |    3.553 | 0.668 / 1.428 / 0.508 / 0.656 / 0.293 |             217 |
| W    |    11.328 |    4.838 |    2.857 | 0.370 / 1.175 / 0.528 / 0.506 / 0.278 |             217 |

| 组   | 第二处等待前 / 等待 / 就绪后 / 未归属 | t3 首末启动差 | 菱形确认及收尾 |  终点到结束 |
| ---- | ------------------------------------: | ------------: | -------------: | ----------: |
| N    |         0.594 / 0.221 / 0.079 / 0.000 |         0.692 |              — | 372.559 (5) |
| C    |         0.578 / 0.659 / 0.192 / 0.000 |         1.025 |              — | 333.492 (5) |
| W    |         0.694 / 0.379 / 0.102 / 0.000 |         0.860 |              — | 368.043 (5) |

## 3. 黄区读数

1. **W（硬件等待）两例全场最优**：链 9.117（对 N −39.1%、对 C −14.9%）、菱形 3.875（对 N −25.0%、对 C −14.8%）。
2. **对 12-08 基线完全收复甚至反超**：链 W 9.117 vs 12-08 的 9.065（+0.05，+0.6%）；菱形 W 3.875 vs 3.993（**−0.118，优于基线**）。两天前定位的两例回归（链 +4.42、菱形 +3.41）在 W 下全部收回。
3. **L2 同向**：链 W 核窗口 11.328（N 15.266 / C 12.396），间隔合计 2.857（C 3.553），t1→t2 等待 0.659→0.379；菱形 W 4.190，分支→t3 间隔 0.502，等待 0.641→0.448。W 的 t0→t1 0.370 为五处最低。
4. **N 的短板在链上暴露**：N 间隔合计 7.009，其中 t2→t3 2.009、t3→t4 2.738 远差于 C/W（≤0.66）——A5 式计数轮询在 MIX/Vector 交接处代价大。
5. **本轮 Device ~500–550 µs、终点到结束 ~333–386 µs** 为该 runner 的固定收尾（三组同量级），Device 差值参考意义有限，以 AICore/核窗口为准。
6. 两例落核一致、C/W 等待目标一致；W 无超时保护正常退场（18 趟无设备超时）。

## 4. 工件

- 本地：`hscb-waitspr-20261216/`（feedback.md、details.json、collect.log、report.log、prepare.log、waitspr-artifacts.tar.gz）
- 服务器（保留）：`simpler-a6-waitspr.aAg6HRQk/build/waitspr-run/`（三组镜像与 18 趟 attempt）；原 `simpler-a6-suite.HJj28fFz` 的 EXIT 四组数据未动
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
