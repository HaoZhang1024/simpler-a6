# A6 日历调度交接 · 全图 HWTS

**本轮在同一张 A6 卡上先跑六段 MIX 链，再跑 Lowlat，按下方两段 Bash 执行。** 脚本自动提交 15 趟，核对数据并生成一份报告。蓝区已编译 Host、AICPU 和 AICore，完成五个包的脱卡准备，核对过两张图的静态排表。

[对照设计和静态结果](comparison.md#a6-全图-hwts-对照) · [执行脚本](../../../tests/support/a6_calendar/full_calendar.py) · [L2 核对脚本](../../../tests/support/a6_calendar/full_hwts_evidence.py) · [上轮预绑定结果](comparison.md#lowlat-恢复屏障前的预绑定)

## 本轮回填
- 蓝区任务：`fcc01e03b` "Support: enable full calendar HWTS planning on A6"（全图 HWTS）。
- 内容：屏障选择/投递/预绑定适配 54 个 1C1V 簇，剩余业务依赖直接绑 HSCB 组（不再走 GM），下发前校验剩余信用；默认后端不变。W=原混合计数基准（沿用 12 月 16 日二进制），D=直接 HSCB 日历（无屏障），F=直接 HSCB + 全图 HWTS。
- 环境：137 · Ascend960DT_966B7 设备 0（54C+54V，TASK_DEVICE=0）· CANN 9.3.0（1022）· Python 3.11.14（`/npu/z00880344/venv`）· 在线 PGO 关闭。
- 新 checkout：`src/simpler-a6-full.TaokVxmI`（Host @fcc01e03bc；从 mixed checkout 复用六段链/Lowlat 输入、业务 kernel、runner 和 W 原版 Lowlat 运行库，仅编译 D/F）。
- 按 README 两段 Bash 执行：`prepare`（`READY: six-stage D/F, Lowlat W/D/F`）→ `collect --device 0`。六段链（L2 2+10 → L0 正逆序 3+10）+ Lowlat（L2 0+3 → L0 正逆序 1+10）共 **15/15 趟全部通过，无中断**。
- 两张图逐核任务顺序一致，D/F 同一初始排表，L0 各批与 L2 绑定核对通过。
- CANN 版本：9.3.0（1022）。**未中断。**

## feedback.md 全文（build/full-calendar/feedback.md）

```markdown
# A6 全图 HWTS · fcc01e03bc · Ascend960DT_966B7 · 设备 0

时间单位 µs，关闭 PGO，WARNING。W 为原混合计数，D 为直接 HSCB，F 为直接 HSCB + 全图 HWTS。

## full_wave_mix_chain

逐核任务顺序一致。D/F 使用同一初始排表，L0 各批与 L2 的绑定核对通过。

| 组 | HWTS 总数（C / V / MIX / 跨类型） | HSCB 组 | 屏障等待事件/轮 | HSCB 等待事件/轮 | 预绑定行/轮 |
| --- | ---: | ---: | ---: | ---: | ---: |
| D | 0（0 / 0 / 0 / 0） | 1 | 0.0 | 217.0 | 217.0 |
| F | 5（0 / 0 / 5 / 0） | 1 | 540.0 | 0.0 | 434.0 |

| 组 | 正序 / 逆序 | AICore L0 均值 / P50 / P95 | Device L0 | INFO 行 |
| --- | ---: | ---: | ---: | ---: |
| D | 8.721 / 9.079 | 8.900 / 8.977 / 9.205 | 37.588 | 0 |
| F | 6.410 / 6.267 | 6.338 / 6.362 / 6.554 | 35.175 | 0 |

负差表示前一组更快。
- F−D 正序 / 逆序 -2.311 / -2.812，合计 -2.561（-28.78%）

| 组 | L2 核窗口均值 / P50 | 全卡空白均值 | 依赖关键路径下界均值 |
| --- | ---: | ---: | ---: |
| D | 11.489 / 11.521 | 3.264 | 3.674 |
| F | 6.331 / 6.421 | 1.875 | 3.450 |

- D 五处交接 0.499 / 1.410 / 0.521 / 0.538 / 0.275。终点目标 / 最小观测 434 / 434。零间隙下界 3.420，1 µs 模型 8.420，L0 偏差 +5.70%
- F 五处交接 1.040 / 0.176 / 0.159 / 0.202 / 0.299。终点目标 / 最小观测 108 / 108。零间隙下界 3.180，1 µs 模型 8.180，L0 偏差 -22.51%

## lowlat

逐核任务顺序一致。D/F 使用同一初始排表，L0 各批与 L2 的绑定核对通过。

| 组 | HWTS 总数（C / V / MIX / 跨类型） | HSCB 组 | 屏障等待事件/轮 | HSCB 等待事件/轮 | 预绑定行/轮 |
| --- | ---: | ---: | ---: | ---: | ---: |
| W | 0（—） | 8 | 0.0 | 3100.0 | — |
| D | 0（0 / 0 / 0 / 0） | 29 | 0.0 | 29503.0 | 8913.0 |
| F | 367（1 / 175 / 191 / 0） | 29 | 30132.0 | 17628.0 | 7844.0 |

W 沿用原二进制，缺少预绑定打点，表中用 — 表示。

| 组 | 正序 / 逆序 | AICore L0 均值 / P50 / P95 | Device L0 | INFO 行 |
| --- | ---: | ---: | ---: | ---: |
| W | 7137.330 / 7141.819 | 7139.575 / 7141.604 / 7154.617 | 7173.159 | 0 |
| D | 6369.195 / 6369.623 | 6369.409 / 6369.459 / 6370.586 | 6404.819 | 0 |
| F | 6462.766 / 6463.674 | 6463.220 / 6463.184 / 6464.400 | 6502.328 | 0 |

负差表示前一组更快。
- F−D 正序 / 逆序 +93.570 / +94.051，合计 +93.811（+1.47%）
- D−W 正序 / 逆序 -768.135 / -772.196，合计 -770.165（-10.79%）
- F−W 正序 / 逆序 -674.565 / -678.145，合计 -676.355（-9.47%）

| 组 | L2 核窗口均值 / P50 | 全卡空白均值 | 依赖关键路径下界均值 |
| --- | ---: | ---: | ---: |
| W | 7286.979 / 7289.629 | 676.077 | 4720.444 |
| D | 6558.361 / 6558.414 | 174.582 | 4719.935 |
| F | 6674.836 / 6671.280 | 219.758 | 4729.968 |

- W 43 对投影均值 / P50 / P95 0.291 / 0.293 / 0.311，每轮 O-B 预绑定 —，含计数等待的投影 43.0/43 对。
- D 43 对投影均值 / P50 / P95 0.289 / 0.295 / 0.309，每轮 O-B 预绑定 0.0/860 行，含计数等待的投影 43.0/43 对。
- F 43 对投影均值 / P50 / P95 0.246 / 0.239 / 0.295，每轮 O-B 预绑定 0.0/860 行，含计数等待的投影 7.0/43 对。
- F−D 投影均值 -0.044，更短 37/43 对。
- F−W 投影均值 -0.045，更短 38/43 对。
```

## 黄区读数

1. **六段链：全图 HWTS 大胜**。F−D 合计 **−2.561 µs（−28.78%）**，两序一致（−2.311 / −2.812）；F AICore L0 6.338，五处 MIX 屏障全部启用（540 屏障等待/轮，HSCB 等待清零，预绑定 434 行/轮）。五处交接从 D 的 0.499/1.410/0.521/0.538/0.275 变为 1.040/0.176/0.159/0.202/0.299——除第一处（t1→t2）翻倍变长外，其余四处全部显著缩短，其中第二处（D 的最大短板 1.410）缩至 0.176。全卡空白从 3.264 降至 1.875，L2 核窗口 11.489 → 6.331（−45%）。
2. **六段链逼近模型下界**：F 零间隙下界 3.180、1 µs 模型 8.180，L0 偏差 **−22.51%**（快于 1 µs/段模型）；对照 D +5.70%。对照历史：混合批 W 链 L0 8.962，A5 参照 5.38——F 6.338 已把与 A5 的差距从 +66% 收到 +18%。
3. **Lowlat：直接日历（D）才是大头**。D−W 合计 **−770.165 µs（−10.79%）**——剩余业务依赖全部直绑 HSCB 组（29 组、29,503 等待事件/轮、8,913 预绑定行）后，整图 L0 从 7,139.575 直降至 6,369.409，两序一致；全卡空白从 676.077 缩至 174.582（−74%），L2 核窗口 7,286.979 → 6,558.361。混合计数（GM 回退）在 Lowlat 上的整图代价远超此前估计。
4. **Lowlat 上全图屏障（F）相对 D 反而略亏**：F−D **+93.811 µs（+1.47%）**，两序一致（+93.570 / +94.051）——367 处屏障（1 C / 175 V / 191 MIX）带来 30,132 屏障等待/轮，交接虽缩短（投影均值 0.289 → 0.246，F−D 37/43 对更短；含计数等待的投影从 43/43 降至 7/43），但屏障指令在全图的插队代价在 Lowlat 上大于收益；F−W 仍 **−676.355 µs（−9.47%）**。
5. **F 的投影交接为全系列最优**：0.246 / P50 0.239 / P95 0.295，对 W 38/43 对更短（−0.045/对），优于 E2 的 0.257 与 W 的 0.291；但 O-B 预绑定 0.0/860 行（F 的屏障路径未对 O-B 行预绑定）。
6. 三组 Lowlat L0 分布都极紧（P95−P50 < 3 µs），批间差异可信；INFO 行数 0，无异常日志。
7. **小结**：六段链上"直接日历 + 全图 HWTS"兑现了 A5 式屏障的全部预期（−28.78%，反超 1 µs 模型）；Lowlat 上最优组合是"直接日历、不开屏障"（D，−10.79%），屏障只改善交接不改善整图。两种图的最优策略不同，是否按图型自适应选择（链式开屏障、宽图直连）属蓝区决策。

## 归档

`D:\A6-PORT\bluezone-1203\hscb-full-20261218\`：feedback.md、details.json、full.json、prepare.log、collect.log、full_calendar.py、full_hwts_evidence.py。黄区保留 `simpler-a6-full.TaokVxmI` 原始目录。
把新目录下 `build/full-calendar/feedback.md` 全文贴到这里，附 CANN 版本和中断情况。脚本完成六段链后先保存一次，Lowlat 完成后更新同一份报告。遇到设备超时立即停下，保留现场。若中途报错，贴已生成的报告、最后执行的用例和组别、第一条报错及前后各 5 行。原始日志、`details.json` 和泳道留在黄区。

<!-- 全图 HWTS 回填开始 -->

等待 A6 实测。

<!-- 全图 HWTS 回填结束 -->

## 1. 下载和准备

打开 12 月 16 日完成 48 趟的 `simpler-a6-mixed.*` 仓库，启用当时的 CANN 9.3.0 和 Python 3.11 虚拟环境。这一步从 `build/mixed-suite/W` 复用六段链、Lowlat 的输入、业务 kernel 和 runner，并复用 W 的原版 Lowlat 运行库。脚本在相邻目录下载新代码，仅为 D、F 编译运行库。

~~~bash
(
  set -eo pipefail
  old=$(git rev-parse --show-toplevel)
  base="$old/build/mixed-suite"
  test -f "$base/matrix.json" && test -f "$base/W/lowlat/prepared/build.json" && \
    test -f "$base/W/prepared/full_wave_mix_chain/prepared.json" || {
    echo "Open the completed mixed-suite checkout"; exit 1
  }
  python3 -c 'import graphlib, sys; print(sys.executable, sys.version)'
  dst=$(mktemp -d "$(dirname "$old")/simpler-a6-full.XXXXXXXX")
  echo "New checkout: $dst"
  git clone --single-branch --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git "$dst"
  cd "$dst"
  git rev-parse HEAD
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  out="$PWD/build/full-calendar"
  mkdir -p "$out/tmp"
  export TMPDIR="$out/tmp"
  pin=$(cat pto_isa.pin)
  git init -q build/pto-isa
  git -C build/pto-isa fetch --no-tags --depth=1 "$old/build/pto-isa" "$pin"
  git -C build/pto-isa switch --detach FETCH_HEAD
  test "$(git -C build/pto-isa rev-parse HEAD)" = "$pin"
  python3 -B tests/support/a6_calendar/full_calendar.py prepare "$out" "$base" 2>&1 | tee "$out/prepare.log"
  echo "For step 2 run: cd '$dst'"
)
~~~

看到 `READY: six-stage D/F, Lowlat W/D/F` 后，执行最后一行打印的 `cd` 命令，进入新目录。

## 2. 同卡执行和汇总

在新目录执行。使用已分配的设备号，沿用队列要求。每个任务只跑一个用例的一组、一个阶段。两张图都关闭在线 PGO。每张图先通过 L2 的正确性和排表检查，再跑两批 L0。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/full-calendar"
  test -f "$out/full.json" || { echo "Open the prepared HWTS checkout"; exit 1; }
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
  python3 -B tests/support/a6_calendar/full_calendar.py collect "$out" --device "$device" 2>&1 | tee -a "$out/collect.log"
)
~~~

| 用例 | L2 顺序 | L2 每组预热 + 正式 | L0 正序、逆序 | L0 每组每批预热 + 正式 |
| --- | --- | ---: | --- | ---: |
| 六段 MIX 链 | D → F | 2 + 10 | D → F，F → D | 3 + 10 |
| Lowlat | W → D → F | 0 + 3 | W → D → F，F → D → W | 1 + 10 |

W 是之前的混合计数基准。D 和 F 都让剩余业务依赖直接走 HSCB，F 开启全图 HWTS。重点看 F−D 的两批 AICore L0 差值，再看 F−W。报告同时列出六段链的五处间隔、Lowlat 全卡空白、预绑定和 43 对投影交接。

若只在两趟之间中断，在同一新目录、同一设备上再次执行第二段即可复用已通过校验的数据。全部跑完后，把第二段的 `collect` 改成 `report` 可离线重新汇总。
