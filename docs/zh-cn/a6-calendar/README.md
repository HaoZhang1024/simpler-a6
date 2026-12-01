# A6 日历调度 · CntNotify 首跑交接

## 黄区本次只补六段链和 SWA

设备 0 的上一批已完成 GM 板测、单核 INC 和 HSCB 资料登记。两个业务用例都在 Host 的 `plan_layout` 被拒绝，尚未进入业务核。A6 正确算出 54 个 1C1V 组，旧版布局上限却写成 `108 / 3 = 36`。修复后按平台容量建立布局，A6 可用 54 组，A5 可用 36 组。原版对 54 组返回 false；修复后 L0 和 L2 均通过同一 CPU 回归用例，55 组仍会被拒绝。

在**原 Simpler checkout、原来已跑通的封闭 venv 和同一台主机**更新分支，保留 `build/yellow-20261201` 与固定 pin 的 `build/pto-isa`。下面第一条 Python 命令用于占卡前准备，第二条在分配回原逻辑 0 号 A6 后执行。

```bash
git pull --ff-only
export OLD_BATCH="$PWD/build/yellow-20261201"
export NEW_BATCH="$PWD/build/yellow-layout54"
python tests/support/a6_calendar/yellow.py prepare "$NEW_BATCH" --resume-from "$OLD_BATCH"
python tests/support/a6_calendar/yellow.py run "$NEW_BATCH" --device "${TASK_DEVICE:?填写原批次的逻辑卡号}"
```

新批次检查旧结果的版本、设备与产物，再复用通过的 GM、设备识别和 INC；重新构建当前 runtime 和 SWA 包。六段链通过后自动跑 SWA。回填新 `feedback.json` 的 `chain`、`swa` 两项或第一条新错误。HSCB 四份材料继续按已登记处理，蓝区目前只能看到文件名和摘要；如需分析新机制，请随回传附原报告里收发核、接口和实际观察的短摘录。007 源码目录里已有的 `build/` 保留给该 checkout 的使用者。

本轮在一张 Ascend960 上建立日历调度的 CntNotify 基线。六段 MIX 链验证多个前驱完成后，后继核何时开跑。SWA 验证同一套日历能否正确执行业务图。目标机器为 54 个 AIC 加 54 个 AIV，按 54 组 1C1V 排表。[已有数据和比较口径](comparison.md)

## 蓝区交付

| 位置 | 内容 |
| --- | --- |
| [日历排表](../../../src/a5/runtime/host_build_graph/host/calendar_plan.h) 与 [核上执行](../../../src/a5/runtime/host_build_graph/aicore/calendar_loop.h) | 在主线 `host_build_graph` 中保留当前日历，接入 007 的 A6 单 V 核映射、MIX 放行和核侧上下文。按平台选择 1C1V 或 1C2V。 |
| [寄存器入口](../../../src/a5/platform/include/common/soc_sram_addresses.h) 与 [日历绑定](../../../src/a5/runtime/host_build_graph/host/state.h) | A6 后继从 CntNotify SET 读计数，前驱向同一个计数器的 `SET + 0x20` 写 1。绑定时检查槽位数、地址对齐和槽间冲突；资源不足时返回错误。A5 继续使用 `+0x08`。 |
| [构建脚本](../../../tests/support/a6_calendar/build_a6.sh) 与 [六段链](../../../tests/support/a6_calendar/run_full_wave.sh) | 在本机工具链上生成 A6 Host、AICPU、AICore、dispatcher 和业务核。从当前 checkout 加载代码，校验六个输出和 padding，按阶段复核全部 434 次 worker 执行。 |

当前覆盖普通同步完成、MIX 和 `sync_start`。A6 的 SET/INC 已有实卡证据，defer 所需的原子 OR 地址仍待验证；本版遇到需要异步完成的 kernel 会返回错误。日历表、参数与计时缓冲区仍按主线布局驻留内存。

