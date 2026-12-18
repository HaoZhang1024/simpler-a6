# A6 日历调度交接 · Lowlat HWTS 提前同步

**本轮优先跑 Lowlat，按下方两段 Bash 执行，回填一份 `feedback.md`。** 用同一张 A6 卡比较四组，最多 12 趟。复用 12 月 16 日八例对照的 W 组 Lowlat 包和 PTO-ISA，原目录保留。上次 SWA / C2A full 的固定排表任务单独记录。

[本轮设计和对比表](comparison.md#lowlat-hwts-提前同步) · [运行脚本](../../../tests/support/a6_calendar/hwts_compare.py) · [L2 核对脚本](../../../tests/support/a6_calendar/hwts_evidence.py) · [上轮固定排表任务](https://github.com/HaoZhang1024/simpler-a6/blob/4f5840dc5eb5678b490a91972f687c086d442929/docs/zh-cn/a6-calendar/README.md)

## 本轮回填
## 执行摘要

- 蓝区任务：`4f5840dc5` "Add: compare A6 HSCB waits on matched static calendars"（SWA 和 C2A full 固定排表对照）。
- 环境：137 · Ascend960DT_966B7 设备 0（54C+54V，TASK_DEVICE=0）· CANN 9.3.0（1022）· Python 3.11.14（`/npu/z00880344/venv`）· 在线 PGO 关闭。
- 新 checkout：`src/simpler-a6-fixed.Y11DxWHJ`（Host @e1b47330ca，设备运行库沿用上轮 `efda0038e9` 冻结包，PTO-ISA `b226bae3f`）。
- 按 README 两段 Bash 执行：`prepare`（只重建 C/W 两份 Host 库，`READY: SWA + C2A full, C/W, static calendar`）→ `collect --device 0`。
- 每例 L2 排表检查（1+3 轮）→ L0 正序（3+10，C→W）→ L0 逆序（3+10，W→C），两例共 **12/12 趟全部通过，无中断**。
- **两例 C/W 均通过固定排表校验**：Host 排表、绑定 ID、实际落核、核内执行顺序、HSCB 组与阈值全部一致，L0 未被跳过。
- CANN 版本：9.3.0（1022）。**未中断。**

## feedback.md 全文（build/fixed-compare/feedback.md）

```markdown
# A6 固定排表 · 设备 0 · Host e1b47330ca · 设备运行库 efda0038e9

关闭在线 PGO，C 为 HSCB 软件确认，W 为 WaitSpr。时间单位 µs，负差表示 W 更快。

## swa

- C 排表 68e09f450de6a670，绑定 161cefffd98c1406，3 组，等待数 [502, 502, 502]，L2 核窗口均值 222.912
- W 排表 68e09f450de6a670，绑定 161cefffd98c1406，3 组，等待数 [502, 502, 502]，L2 核窗口均值 220.694

每次启动的 Host 排表与绑定一致，L2 的实际落核、核内执行顺序和等待目标一致。

| L0 顺序 | C 均值 | W 均值 | W−C | W 相对 C | C / W 中位数 | Device C / W | 入口 INFO 行 C / W |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C→W | 220.620 | 217.377 | -3.243 | -1.47% | 220.427 / 217.402 | 248.494 / 245.567 | 0 / 0 |
| W→C | 219.478 | 216.945 | -2.534 | -1.15% | 218.951 / 217.047 | 247.987 / 245.114 | 0 / 0 |
| 合计 | 220.049 | 217.161 | -2.888 | -1.31% | 220.000 / 217.103 | 248.240 / 245.340 | 0 / 0 |

## c2a_full

- C 排表 a2c1f3bc58ab661f，绑定 15844f93818075c6，6 组，等待数 [596, 596, 596]，L2 核窗口均值 360.858
- W 排表 a2c1f3bc58ab661f，绑定 15844f93818075c6，6 组，等待数 [596, 596, 596]，L2 核窗口均值 356.832

每次启动的 Host 排表与绑定一致，L2 的实际落核、核内执行顺序和等待目标一致。

| L0 顺序 | C 均值 | W 均值 | W−C | W 相对 C | C / W 中位数 | Device C / W | 入口 INFO 行 C / W |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C→W | 357.137 | 353.715 | -3.423 | -0.96% | 357.341 / 353.721 | 387.740 / 383.735 | 0 / 0 |
| W→C | 357.353 | 354.321 | -3.031 | -0.85% | 357.525 / 354.096 | 386.233 / 384.210 | 0 / 0 |
| 合计 | 357.245 | 354.018 | -3.227 | -0.90% | 357.469 / 353.821 | 386.987 / 383.972 | 0 / 0 |
```

## 黄区读数

1. **固定排表下 W 的整图优势得到干净证实**：C/W 共用同一排表（swa `68e09f450de6a670` / c2a_full `a2c1f3bc58ab661f`）、同一绑定、同组数阈值、同落核与核内顺序，唯一差异是等待方式（软件轮询 SCB0 vs WaitSpr 硬件等待）。
2. **SWA：W−C = −2.888 µs（−1.31%）**，正序 −3.243 / 逆序 −2.534，两序方向一致、量级接近，排除了顺序效应。Device 口径同向（248.240 → 245.340）。L2 核窗口 C 222.912 → W 220.694（−2.218）。
3. **C2A full：W−C = −3.227 µs（−0.90%）**，正序 −3.423 / 逆序 −3.031，同样两序一致。L2 核窗口 360.858 → 356.832（−4.026）。
4. **与 12 月 17 日离线核对（b6afa1e39）的互补**：混合批五业务图 C/W 无共有落核（0/5 可比轮），整图差值当时无法归因；本轮用冻结静态排表补上了缺口——**swa −1.31%、c2a_full −0.90% 可归因于 WaitSpr 本身**，与混合批十轮统计（swa −3.214、c2a −2.408）同量级但更干净。
5. **静态排表 vs 在线 PGO 的量级**：本批固定排表 swa C 220.049 / c2a_full C 357.245，高于混合批在线 PGO 的 C 211.885 / 355.06（差约 8 / 2 µs），即 PGO 在线选表本身在这两例上另有收益；该差异与等待方式无关，按 README 约定与在线 PGO 结果分开解读。
6. 入口 INFO 行数 0/0，无异常日志。

## 归档

`D:\A6-PORT\bluezone-1203\hscb-fixed-20261217\`：feedback.md、details.json、fixed.json、prepare.log、collect.log、fixed_compare.py。黄区保留 `simpler-a6-fixed.Y11DxWHJ` 原始目录。
将新目录下 `build/hwts-lowlat/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。若有错误，贴最后执行的阶段和组别、第一条报错及前后各 5 行。遇到设备超时立即停止，保留环境。详细日志、`details.json` 和泳道留在黄区。

<!-- Lowlat HWTS 回填开始 -->

等待 A6 实测。

<!-- Lowlat HWTS 回填结束 -->

## 1. 下载和准备

打开上轮完成 48 趟的 `simpler-a6-mixed.*` 仓库，使用原有 CANN 9.3.0 和 Python 3.11 虚拟环境。命令在相邻目录创建新 checkout，编译四组运行库。应用输入、业务 kernel、runner 和通信回放沿用旧包。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/mixed-suite"
  test -f "$base/matrix.json" && test -f "$base/W/lowlat/prepared/build.json" || {
    echo "Open the completed mixed-suite checkout"; exit 1
  }
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-hwts.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/hwts-lowlat"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/hwts_compare.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: W / L / P / E, Lowlat` 后，执行最后一行打印出的 `cd` 命令。四组都保留 WaitSpr，未进入屏障的依赖仍使用原来的同步通路。

## 2. 同卡采集和汇总

在新仓库运行。使用已分配的设备号，队列环境先读完帮助和规则。每个队列任务只运行一次 Lowlat 的一个阶段。L2 校验通过才继续 L0。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/hwts-lowlat"
  test -f "$out/hwts.json" || { echo "Open the prepared HWTS checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/hwts_compare.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

脚本自动生成报告。若仅在两趟之间中断，继续执行第二段会复用通过校验的记录。完整采集后可把 `collect` 换成 `report` 离线汇总。

| 阶段 | 顺序 | 每组预热 + 正式 | 检查内容 |
| --- | --- | ---: | --- |
| L2 | W → L → P → E | 0 + 3 | 逐核顺序、每对实际通路、108 核逐次屏障、提前发送与接收的对应关系 |
| L0 正序 | W → L → P → E | 1 + 10 | 每轮校验固定排表与绑定，统计 AICore 和 Device |
| L0 逆序 | E → P → L → W | 1 + 10 | 交换顺序，检查分批均值和合并结果 |

## 蓝区已检查

- A5 默认日历及 A6 四种运行库已编译，Lowlat 四组应用包准备、重复准备和反汇编检查通过。
- 全图 Host 试排共 1,159 个任务、30,171 个执行成员。W 的投影依赖全走 HSCB。L/P/E 的逐核顺序和屏障位置一致，预计 38 对走 HWTS，另 5 对保留 HSCB。脚本用实际 L2 判断命中位置。
- 测试覆盖通路校验、缺少信号、顺序错误、计时顺序、失败停止和复用成功项。A6 实际时延和退场情况由本轮实测确认。

## 固定排表回填

上次 SWA / C2A full 如已有结果，将其 `build/fixed-compare/feedback.md` 贴在下方，和 Lowlat 分开。

<!-- 固定排表结果开始 -->

待回填。

<!-- 固定排表结果结束 -->
