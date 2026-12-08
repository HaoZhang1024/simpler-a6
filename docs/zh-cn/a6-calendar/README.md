# A6 HSCB 日历调度 · 黄区交接

12 月 7 日的七例验收已完成。旧版上卡提交为 `f377a7cd1`，完整结果和原始回执仍可复查。[七例验收表与王凯 011 对比](comparison.md#本仓-a6-七例验收表) · [12 月 7 日黄区完整回执](https://github.com/HaoZhang1024/simpler-a6/blob/bf0722ab333e9fabfd1b576388f1593622ce69aa/docs/zh-cn/a6-calendar/README.md)

本轮在官方 `main` 的 `d99a2dcfa` 上复核六段 MIX 链。上游新增了日历交接、Graph 边界和等待表改动，PTO-ISA 更新到 `b226bae3f`。六段链先沿用已验收的 SCB0 轮询方案。实测目标是确认同一输入全部通过、HSCB 等待及退场正常，并量出新的五处交接。12 月 7 日的表保留当时的实测版本。

| 顺序 | 执行项 | 回填位置 |
| ---- | ------ | -------- |
| 1 | 在 CPU 构建 A6 HSCB runtime 和六段链，检查 prepared | 本文末尾的构建状态 |
| 2 | 同一张 A6 依次采 L0 和 L2，各 1 轮预热和 10 轮正式 | 贴生成的 `rebase-summary.md` |

## 1. 下载并构建六段链

本次分支改写了历史。在旧目录旁新建 checkout，继续用原环境的 CANN 9.3.0、Python 和设备 0。构建只需要本仓源码及本仓 `pto_isa.pin` 指定的 PTO-ISA，准备入口会校验对应提交。

~~~bash
git clone --depth 1 --branch calendar-cntnotify https://github.com/HaoZhang1024/simpler-a6.git simpler-a6-hscb-rebase-20261208
cd simpler-a6-hscb-rebase-20261208
git rev-parse --short=12 HEAD
export PYTHONPATH="$PWD/python:$PWD"
export batch="$PWD/build/hscb-rebase-20261208"
mkdir -p "$batch/tmp"
export TMPDIR="$batch/tmp"
python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --six-stage-only
~~~

如需使用黄区已有的 PTO-ISA 镜像，在首次准备前把镜像检出到 `build/pto-isa`，使用本仓 `pto_isa.pin` 的提交。保留 Git 元数据。准备成功打印 `full_wave_mix_chain: 6 references, prepared`。上轮包的 ABI 和 PTO-ISA pin 属于旧 runtime，本轮用新产物。

## 2. 采集 L0、L2 并汇总

CANN 全局日志等级用 WARNING，和 12 月 7 日同仓对照及王凯 011 的计时条件对齐。有 `task-submit` 的机器在提交端运行，工具逐趟申请同一设备，各趟释放后执行下一趟。采用黄区已有独占终端的机器由终端提供 `TASK_DEVICE=0`。

~~~bash
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT
python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0 \
  --case full_wave_mix_chain --pass l0 --pass l2
python3 tests/support/a6_calendar/field_hscb.py report-chain "$batch"
cat "$batch/results/full_wave_mix_chain/rebase-summary.md"
~~~

报告检查 434 次成员执行、五个依赖阈值 54/162/216/324/326、终点 434/434 和每轮数值。记录 L0 的 AICore、Device，以及 L2 的计算下界、段内错峰和五处段间空白。优先看 t0→t1、t1→t2、t3→t4 是否继续偏大，再决定等待前检查、SCB0 轮询和 `WaitSpr` 的单变量对照。现成参照如下，均值单位 µs。

| 六段链指标 | 本仓 12 月 7 日 | 王凯 A6 011 |
| ---------- | --------------: | ----------: |
| AICore L0 | 9.812（WARNING） | 8.500 |
| Device L0 | 64.900（WARNING） | 78.228 |
| L2 五处段间空白之和 | 4.571（原批 L2） | 2.735 |
| L2 零间隙 / 固定 1 µs 模型 | 3.840 / 8.840 | 2.960 / 7.960 |

## 本轮黄区回填

- 构建状态及实测提交
- `rebase-summary.md` 全文
- 若某趟失败，附 `$batch/results/full_wave_mix_chain/<pass>/attempt-*/feedback.json` 的状态、首个错误和日志末尾。原始记录保存在该批次目录