蓝区在 CANN 9.3.0、主线固定的 PTO-ISA `d5008d76` 上实际构建了上述四类 runtime 产物、六段链 callable 和冻结 SWA 的 19 个设备核、runner、plan、callable。A6 1C1V 的两项 CPU 日历测试覆盖 108 个 worker 的排表、DONE 地址、MIX 交接和数值；原 A5 的 33 项核上日历执行测试也通过。A6 真机的数值结果和时延由下面的步骤取得。

## 黄区执行

蓝区已在 CANN 9.3.0 上实际编出 `ld_dev` 和备用 `atomicAdd(0)` 两份旧 GM 运行包、当前 CntNotify 单核诊断、六段链和 SWA。已验证同一批次二次准备会复用结果，登记 HSCB 文件或链接不会启动设备。黄区负责在已分配的 A6 上采样。

这次要回答三个问题：在本卡上 GM 完成计数要多久；黄区新发现的 HSCB 机制能通知谁、怎样判定到齐；在当前主线日历上 CntNotify 的实际交接和整图时延是多少。任务 1、3 共用一张 54C+54V 的 Ascend960。任务 2 等已有结果回传，独立登记。共用一个批次目录，成功步骤可复用，原始结果留在黄区。

| 任务 | 黄区执行什么 | 结果填在哪里 |
| --- | --- | --- |
| 1 · GM 完成计数 | 核对 007 已报的两版均值及 run9 的 434 次执行。本卡默认新采 `ld_dev(GM)`，原子加零的慢版复用已有结果 | `feedback.json` 的 `gm` 是历史记录，`gm_live` 是本批新采。两者分开回填 |
| 2 · HSCB 与对端 DMB | 回传黄区已获得的报告、日志、泳道或内部链接。请标明这批证据实际覆盖了指定核寄存器读写、定向通知、组屏障中的哪一种；没有记录的项留空 | 直接填文末 HSCB 行，或用下方登记命令写入 `feedback.json` 的 `hscb`。蓝区据此定下一次完整对照 |
| 3 · CntNotify 日历 | 先用单 C 核快速校验本卡 SET/INC 映射，再跑六段链和冻结 SWA。六段链校验六路输出及 padding，SWA 校验 25 份参考 | `inc`、`chain` 和 `swa`。脚本摘出 L0、L2、绑定槽数、五次交接和 t3→t4 的发布至观察时间 |

### 1. 不占卡准备

用有私仓读取权限的账号下载。已有 checkout 只需在该分支执行 `git pull --ff-only`。在现场加载 CANN 9.3.0 和项目虚拟环境。构建依赖与之前一致，使用 CCEC、CMake、Ninja 和 Python 的 nanobind 2.x。脚本按 `pto_isa.pin` 使用 `build/pto-isa`。

```bash
git clone --single-branch --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git simpler-a6-cntnotify
cd simpler-a6-cntnotify
source /usr/local/Ascend/cann-9.3.0/set_env.sh
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
export BATCH="$PWD/build/yellow-$(date +%Y%m%d-%H%M%S)"
python tests/support/a6_calendar/yellow.py prepare "$BATCH"
```

任务 1 默认在准备期自动取私仓 `mihudaner/simpler-a6` 的 `2f3053ca0`，把 `ld_dev(GM)` 版提前编好。黄区已有含该提交的 007 checkout 时，给 `prepare` 加 `--gm-checkout /实际路径/007` 可省去重新下载。若本批只需已回传的 GM 数据，给 `prepare` 加 `--gm-archive-only`；上卡阶段记住此选择。007 使用其原 PTO-ISA `45435c062`，当前 CntNotify 分支使用 `d5008d76`，各自独立编译。两版六段链输入和参考逐文件核对，版本差异仍影响时延归因。

### 2. HSCB 新发现回传（可随时做）

