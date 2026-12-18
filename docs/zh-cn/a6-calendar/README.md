# A6 日历调度交接 · Lowlat HWTS 提前同步

**当前只需回填 Lowlat HWTS 的 W / L / P / E 四组报告。** 已完成采集时，直接回填现有报告。已完成 12 趟但缺报告时，按第 2 节最后的说明执行 `report`。SWA 和 C2A full 固定排表的 12 趟已通过，无需重跑。

首次执行按下方两段 Bash 操作。用同一张 A6 卡比较四组，最多 12 趟。复用 12 月 16 日八例对照的 W 组 Lowlat 包和 PTO-ISA，原目录保留。

[本轮设计和对比表](comparison.md#lowlat-hwts-提前同步) · [运行脚本](../../../tests/support/a6_calendar/hwts_compare.py) · [L2 核对脚本](../../../tests/support/a6_calendar/hwts_evidence.py) · [固定排表实测](comparison.md#固定排表对照)

## Lowlat HWTS 回填
## 执行摘要

- 蓝区任务：`e1b47330c` "Support: pipeline and preissue MIX hardware barriers on A6"（Lowlat HWTS 提前同步）。
- 环境：137 · Ascend960DT_966B7 设备 0（54C+54V，TASK_DEVICE=0）· CANN 9.3.0（1022）· Python 3.11.14（`/npu/z00880344/venv`）· PGO 关闭 · WARNING。
- 新 checkout：`src/simpler-a6-hwts.j5K7awLt`（@e1b47330c，PTO-ISA `b226bae3f` 按 pin 从上轮 mixed checkout 恢复）。
- 按 README 两段 Bash 执行：
  1. `prepare`：克隆新库、恢复 PTO-ISA、冻结复用上轮 mixed-suite 的 W 组 Lowlat 包，重建四组运行库。四组包指纹各异、AICore 镜像四个不同摘要、WaitSpr 静态位置数均为 24，`READY: W / L / P / E, Lowlat`。
  2. `collect --device 0`：trace（L2 3 轮）+ forward（L0 1+10 轮）+ reverse（L0 1+10 轮），W/L/P/E 四组共 **12/12 趟全部通过，无中断，无设备超时**。
- L2 校验通过：四组 108 核泳道顺序一致；L/P/E 屏障位置与剩余 HSCB 等待目标一致；**38/43 对命中 HWTS**，第 1、2、21、40、41 对保留 HSCB（与蓝区试排一致）；E 组每核 38 次提前发送与 38 次屏障等待逐代对应，全部先于对应等待。
- CANN 版本：9.3.0（1022）。**未中断。**

## feedback.md 全文（build/hwts-lowlat/feedback.md）

```markdown
# A6 Lowlat · e1b47330ca · Ascend960DT_966B7 · 设备 0

PGO 关闭，WARNING，时间单位 µs。L2 逐核顺序一致，L/P/E 屏障位置和剩余 HSCB 等待目标一致。
三组共同命中 38/43 对屏障。其余交接编号（从 1 开始） [1, 2, 21, 40, 41]。

| 组 | 每核屏障 / 提前发送 | 全部均值 / P50 / P95 | 共同屏障位置均值 / P50 / P95 | 其余均值 | 整图 L2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| W | 0 / 0 | 0.289 / 0.292 / 0.311 | 0.291 / 0.292 / 0.311 | 0.275 | 7258.012 |
| L | 38 / 0 | 0.851 / 0.890 / 1.116 | 0.924 / 0.894 / 1.138 | 0.296 | 7247.431 |
| P | 38 / 0 | 0.853 / 0.911 / 1.082 | 0.929 / 0.917 / 1.085 | 0.274 | 7272.663 |
| E | 38 / 38 | 0.283 / 0.269 / 0.418 | 0.279 / 0.268 / 0.424 | 0.316 | 7348.691 |

按共同位置的每对三轮均值比较。负差表示前一组更快。
- P−L 均值 +0.005，更短 17/38 对。
- E−P 均值 -0.650，更短 38/38 对。
- E−L 均值 -0.645，更短 38/38 对。
- E−W 均值 -0.012，更短 35/38 对。

| 组 | O-A 末核返回至最后一核进入同步 | 最后一核进入至 O-B 首核启动 | 返回时已进入的核数 |
| --- | ---: | ---: | ---: |
| L | 0.615 | 0.308 | 77.9 / 108 |
| P | 0.693 | 0.236 | 78.4 / 108 |
| E | 0.058 | 0.221 | 94.7 / 108 |

进入同步取 L/P 的屏障入口或 E 的提前发信号入口。第二段包含放行与后继准备。

| 组 | AICore 正序 / 逆序 | AICore 均值 / P50 / P95 | Device 均值 | INFO 行数 |
| --- | ---: | ---: | ---: | ---: |
| W | 7133.988 / 7139.112 | 7136.550 / 7137.470 / 7158.468 | 7171.884 | 0 |
| L | 7171.760 / 7193.077 | 7182.418 / 7179.622 / 7205.625 | 7217.125 | 0 |
| P | 7174.716 / 7169.780 | 7172.248 / 7177.175 / 7196.799 | 7207.204 | 0 |
| E | 7136.284 / 7149.755 | 7143.020 / 7146.246 / 7162.249 | 7177.850 | 0 |
```

## 黄区读数

1. **指令序列更换本身无收益（P−L）**：共同位置均值 0.924 → 0.929，逐对均值 +0.005，仅 17/38 对更短。把 Cube 的簇内等待、全局汇合、放行 Vector 从标量流水改排到 MTE1（A5 式流水同步）对交接时延没有影响。
2. **提前发送收益显著（E−P）**：共同位置均值 0.929 → 0.279（−0.650），38/38 对全部更短。O-A 末核返回至最后一核进入同步从 L/P 的 0.615/0.693 µs 缩至 **0.058 µs**，返回时已进入同步的核数从 77.9/78.4 升至 **94.7/108**——绝大部分核在前一行返回前就完成了信号发布，同步几乎与产出重叠。
3. **E 与当前 W 方案对比（E−W）**：交接均值 0.279 vs 0.291，逐对 −0.012，35/38 对更短——交接层面 E 略优，但差距已很小；P95 0.424 vs 0.311，E 的长尾反而更差。
4. **整图 L0 无净收益**：AICore L0 E 7143.020 vs W 7136.550（E 慢 +6.47 µs，+0.09%；正序 7136.284 vs 7133.988，逆序 7149.755 vs 7139.112，两序方向一致）；L/P 慢约 +36~46 µs。38 对交接合计优势仅约 0.46 µs，被每核 38 次额外信号/屏障指令在图中其他位置的代价抵消。整图 L2 单轮波动大（E 7348.691 vs W 7258.012），仅供参考。
5. **W 复测一致性**：本批 W 整图 AICore L0 7136.550，与 12 月 16 日混合批 7140.614 同量级（同批重建重跑），交接均值 0.289 vs 0.289 持平。
6. **INFO 行数 0**：四组两序均无额外 INFO 日志。

**小结**：A5 式 MIX 硬件屏障直接移植（进入后继行后同步，L/P）的交接比 HSCB+WaitSpr 慢约 3 倍；加提前发送（E）可把交接缩至与 WaitSpr 相当略优（0.279 vs 0.291，35/38 对更短），但整图 L0 反而略慢（+0.09%）。就本轮 Lowlat 全图而言，现有 W（通用 HSCB + WaitSpr）仍是最优方案；提前发送思路若要采用，需与 WaitSpr 组合或进一步压缩信号本身的插队代价，属蓝区后续决策。

## 固定排表任务说明

上轮 `4f5840dc5`（SWA / C2A full 冻结排表对照，`build/fixed-compare/feedback.md`）本轮未执行，按 README 与 Lowlat HWTS 分开记录，待后续单独回填。

## 归档

`D:\A6-PORT\bluezone-1203\hscb-hwts-20261217\`：feedback.md、details.json（447 KB）、prepare.log、collect.log、hwts_compare.py、hwts_evidence.py。黄区保留 `simpler-a6-hwts.j5K7awLt` 原始目录。
将新目录下 `build/hwts-lowlat/feedback.md` 全文贴在这里，附 CANN 版本和是否中断。若有错误，贴最后执行的阶段和组别、第一条报错及前后各 5 行。遇到设备超时立即停止，保留环境。详细日志、`details.json` 和泳道留在黄区。

<!-- Lowlat HWTS 回填开始 -->

待回填 `build/hwts-lowlat/feedback.md`，报告标题以「A6 Lowlat」开头。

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

脚本自动生成报告。若仅在两趟之间中断，继续执行第二段会复用通过校验的记录。完整采集后如需离线汇总，在本次采集的原 checkout 根目录执行 `PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD" python3 -B tests/support/a6_calendar/hwts_compare.py report "$PWD/build/hwts-lowlat" --device 0`，设备号与采集时保持一致。

| 阶段 | 顺序 | 每组预热 + 正式 | 检查内容 |
| --- | --- | ---: | --- |
| L2 | W → L → P → E | 0 + 3 | 逐核顺序、每对实际通路、108 核逐次屏障、提前发送与接收的对应关系 |
| L0 正序 | W → L → P → E | 1 + 10 | 每轮校验固定排表与绑定，统计 AICore 和 Device |
| L0 逆序 | E → P → L → W | 1 + 10 | 交换顺序，检查分批均值和合并结果 |

## 蓝区已检查

- A5 默认日历及 A6 四种运行库已编译，Lowlat 四组应用包准备、重复准备和反汇编检查通过。
- 全图 Host 试排共 1,159 个任务、30,171 个执行成员。W 的投影依赖全走 HSCB。L/P/E 的逐核顺序和屏障位置一致，预计 38 对走 HWTS，另 5 对保留 HSCB。脚本用实际 L2 判断命中位置。
- 测试覆盖通路校验、缺少信号、顺序错误、计时顺序、失败停止和复用成功项。A6 实际时延和退场情况由本轮实测确认。
