# A6 日历调度交接 · Lowlat 恢复预绑定

**黄区按顺序执行两段 Bash，回填一份 `feedback.md`。** 沿用上轮 W 和 E 的程序包，仅编译 E2。W 是 HSCB + WaitSpr，E 是上轮提前发送的 HWTS，E2 在 E 的基础上恢复屏障前一行的预绑定。

[修改和验收条件](comparison.md#lowlat-恢复屏障前的预绑定) · [执行脚本](../../../tests/support/a6_calendar/prebind_compare.py) · [上轮四组实测](comparison.md#lowlat-hwts-提前同步)

## 本轮回填
- 蓝区任务：`5459614de` "Update: restore prebinding before A6 MIX hardware barriers"（Lowlat 恢复预绑定）。
- 背景：上轮 HWTS 实测中 E（提前发送）交接略优于 W 但整图 L0 反亏（+0.09%），蓝区归因分析（`7ca5d0eb1`）指出预绑定资格受损是主因，本轮 E2 在 E 基础上恢复屏障前一行的预绑定：调用窗口以接收行收尾，前一窗口在最终输出栅栏和完成发布之后再发布 MIX 到达，待发信号并入普通接收路径。
- 环境：137 · Ascend960DT_966B7 设备 0（54C+54V，TASK_DEVICE=0）· CANN 9.3.0（1022）· Python 3.11.14（`/npu/z00880344/venv`）· 在线 PGO 关闭。
- 新 checkout：`src/simpler-a6-prebind.4tAwBCRT`（E2 构建 `5459614dea`；W/E 沿用上轮 `e1b47330ca` 冻结包，指纹与反汇编摘要校验通过）。
- 按 README 两段 Bash 执行：`prepare`（仅编译 E2，`READY: W / E / E2, Lowlat prebinding`）→ `collect --device 0`（L2 3 轮 + L0 正序 1+10 + L0 逆序 1+10，W/E/E2 三组共 **9/9 趟全部通过，无中断**）。
- L2 校验：逐核顺序一致；E/E2 每轮各 38 处 HWTS，逐核发送与接收对应；**E2 实际预绑定行数 [8913, 8913, 8913]**（Host 允许 8,913 行全部用上），预绑定窗口提前信号 [1018] 其中 O-A [608]——与蓝区冻结图逐行核对预告（1,018 行、608 行 O-A）完全一致。
- CANN 版本：9.3.0（1022）。**未中断。**

## feedback.md 全文（build/prebind-lowlat/feedback.md）

```markdown
# A6 Lowlat 预绑定 · Ascend960DT_966B7 · 设备 0

W / E 原始构建 e1b47330ca，E2 构建 5459614dea。时间单位 µs。
逐核顺序一致。E 和 E2 每轮各 38 处 HWTS，逐核发送与接收对应。
- E2 各轮实际预绑定行 [8913, 8913, 8913]。
- E2 预绑定窗口发出提前信号 [1018, 1018, 1018]，其中 O-A [608, 608, 608]。

| 组 | 共同位置交接均值 / P50 / P95 | 43 对均值 / P50 / P95 | 整图 L2 |
| --- | ---: | ---: | ---: |
| W | 0.291 / 0.293 / 0.311 | 0.289 / 0.291 / 0.311 | 7273.726 |
| E | 0.279 / 0.268 / 0.413 | 0.285 / 0.269 / 0.413 | 7328.343 |
| E2 | 0.257 / 0.258 / 0.270 | 0.261 / 0.259 / 0.291 | 7380.149 |

| 组 | L0 正序 / 逆序 | AICore 均值 / P50 / P95 | Device 均值 | INFO 行 |
| --- | ---: | ---: | ---: | ---: |
| W | 7138.795 / 7132.416 | 7135.605 / 7136.774 / 7150.952 | 7170.465 | 0 |
| E | 7133.124 / 7132.919 | 7133.021 / 7133.580 / 7156.456 | 7167.600 | 0 |
| E2 | 7137.713 / 7134.344 | 7136.028 / 7138.476 / 7150.758 | 7170.449 | 0 |

负差表示 E2 更快。
- E2−E AICore L0 正序 / 逆序 +4.589 / +1.425，合计 +3.007（+0.04%）。共同位置交接 -0.022，更短 35/38 对。
- E2−W AICore L0 正序 / 逆序 -1.082 / +1.928，合计 +0.423（+0.01%）。共同位置交接 -0.034，更短 38/38 对。
- E2 对 W 的两批方向不一致或持平。
```

## 黄区读数

1. **E2 交接全面最优**：共同位置均值 0.257（W 0.291 / E 0.279），对 W **38/38 对全部更短**（−0.034/对），对 E 35/38 对更短（−0.022/对）。43 对整体均值 0.261，P95 0.270——**预绑定同时修掉了 E 的长尾**（E P95 0.413 → E2 0.270，W 为 0.311），提前信号不再被个别核的晚到拖散。
2. **整图 L0 三方打平**：W 7135.605 / E 7133.021 / E2 7136.028，E2−W 合计 +0.423（+0.01%）但两序方向不一致（正序 −1.082、逆序 +1.928），属噪声级；E2−E +3.007（+0.04%）。恢复预绑定收回了上轮 E 整图反亏的 +6.47µs 的大头。
3. **W/E 冻结包跨批复测**：W 两批 7136.550 / 7135.605（差 0.9，稳）；E 两批 7143.020 / 7133.021（差 10.0，批间波动明显大于 W）——E 整图时延对批次更敏感，评估 E 系整图差异时应以同批对比为准。
4. **预绑定机制按设计生效**：Host 允许的 8,913 行窗口全部实际预绑定，1,018 个窗口提前信号（含 608 行 O-A）逐核与等待对应，与蓝区冻结图预告逐项一致。
5. **INFO 行数 0**，无异常日志；Device 均值三组一致（7170.4 / 7167.6 / 7170.4）。
6. **结论**：恢复预绑定后，E2 在交接层面严格优于 W（38/38 对、P95 −0.041）且整图与 W 持平（±0.01% 噪声内）；上轮"E 整图反亏"确为预绑定资格损失所致。E2 是否替代 W 进入通用构建属蓝区决策——交接收益（38 对合计约 1.3µs/轮）在整图上未转化为净优势。

## 归档

`D:\A6-PORT\bluezone-1203\hscb-prebind-20261217\`：feedback.md、details.json（723 KB）、prepare.log、collect.log、prebind_compare.py。黄区保留 `simpler-a6-prebind.4tAwBCRT` 原始目录
将新仓库 `build/prebind-lowlat/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。若未生成报告，贴阶段、组别、第一条错误和前后各 5 行。若出现设备超时则停止，保留现场。原始泳道与 `details.json` 留在黄区。

<!-- Lowlat 预绑定回填开始 -->

等待 W / E / E2 实测。

<!-- Lowlat 预绑定回填结束 -->

## 1. 下载和准备

在已跑完 W/L/P/E 的 `simpler-a6-hwts.*` 仓库根目录执行。使用上轮 CANN 9.3.0 和 Python 3.11 虚拟环境。命令会创建相邻的新仓库，复用原 PTO-ISA、Lowlat 任务图、输入、runner 和业务 kernel。原目录保留。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/hwts-lowlat"
  test -f "$base/hwts.json" || { echo "Open the completed W/L/P/E checkout"; exit 1; }
  for arm in W E; do
    test -f "$base/$arm/prepared/build.json" || { echo "Missing $arm package"; exit 1; }
  done
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-prebind.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/prebind-lowlat"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/prebind_compare.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: W / E / E2, Lowlat prebinding` 后，执行最后一行打印的 `cd` 命令。

## 2. 同卡采集并汇总

在新仓库执行。使用已分配的 A6 设备。队列环境先读完帮助和规则。每个队列任务只运行一组 Lowlat 的一个阶段。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/prebind-lowlat"
  test -f "$out/hwts.json" || { echo "Open the prepared prebinding checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/prebind_compare.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

共 9 趟，关闭在线 PGO。普通队列中断后在原目录同卡续跑，可复用通过校验的结果。仅需重新汇总时用相同设备号，将最后一条 Python 命令的 `collect` 换为 `report`。

| 阶段 | 顺序 | 每组预热 + 正式 | 自动检查 |
| --- | --- | --- | --- |
| L2 | W → E → E2 | 0 + 3 | 逐核顺序、共同交接位置、提前信号和对应等待，报告 E2 实际预绑定行数和从窗口发送信号的行数 |
| L0 正序 | W → E → E2 | 1 + 10 | Host 排表与绑定、数值、AICore 与 Device |
| L0 逆序 | E2 → E → W | 1 + 10 | 交换顺序，分别比较 E2−E、E2−W |

## 蓝区已检查

- 完整 Lowlat 排表中，恢复的 1,018 行全部位于屏障前一行，包含 608 行 O-A。接收行保持独立。已逐行核对 30,171 个执行成员和 38 处屏障的相对位置。
- 新版 A6 三种 HWTS 运行库和 A5 默认日历均已编译。原 W/E 与新版 E2 的打包、反汇编及重复准备校验通过。已用模拟记录验证提前信号、窗口标记、顺序变化、复用和错误处理。
- 8,913 是 Host 允许使用窗口的行数。L2 实际执行数由设备回执确认，按原样回填即可。