黄区只需转交已有材料，无需为填表再做实验。最有用的是实际接口/指令、哪种核发给哪种核、接收端观察到什么，以及这次运行的设备和日志。若材料里已有“先发后等”、跨轮复用、数据可见性或时延，也一并带上。现有的 54 Cube 集合屏障和指定对端的 DMB 访问分别记录。对于直接访问 DMB 的结论，优先看接收物理核自己读回本轮的新序号。

登记原文、截图或链接时可重复使用 `--result`。这个命令只把文件位置和校验信息或链接记进本批反馈，不用申请卡。蓝区无法打开内网链接时，随回传附上已有结论或关键输出的一小段摘录即可。

```bash
python tests/support/a6_calendar/yellow.py hscb "$BATCH" --result /实际路径/黄区已有报告.md
```

蓝区根据回传确认通知语义、资源生命周期和适用核型。若证据支持定向通知，下一次只安排一组完整的同卡实验：固定日历、kernel 与 CntNotify 完成阈值，在同一条实际依赖边切换 HSCB 提醒开关，比较末个前驱完成至后继起核以及整链 L0。若新机制本身承载到齐计数，则另行说明等价的阈值和释放条件。


### 3. 拿到单卡后执行 GM 和 CntNotify

在同一源码目录和虚拟环境执行。使用上一步打印的批次绝对路径。如果设备任务启动了新 shell，重新加载 CANN、激活 `.venv` 并设回该路径。

```bash
python tests/support/a6_calendar/yellow.py run "$BATCH" --device "${TASK_DEVICE:?填写已分配的 A6 逻辑设备号}"
```

脚本先查询所分配设备的 SoC 和 C/V 核数，默认运行新编的 GM 六段链；随后 CntNotify 使用独立的 Cube 进程保持 `CP1 + RECORD` 映射，两次启动都应从 SET 读到 `[0,1,2]`。通过后六段链预热 2 轮、正式 L0 10 轮，另采 1 轮 L2；检查 434 次成员执行和 `slots == expected`。最后运行 SWA，检查 645 次执行和逐轮参考输出。若只需复现 INC 映射问题，在 `run` 后加 `--probe`。每步的首个错误和原始输出在该步的 `console.log`。

### 需要单独复测旧 GM 原子轮询时

旧卡报告已有 `atomicAdd(0)` 和 `ld_dev` 对照。若本次专门要比较同卡两种 GM 指令，额外使用以下命令。先准备，分到卡后再执行 `collect`。

```bash
bash tests/support/a6_calendar/gm/run.sh prepare atomic "$BATCH/gm-atomic-build" /实际路径/007
bash tests/support/a6_calendar/gm/run.sh collect "$TASK_DEVICE" "$BATCH/gm-atomic-build" "$BATCH/gm-atomic-result"
```
## 批次与环境

- 仓库：simpler-a6 @ calendar-cntnotify，commit `52dad1f2ae2a8d1947af2e063ebd4f415139acd0`（pto_isa.pin `d5008d76`）
- 批次：`build/yellow-20261201/`（feedback.json 完整，revision 校验通过）
- 设备：0 号卡 Ascend960DT_966B7，**54 AIC + 54 AIV**（board identify: `{"passed": true, "soc": "Ascend960DT_966B7", "aic": 54, "aiv": 54}`）
- CANN 9.3.0（1022）。当日设备健康：board / gm_live / inc 全过，无 507018。

## 任务 1 · GM 完成计数 —— 完成

gm（007 报告复用，step gm-8rqq3wi2）：

| 指标         | lddev   | atomic（对照） |
| ------------ | ------- | -------------- |
| L0_AICore µs | 26.044  | 366.129        |
| L0_Device µs | 187.595 | 486.618        |
| L2_AICore µs | 29.383  | 372.006        |
| L2_Device µs | 245.809 | 604.538        |

run9_worker 27.732 µs；run9 gaps：t0→t1 1.618 / t1→t2 2.241 / t2→t3 2.470 / **t3→t4 9.753** / t4→t5 1.538 µs。

