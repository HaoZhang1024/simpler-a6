# A6 日历调度 · 黄区执行和回填

本仓提供 A6 的 `host_build_graph` 日历、两种用例、冻结输入和参考输出。设备为 Ascend960、54 个 AIC 加 54 个 AIV。默认完成计数使用 STARS CntNotify：前驱向 `SET + 0x20` 写 1，后继读 SET，达到阈值后放行。A6 是否能用 HSCB 进一步缩短核间交接，等现场已有材料回传后再设计同卡对照。[性能数据与口径](comparison.md)

## 已在设备 0 开跑的批次

如果已经用 `26cd74733` 启动了 `yellow-layout54`，让它跑完，直接回填现有结果。当前版本后续更新不影响正在运行的进程。

上一批在 Host 分配状态时拒绝了 54 个 cluster。旧版把上限写成 `108 / 3 = 36`；修复后用平台定义，在 A6 取 54，在 A5 取 36。蓝区复现了旧版 `plan_layout` 返回 false；相同输入在修复后的 L0、L2 均通过，超出 54 组仍被拒绝。黄区已经测过 GM 快版、设备识别和单核 INC，并登记了四份 HSCB 材料。[首批原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/835645b2a35b3e51417aa74f7f931a9d1cdf060c/docs/zh-cn/a6-calendar/README.md#批次与环境)

如尚未开始复跑，在**原来的本仓 checkout 和本仓 venv** 下执行。第一条 Python 命令可在占卡前运行，第二条需使用原批次的同一台主机、同一张已分配的卡。

```bash
git pull --ff-only
export OLD_BATCH="$PWD/build/yellow-20261201"
export BATCH="$PWD/build/yellow-layout54"
python tests/support/a6_calendar/yellow.py prepare "$BATCH" --resume-from "$OLD_BATCH"
python tests/support/a6_calendar/yellow.py run "$BATCH" --device "${TASK_DEVICE:?填入已分配的原设备号}"
```

新批次复用已经校验的独立结果与 HSCB 登记，重建修复后的日历及 SWA 调用包，补跑六段链和 SWA。返回 `$BATCH/feedback.json`，原批次保留。

## 新环境首次准备

源码只取本仓及仓根 `pto_isa.pin` 固定的 PTO-ISA。加载现场 CANN 9.3.0，使用本仓 `.venv` 和 `build/`。已有现场 Python 依赖时可直接复用，native 模块通过 CMake 和 nanobind 2.x 构建。

```bash
git clone --single-branch --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git
cd simpler-a6
source /usr/local/Ascend/cann-9.3.0/set_env.sh
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
export BATCH="$PWD/build/yellow-$(date +%Y%m%d-%H%M%S)"
python tests/support/a6_calendar/yellow.py prepare "$BATCH"
python tests/support/a6_calendar/yellow.py run "$BATCH" --device "${TASK_DEVICE:?填写本次分配的逻辑设备号}"
```

默认工作流校验本卡 SET/INC 后执行六段链和冻结 SWA。已成功的步骤在同一批次中复用，失败日志留在相应尝试目录。正确且干净的 `build/pto-isa` 会直接复用；冷启动时，脚本先取得并验证新 checkout，再发布到本仓的受管路径。其他工程的源码和构建目录均不参与。

要新测 GM 时，在同一批次的 `prepare` 命令末尾加 `--compare-gm`（普通设备读），或选 `--compare-gm gm-atomic`（原子加零读）。例如：

```bash
python tests/support/a6_calendar/yellow.py prepare "$BATCH" --compare-gm
python tests/support/a6_calendar/yellow.py run "$BATCH" --device "$TASK_DEVICE"
```

两版使用本仓同一套 HBG 日历、六段链和 PTO-ISA。默认 CntNotify 的产物位于 `build/lib/a6`，可选 GM 产物在本仓 `build/a6-comparison/<模式>/` 下单独构建。脚本核对后端、业务 callable 和观测到的排表，分别报告结果。

## 三项任务

| 任务 | 范围和通过条件 | 黄区回填 |
| --- | --- | --- |
| GM 完成计数 | 已有同卡 GM 快版 L0 均值和十轮 L2，可用于选择观察点。需要新的同实现 GM 对照时，使用本仓的六段链和排表，生产者原子加一，后继选用普通设备读或原子加零。对比时核对业务输入及核上排表。 | 区分历史参考与本仓本批新测，列明后端、AICore / Device L0 和 t3→t4 |
| HSCB 核间通知 | 回传已有材料即可。蓝区关注哪个物理核发给谁、写到什么位置、接收端如何读回或放行；进一步判断是定向通知还是组屏障。 | 材料出处及已有结论。内网链接可附能转述的接口名、收发角色和一段实际输出，无需新开一轮逐指令试验 |
| CntNotify 日历 | 单 C 核两轮独立启动应各读回 `[0,1,2]`。六段链核查六路输出、padding 和 434 次成员执行。冻结 SWA 核查 15 个计算任务、19 个业务核、25 份参考和 645 次执行。 | `chain` 和 `swa` 的绑定槽数、校验、L0、代表轮 L2；失败时回填首条错误 |

六段链与 SWA 的 L0 各预热两轮并取十轮正式样本，L2 单独采集。六段链对齐“上段最晚返回 → 下段最早入核”，重点分析 54 个 MIX block 汇入一个 MIX block 的 t3→t4。日历和业务核在 A6 上正常执行后才能评价计数通路时延；准备阶段的报错单列。

## 首轮结果填在这里

| 项目 | 当前状态 |
| --- | --- |
| 环境 | 逻辑卡 0，Ascend960DT_966B7，54C+54V，CANN 9.3.0（1022） |
| 已有 GM 实测 | AICore L0 24.598 µs，Device L0 184.399 µs；t3→t4 十轮中位数 2.749 µs，最大 9.962 µs |
| HSCB 新材料 | 四份原始资料已在黄区登记，蓝区等待可读取的报告或摘录 |
| CntNotify 单核 | `SET + 0x20`，两轮均为 `0→1→2` |
| 修复后六段链 | 待填六路校验、434 次执行、五段交接、AICore / Device L0 |
| 修复后 SWA | 待填 25 份校验、645 次执行、L0 和代表轮 L2 |
