# A6 日历调度 · 黄区执行和回填

本仓提供 A6 的 `host_build_graph` 日历、两种用例、冻结输入和参考输出。设备为 Ascend960、54 个 AIC 加 54 个 AIV。默认完成计数使用 STARS CntNotify：前驱向 `SET + 0x20` 写 1，后继读 SET，达到阈值后放行。A6 是否能用 HSCB 进一步缩短核间交接，等现场已有材料回传后再设计同卡对照。[性能数据与口径](comparison.md)
## 批次与环境

- 仓库：simpler-a6 @ calendar-cntnotify。首轮 commit `52dad1f2ae2a8d1947af2e063ebd4f415139acd0`；**修复补跑 commit `26cd74733804e46ce057523f892042d93d86522d`**（蓝区 12-01 推送 "Fix: size the A6 calendar layout for 54 clusters"，pto_isa.pin 不变 `d5008d76`）
- 批次：首轮 `build/yellow-20261201/`；修复补跑 `build/yellow-layout54/`（`--resume-from` 导入首轮 gm/gm_build/gm_live/probe_build/board/inc，重建 runtime+swa_build；feedback.json revision 校验通过）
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

## 任务 3 · CntNotify 日历 —— 完成（修复补跑通过）

### 单核探针（首轮，补跑批次复用）

- **probe_build / board**：cntnotify_probe 构建过、设备识别过（如上）。
- **inc**：`{"passed": true, "mapping_bytes": 4, "inc_offset": 32, "readings": [[0,1,2],[0,1,2]]}` —— **A6 的 INC 别名偏移实测 = 32（0x20）**，即前驱写在 `SET+0x20`（A5 为 +0x08）；两轮读数 0→1→2 正常递增，SET/INC 行为符合预期。

### 首轮 chain/swa 失败与定位（已由蓝区 26cd74733 修复）

首轮（52dad1f2）chain 两次 + swa 手动一次，确定性同错：`RunPreparationRefused: prepare_native_run failed with code -1000`（= PTO_RUNTIME_ERR_INTERNAL）；host 诊断行 `[ERROR] publish_calendar_state: [state.h:431] A5 HBG calendar: state layout overflow`，`plan_layout`（region_plan.h:121）拒绝。定位结论：`SCHEDULER_CLUSTER_CAPACITY = SCHEDULER_WORKER_CAPACITY/3 = 108/3 = 36` < A6 960 的 54 clusters（54C+54V，108 lanes/54 blocks）。蓝区修复：`SCHEDULER_WORKER_CAPACITY = PLATFORM_MAX_CORES`、`SCHEDULER_CLUSTER_CAPACITY = PLATFORM_MAX_BLOCKDIM`（scheduler_types.h），并在 state.h 拒绝时打印全部入参。旧失败现场保留在首轮批次 `chain-xs5adr0v/`、`chain-6dc3l2h2/`。

### 修复补跑结果（batch `yellow-layout54`，2026-12-02，feedback.json chain/swa 均 status ok）

**chain（chain-dfj4hsys）**：L0 10 轮（+2 warmup）每轮"六段输出与 padding"全部验证通过（verified_outputs 60）；L2 1 轮（+2 warmup）同样全过（verified_outputs 6）。六段 t0~t5 成员 54/108/54/108/2/108，共 434 次执行，bind_slots [2]：

| 指标              | 值                                                           |
| ----------------- | ------------------------------------------------------------ |
| L0 aicore µs      | mean 25.4426 / median 25.162 / min 24.097 / max 26.709       |
| L0 device µs      | mean 529.1911 / median 546.6305 / min 454.782 / max 596.921  |
| L2 worker_wall µs | 28.832                                                       |
| handoff µs        | t0→t1 3.824 / t1→t2 7.824 / t2→t3 1.44 / **t3→t4 1.984** / t4→t5 1.401 |
| t3→t4 分解 µs     | last_return→last_issue 0.086（108 completion issues）/ last_issue→cube_inputs_ready 1.26 / cube_inputs_ready→first_start 0.638 |

（对照：首轮 gm run9 t3→t4 9.753 µs、gm_live L2 十轮中位 ≈2.7 µs，本批 chain L2 t3→t4 1.984 µs 一致。）

**swa（swa-vwmgsf6k）**：L0/L2 各 **25 个参考缓冲每轮全部验证通过**；L0_aicore 255.1194 µs、L0_device 778.5914 µs；L2 645 次执行 worker 255.85 µs（schedule 末任务 34 号 217.109→255.85 µs 收尾），bind_slots [5]。构建指纹：simpler `26cd74733804`、fixture `2f3053ca0`、pto_isa `d5008d76`。

### HSCB 报告短摘录（README 要求随回执附"收发核、接口、实际观察"）