gm_live（本次新上卡采样，gm_build-9orpsu17 bundle，runtime `2f3053ca0`，callable `510b2ce4…`）：

- L0_aicore 24.598 µs、L0_device 184.399 µs（与 007 报告 26.044/187.595 一致，偏差 <6%）
- L2 t3→t4 十轮：2.724 / 9.962 / 2.774 / 2.005 / 2.964 / 2.874 / 1.629 / 2.619 / 4.242 / 1.802 µs（中位 ≈2.7，run2 出现 9.96 峰）

## 任务 2 · HSCB 证据回传 —— 完成

`yellow.py hscb` 已登记 4 个文件（sha256 入 feedback.json，status `received_pending_review`）：

1. `/npu/machine/z00880344/a6-swa-port/hscb-evidence-20261201.md`（4526 B，`da017a04…`）——现场证据报告（GroupSync 机制、AIC/AIV 邮箱地址、payload 编码、Hscb 原语清单、A6 CntNotify issue 0.616µs vs A5 0.133µs）
2. `hscb-refs/kernel_operator_group_sync_impl_arch_9201.h`（7003 B，`ba3e79ac…`）——asc-devkit 参考头快照
3. 4. 本机 CANN 9.3.0 的 `inner_kernel_operator_hscb_intf.h` + `dav_9201/kernel_operator_hscb_impl.h`

## 任务 3 · CntNotify 日历 —— 部分完成（chain/swa 被蓝区代码挡住）

### 已完成

- **probe_build / board**：cntnotify_probe 构建过、设备识别过（如上）。
- **inc（单核探针）**：`{"passed": true, "mapping_bytes": 4, "inc_offset": 32, "readings": [[0,1,2],[0,1,2]]}` —— **A6 的 INC 别名偏移实测 = 32（0x20）**，即前驱写在 `SET+0x20`（A5 为 +0x08）；两轮读数 0→1→2 正常递增，SET/INC 行为符合预期。

### chain 与 swa：确定性失败（需蓝区修复）

现象：`run_full_wave.sh 0 <capture>`（chain）两次重试、swa bundle 手动跑（`swa/run.sh 0 swa_build-izhzp00j/bundle <out>`）一次，**三次同一错误**：

```
_task_interface.RunPreparationRefused: prepare_native_run failed with code -1000
  (run_id=0 slot=0 generation=1 dispatch_id=0 run_epoch=1)
```

定位链（-1000 = `PTO_RUNTIME_ERR_BASE` = `PTO_RUNTIME_ERR_INTERNAL`，其定义注释明言"diagnosis is the log line that preceded it"）：

1. host 侧诊断行（`capture/L0/host-logs/host.<pid>.log`）：
   `[ERROR] publish_calendar_state: [state.h:431] A5 HBG calendar: state layout overflow`
2. 前置 INFO 正常：`RT2 bind: 7 tensors + 1 scalars, host orchestration mode` → `host-orch: submitted 6 tasks on host` → 绑定阶段即挂，**首个 run（run_id=0）准备就被拒**。
3. 代码位置：`src/a5/runtime/host_build_graph/host/state.h:431` → `plan_layout(...)` 返回 false（`host/region_plan.h:121`）。

`plan_layout` 返回 false 的全部分支（六段链的任务量不可能触发算术溢出，剩参数校验）：

- `cluster_count > SCHEDULER_CLUSTER_CAPACITY`（= `SCHEDULER_WORKER_CAPACITY/3` = **108/3 = 36**，`runtime/scheduler/scheduler_types.h:37-39`）
- `task_timing_workers > SCHEDULER_WORKER_CAPACITY`（108）
- `graph.invocation_count > table_task_count` / `mix_task_count > task_count`
- 各 `reserve` 的 uint64 算术溢出（本量级不可能）

