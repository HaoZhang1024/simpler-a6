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

### 1. 下载并在 A6 工具链上构建

使用有私仓读取权限的 GitHub 账户。在已有 CANN 9.3.0、CCEC、CMake、Ninja 的 Linux 环境中执行。若现场 CANN 安装在其他目录，第一行改为对应的环境脚本。Python 构建需要可导入的 `nanobind>=2,<3`、`cloudpickle` 和用例所需 Python 包，可复用现场包或内部 wheel。

```bash
source /usr/local/Ascend/cann-9.3.0/set_env.sh
git clone --branch calendar-cntnotify --single-branch https://github.com/HaoZhang1024/simpler-a6.git
cd simpler-a6
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
set -o pipefail
mkdir -p build
bash tests/support/a6_calendar/build_a6.sh 2>&1 | tee build/a6-calendar-build.log
```

构建工具按仓内 `pto_isa.pin` 准备 `build/pto-isa`，两份源码为 Simpler 和 PTO-ISA。用现场已有的 PTO-ISA 检出时，将干净、固定版本的 checkout 放在该路径。首次完成后可复用同一工作目录及编译缓存。

### 2. 单卡运行六段链

在已分配给本次测试的 A6 卡上执行，`TASK_DEVICE` 为单个逻辑设备号；手工分配时可直接用该号码替换。输出目录每批使用新名字。L0 和 L2 各预热两轮，分别保留 10 轮时延和 1 轮详细泳道。

```bash
case_dir=tests/support/a6_calendar
out="$PWD/build/a6-cntnotify-$(date +%Y%m%d-%H%M%S)"
bash "$case_dir/run_full_wave.sh" "${TASK_DEVICE:?填写已分配的 A6 逻辑卡号}" "$out"
```

看 `$out/summary.json`。通过时，两级记录都有 CntNotify 完整绑定、日历模式及输出校验。六段按 C、MIX、V、MIX、单 block MIX、MIX 执行，成员次数为 54、108、54、108、2、108。L0 用 AICore wall 与 Device wall 衡量整轮，L2 从原始周期计算五次相邻段间隔，优先看 t3→t4。GM 版旧 run9 的 9.753 µs 用于选择观察点。评估 HSCB 时应在本次同一张卡、同一份日历上另做成对测量。

### 3. 运行冻结 SWA

六段链通过后，使用同一仓库、同一张卡和同一份 runtime。下面的组包步骤可在申请设备前执行。它只编 SWA 需要的 19 个核，校对 25 份参考和任务表后生成新的运行包。准备路径使用新目录；对同一提交复测可直接运行已生成的包。

```bash
case_dir=tests/support/a6_calendar
python "$case_dir/swa/prepare.py" --pto-isa "$PWD/build/pto-isa" --build-dir "$PWD/build/a6-swa"
out="$PWD/build/a6-swa-results-$(date +%Y%m%d-%H%M%S)"
bash "$case_dir/swa/run.sh" "${TASK_DEVICE:?填写已分配的 A6 逻辑卡号}" "$PWD/build/a6-swa" "$out"
```

回填 `$out/summary.json` 中的 25 份参考校验、15 个计算任务、645 次成员执行、L0 样本与 L2 各任务首末时刻。该工作量来自 007 的冻结切口，见[既有性能口径](comparison.md)。

## 首轮结果填在这里

| 项目 | 黄区回填 |
| --- | --- |
| 环境 | 日期、逻辑卡号、SoC、CANN/CCEC、Simpler 提交、`pto_isa.pin`、输出目录 |
| 六段链功能 | CntNotify 日志中的 `slots / expected`、日历模式、两级输出校验、每轮执行数 |
| 六段链 L0（µs） | 10 轮 AICore wall 与 Device wall 的均值、最小值、最大值，保留逐轮样本 |
| 六段链 L2（µs） | t0→t1、t1→t2、t2→t3、t3→t4、t4→t5；另填 t3 完成上报至 t4 看到输入、看到输入至起核 |
| SWA | 功能校验、任务与成员数、AICore / Device L0 和代表 L2，注明工作量配置 |
| 首次失败 | 阶段与首条错误、实际槽位数、失败任务或缺失样本；保持原始结果在黄区 |

蓝区与黄区按这张表交换结果。保留 `summary.json`、代表轮原始 L2 和对应日志，回填数字时注明测量级别。后续在相同 A6 排表上对照 CntNotify 和 HSCB。