- **收发核**：每核一个邮箱对（HSCB 物理地址，按核 stride 0x20000）；AIC wait=`0x21C000000+0x20000×core`、AIV wait=`0x21C010000+0x20000×core`，record=+8。AIC/AIV 独立基址 → **Cube↔Vector 双向定向通知与组屏障均支持**；到达者写自己 record 口（payload 含 17 位 notifyIdx = groupID+77824+160×acsqId），等待者向自己 wait 口写订阅（notifyIdx、期望数、目标 short reg），硬件按 notifyIdx 路由计数；GroupSync 默认 scb_id=13，置 1 后 `SetIpcShortRegImpl(scb_id,0)` 清零复用。
- **接口**（本机 CANN 9.3.0 bisheng 内建，`AscendC::Hscb::`）：`__st_hscb`（Store，异步写 8/16/32/64 位）、`__ld_hscb_u8/u16/u32/s64`（Load）、`__sync_hscb`（Sync，先等指定 pipe 完成再写，数据落定语义，可挂 MTE3）、`__wait_ast_scb`（WaitSpr，事件等待本核 short reg，非轮询）、`__atom_add/min/max/cas/exch_hscb`（32/64 位原子）、`__red_add/max/min_hscb`（规约）。
- **实际观察**：resmap 实测（设备 0，2026-11 上旬）HSCB_AICORE 资源窗存在且 CP1(aicpu_scheduler) 会话可映射（窗口 0x4096B）；RES_AICORE/CP1 每 res_id 独立 2 MiB 窗（1MiB AIC + 1MiB AIV@+0x100000，70 物理槽=2×35，MAX_AICORE_NUM=140）；CP2 映射被拒（rc=65534）。**到齐计数由硬件承载**：wait 订阅 payload 含 EXPECT_NUM（memNum<<32），收满 memNum 个 arrive 才置 short reg=1，软件无需 FAA/CAS 计数循环。如实标注：本批为接口/资源/参考实现级证据，HSCB 指令级读写未实测。

## 环境披露（对蓝区重要）

1. **gm_source 私仓不可达**：默认拉 mihudaner/simpler-a6（404），改用 `--gm-checkout /npu/w00949861/pypto/simpler`（该 checkout 恰在 pin `2f3053ca0`）。
2. **pto-isa pin 获取坑 + pristine 检查脆弱性（12-01、12-02 两次踩中）**：pin `d5008d76` 在 github hw-native-sys/pto-isa **全量 clone 中存在**，但 `simpler_setup/pto_isa.py` 的 `clone --no-checkout` + checkout 流程拿不到它（github 3 次 + gitcode 回退 1 次全部 "could not be checked out"；gitcode 镜像落后、无此 commit）。12-02 补跑又复发一例：NFS 高负载（load 14）下 `_is_pristine_at_commit` 的 `git status --porcelain` 超过 30s 超时 → 误判"不干净" → **删除了手动放好的 pristine checkout** 再走必败重 clone。低负载时（load 2，git status 4.3s）同一 checkout 直接通过。建议：超时与"脏"分开处理（超时不删、退避重查），并让 pin 可被脚本自身 clone 流程获取；否则干净环境/高负载环境 prepare 必挂。
3. **007 checkout 的 build/ 被早期污染构建写入**（源码与受管文件未动，`git status` 的 M/?? 均为同事自身文档/结果改动）：
   - `build/lib/a6/onboard/host_build_graph`（外来物，calendar 分支源码的产物）：**已删除恢复**
   - `build/cache/a6/onboard/percounter/*`、`build/lib/a6/{dispatcher, onboard/percounter}`：由 007 自身源码（同 pin `2f3053ca0`）同源重建，与同事自编产物等价（原 cache 命中记录 hash 前后一致）；保留未删（删除会使 007 的 build 目录比事发前更空）
   - 成因：本地 Python 环境曾继承 miniconda 基座指向 007 树的 editable finder，`PROJECT_ROOT` 被解析到 007 树。已修复（封闭 venv），修复后 gm_build 产物已正确落在批次 scratch 目录，后续构建不再触碰 007 树。
4. **拉取 26cd74733 后 `.venv` 旧编译扩展被 `_assert_bindings_match_source_tree` 正确拦截**（built from 52dad1f2 vs tree 26cd74733，防 struct 布局错读），按提示 `pip install --no-build-isolation -e .` 重建即过——校验按设计工作，无需蓝区动作，记录备查。

## 待蓝区

1. ~~修复 `plan_layout` 拒绝~~ **已修复（26cd74733）并在 `yellow-layout54` 批次真机验证通过**（chain 六段 434 执行全过、swa 25×L0/L2 参考缓冲每轮全过）。
2. `simpler_setup/pto_isa.py` 健壮性：见环境披露第 2 条（30s 超时误删干净 checkout + 自动 clone 拿不到 pin `d5008d76`）。
3. 决定 007 树 `build/` 写入残留的处置（唯一外来物已删，同源等价产物已保留）。
4. HSCB 后续：如安排"HSCB/CntNotify 同一条依赖边"对照实验，参考本回执短摘录与 `hscb-evidence-20261201.md` §7（GroupSync 类不在本机 CANN 9.3.0，需 asc-devkit 新工具链或按参考实现 ~80 行模式用 Hscb:: 原语移植；CntNotify 侧 A6 实测 issue 0.616µs、读 ~1.2µs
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