**主要嫌疑：cluster 容量与 A6 960 拓扑不匹配。** 设备为 54C+54V（108 lanes，54 blocks）；`cluster_count = worker_count / PLATFORM_CORES_PER_BLOCKDIM`（state.h:282），而 MIX 逻辑按每 cluster 3 slots（1C+2V，`PLATFORM_CORES_PER_BLOCKDIM=3`，A5 式 block）假设。若 worker_count 取 108 且按 3 核/block 折算为 36 恰好压线；任何按 2 lanes/block（A6 的 1C+1V）或 54 clusters 的折算都会直接超 36 上限。建议：在 `plan_layout` 入口打印全部入参一次即可精确定位；同时核对 `PLATFORM_CORES_PER_BLOCKDIM` 与 A6 960 block 结构的匹配。

复现与现场（均在服务器）：

- 批次 `build/yellow-20261201/`：`chain-xs5adr0v/`、`chain-6dc3l2h2/`（各含 capture/L0/host-logs）
- swa 手动现场：`/npu/machine/z00880344/a6-swa-port/swa-manual-20261201/`
- prepare 侧全绿（gm/gm_build/runtime/swa_build/probe_build 全 ok）。跨提交复测使用页首的 `--resume-from` 命令，原批次保留。

## 环境披露（对蓝区重要）

1. **gm_source 私仓不可达**：默认拉 mihudaner/simpler-a6（404），改用 `--gm-checkout /npu/w00949861/pypto/simpler`（该 checkout 恰在 pin `2f3053ca0`）。
2. **pto-isa pin 获取坑**：pin `d5008d76` 在 github hw-native-sys/pto-isa **全量 clone 中存在**，但 `simpler_setup/pto_isa.py` 的 `clone --no-checkout` + checkout 流程拿不到它（github 3 次 + gitcode 回退 1 次全部 "could not be checked out"；gitcode 镜像落后、无此 commit）。期间该脚本会反复删除 `build/pto-isa`。手动放置 pristine checkout（全量 clone 后 `checkout --detach d5008d76`）即可走 warm-cache 路径通过。**干净环境跑 prepare 大概率踩同一坑。**
3. **007 checkout 的 build/ 被早期污染构建写入**（源码与受管文件未动，`git status` 的 M/?? 均为同事自身文档/结果改动）：
   - `build/cache/a6/onboard/percounter/{aicore,aicpu,host}`：clean rebuild 覆盖（12-01 21:1x）
   - `build/lib/a6/dispatcher`（21:20）、`build/lib/a6/onboard/percounter`（21:21）、`build/lib/a6/onboard/host_build_graph`（20:39）
   - 成因：本地 Python 环境曾继承 miniconda 基座指向 007 树的 editable finder，`PROJECT_ROOT` 被解析到 007 树。现场改用封闭 venv 后，gm_build 产物已正确落在批次 scratch 目录。

## 待蓝区

1. 修复 `plan_layout` 拒绝（chain + swa 全被挡，本批次数据只差这两步）。
2. 修复后通知黄区重跑 run（batch `yellow-20261201` 可复用，预计一次跑完）。
3. 决定 007 树 `build/` 写入残留的处置
## 首轮结果填在这里

把 `$BATCH/feedback.json` 的短结果填进本表；可选旧 GM 原子版另取 `$BATCH/gm-atomic-result/summary.json`。黄区执行脚本即可，蓝区负责比较和后续代码改动。

| 回填项 | 黄区结果 |
| --- | --- |
| 环境 | SoC、逻辑卡号、CANN/CCEC、Simpler 提交、批次目录 |
| 1 · GM | 历史或新采、版本、L0 AICore / Device 均值、代表轮 t3→t4 |
| 2 · HSCB / 对端 DMB | 黄区已有材料位置；收发核型、核间路径、接收端观测和已验证的范围。蓝区复核前标为“已收到，待分析” |
| 3 · CntNotify | 两次 INC 读数、六段链槽数、434 次执行、五处间隔；SWA 的 25 份参考、645 次执行、两用例 L0 |
| 首次失败 | 步骤名、首条错误、对应日志及已完成步骤 |
