# A6 日历调度 · CntNotify 首跑交接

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

## 首轮结果填在这里

把 `$BATCH/feedback.json` 的短结果填进本表；可选旧 GM 原子版另取 `$BATCH/gm-atomic-result/summary.json`。黄区执行脚本即可，蓝区负责比较和后续代码改动。

| 回填项 | 黄区结果 |
| --- | --- |
| 环境 | SoC、逻辑卡号、CANN/CCEC、Simpler 提交、批次目录 |
| 1 · GM | 历史或新采、版本、L0 AICore / Device 均值、代表轮 t3→t4 |
| 2 · HSCB / 对端 DMB | 黄区已有材料位置；收发核型、核间路径、接收端观测和已验证的范围。蓝区复核前标为“已收到，待分析” |
| 3 · CntNotify | 两次 INC 读数、六段链槽数、434 次执行、五处间隔；SWA 的 25 份参考、645 次执行、两用例 L0 |
| 首次失败 | 步骤名、首条错误、对应日志及已完成步骤 |
