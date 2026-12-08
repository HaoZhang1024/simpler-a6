# A6 HSCB 日历调度 · 黄区交接
## 1. 测量条件

- 实测提交 **019cbf428**（port the validated A6 HSCB calendar to current main；运行时基于官方主线 d99a2dcfa），PTO-ISA pin **b226bae3f**（pto-isa PR #474，Linx CPU 模拟器合并）。分支头 aa4014343 仅改 README，未参与构建。
- worktree：`/npu/machine/z00880344/a6-swa-port/src/simpler-a6-hscb-rebase-20261208`（detached @019cbf428，本地含 2 个未提交构建补丁，见 §2）
- 设备 0（Ascend960DT_966B7，54 AIC + 54 AIV），CANN 9.3.0（1022），**全程 WARNING 日志等级**（`ASCEND_GLOBAL_LOG_LEVEL=2`，已随 feedback.json 记录）
- 协议：六段链 L0/L2 各预热 1 + 正式 10 轮；其余六例预热 2，L0 正式 10 轮、L2 正式 5 轮；冷 PGO 每例独立进程 2 轮。OR-Tools 9.15.6755 离线求解（30 s/轮）。
- **21/21 趟完成**。唯一异常：c2a_full/l2 首趟 `cntnotify_probe 0 --identify` 30 s 超时（瞬态，重试成功；失败趟 feedback.json 保留于 attempt-1796720896306282003）。

## 2. 构建状态与移植缺口（请蓝区修复）

七例 prepared 全过，但 019cbf428 落在主线 #3442（架构异步通信后端重构）之上有两处漏改，导致 CPU 构建失败；本地已按最小方式补丁（未提交，完整 diff 见 `port-fix.patch`）：

1. **`simpler_setup/runtime_builder.py` `_resolve_target_dirs`**：host_build_graph **aicore** 目标的 pto-isa include 条件只写了 a5。重基后 a6 aicore 同样编译 urma 头链（`lane_loop.h → async_completion.h → backend/urma/urma_completion.h → pto/comm/async/urma/urma_types.hpp`），缺 `${PTO_ISA_ROOT}/include` 导致 AICORE 构建退出码 2。修复：条件 `self._arch == "a5"` → `self._arch in ("a5", "a6")`。
2. **`tests/support/a6_calendar/swa/CMakeLists.txt`**：native-runner 的 4 个 ccu 源仍指向 `${COMMON}/platform_comm/ccu/`（#3442 已移至 `src/a5/platform/shared/host/ccu/`），且 include 列表缺 `src/a5/platform/include`（`comm/ccu/*.h` 新位置）。修复：改 4 个源路径 + 补 include 根。

旁证：`platform_embeds_pto_isa` 已含 a6、host 侧 PTO_ISA_ROOT 传递与消费均正常——仅上述两处漏改。UT 为 mock 构建未覆盖真机路径，建议补一条 a6 onboard 真构建用例。

## 3. 七例五列正式表（a6-calendar-table.md，µs，正式轮均值）

| 固定切片            | PGO L0 实测 |                                      零间隙理论下界 | 1 µs 调度模型 | PGO 相对 1 µs 模型 |
| ------------------- | ----------: | --------------------------------------------------: | ------------: | -----------------: |
| swa                 |     208.773 |                                             200.680 |       210.340 |             −0.74% |
| c2a_full            |     355.058 |                                             339.840 |       356.300 |             −0.35% |
| c1a_reindex         |     356.305 | 342.360（已证明下界；可执行上界 342.860，最优 1/5） |       355.380 |             +0.26% |
| c1a_reuse           |     318.922 |                                             309.300 |       319.780 |             −0.27% |
| engram              |     129.540 |                                             123.080 |       128.740 |             +0.62% |
| full_wave_mix_chain |       9.065 |                                               3.640 |         8.640 |             +4.92% |
| mpmd_diamond        |       3.993 |                                               1.600 |         3.600 |            +10.91% |

格点：swa/c2a_full/c1a_reuse/engram 5/5 最优，链 10/10，菱形 5/5；c1a_reindex bounded 1/5。

对比前版基线（f377a7cd1，2026-12-07 INFO 批）：四大业务图 + engram 均在批间波动带内（−3.6～+3.1 µs），链 +12.83%→**+4.92%**、菱形 +13.51%→**+10.91%** 明显收窄。

## 4. L0/L2 计时（summary.md，均值 / P50）

| 用例                |         L0 AICore |         L0 Device |         L2 核窗口 | HSCB 证据                  |
| ------------------- | ----------------: | ----------------: | ----------------: | -------------------------- |
| swa                 | 208.773 / 208.453 | 261.209 / 260.506 | 213.112 / 212.618 | waits observed             |
| c2a_full            | 355.058 / 355.072 | 407.785 / 407.216 | 360.801 / 360.590 | waits observed             |
| c1a_reindex         | 356.305 / 356.310 | 407.869 / 407.635 | 359.952 / 359.718 | waits observed             |
| c1a_reuse           | 318.922 / 319.036 | 370.497 / 370.286 | 324.327 / 324.345 | waits observed             |
| engram              | 129.540 / 130.424 | 180.733 / 180.513 | 128.981 / 127.993 | waits observed             |
| full_wave_mix_chain |     9.065 / 8.994 |   63.237 / 63.109 |   12.658 / 12.601 | verified chain 434/434 ×10 |
| mpmd_diamond        |     3.993 / 3.974 |   52.728 / 52.094 |     4.013 / 3.834 | waits observed             |

窗口外（Device−AICore 均值）48.7–54.2 µs，与 12-07 WARNING 补采的 ~50 µs 一致（日志开销已修正口径）。Device 横向：链 63.24 仍优于 011 参考实现 78.23。

## 5. 冷 Host 排表候选（同批，与 L0 均值比）

| 用例 / 排表 key                |            零间隔胜者 | 1 µs 胜者 |           L0 差距 |
| ------------------------------ | --------------------: | --------: | ----------------: |
| swa / 0e7aed875                | 217.060（wait_aware） |   227.060 |   −3.82% / −8.05% |
| c2a_full / a72386ce4           |               389.837 |   401.837 |  −8.92% / −11.64% |
| c1a_reindex / 7283efe7         |               375.636 |   386.636 |   −5.15% / −7.84% |
| c1a_reuse / db134efa           |               325.922 |   335.711 |   −2.15% / −5.00% |
| engram / 8a47d585              |               152.392 |   156.392 | −15.00% / −17.17% |
| full_wave_mix_chain / 515e90ff |         5.435（cold） |    10.435 | +66.79% / −13.13% |
| mpmd_diamond / ee2b369a        |         4.810（cold） |     6.810 | −16.99% / −41.37% |

## 6. 六段链分解（对比前版与 011）

| 指标         | 本批 019cbf428（WARN） | 前版 f377a7cd1（WARN 补采） | 011 参考 cfcedc28f |
| ------------ | ---------------------: | --------------------------: | -----------------: |
| L2 窗口      |        12.658 / 12.601 |             12.183 / 12.014 |      9.886 / 9.900 |
| AICore L0    |          9.065 / 8.994 |               9.873 / 9.730 |              8.500 |
| Device L0    |        63.237 / 63.109 |             64.252 / 64.085 |             78.228 |
| 零间隙模型   |          3.640 / 3.600 |               3.740 / 3.700 |              3.020 |
| 段间空白合计 |      **3.548 / 3.529** |               4.046 / 4.030 |              2.521 |
| 段内错峰     |      **5.183 / 5.128** |               4.087 / 4.009 |              4.088 |
| 量化余项     |          0.287 / 0.298 |               0.310 / 0.312 |              ~0.26 |

- 逐边空白（均值/P50）：t0→t1 0.916/0.925、t1→t2 0.938/0.905、t2→t3 0.428/0.425、t3→t4 0.841/0.750、t4→t5 0.423/0.421（前版 0.951/1.034/0.465/1.148/0.448）——**五边全面收窄**，t3→t4 −0.31 µs 最大。
- 对 011 的 +2.77 µs 分解：核变重 +0.62（PTO-ISA b226bae3f 重编）+ 段间空白 **+1.03**（前版 +1.53，显著收窄）+ 段内错峰 **+1.10**（前版 ±0.00，本批恶化）+ 量化 +0.03。
- 错峰上升与"本批仅 1 种实际落核形状"相关：重基后运行时落核/排表变化把改善从段间空白转移到了段内错峰，净窗口与前版持平（12.66 vs 12.18，批间波动内）。**HSCB 交接本身（空白）已是 011 以来最好水平。**
- HSCB 验证：五个阈值 54/162/216/324/326、终点 434/434、正常返回，10/10 轮通过。

## 7. 归档

- 本地：`bluezone-1203/hscb-suite-rebase-20261208/`（a6-calendar-table.md、summary.md、summary.json、rebase-summary.md、port-fix.patch）
- 服务器：worktree `src/simpler-a6-hscb-rebase-20261208`（含未提交补丁，勿清理）；batch `build/hscb-rebase-20261208`（prepared/ + results/ 21 趟原始数据）
- 前版基线：`hscb-suite-20261207/`（f377a7cd1 批 + WARNING 补采）
本轮目标是在重基并补齐编译适配的 **`ff4f1003c`** 上交付七个固定切片的完整性能表。运行时基于官方主线 `d99a2dcfa`，PTO-ISA pin 为 `b226bae3f`。12 月 7 日的七例数据保留为前一版基线。[12 月 7 日七例验收表](comparison.md#本仓-a6-七例验收表)

| 顺序 | 执行项 | 产出 |
| ---- | ------ | ---- |
| 1 | 在 CPU 一次构建 HSCB runtime 和七例，逐个检查 prepared | 一个批次目录 |
| 2 | 六段链先验输入、HSCB 等待和退场，随后同卡完成七例的 L0、L2 和冷 PGO | 七例逐轮日志与数值校验 |
| 3 | CPU 离线复算并汇总 | `a6-calendar-table.md` 和 `summary.md` |

七例为 SWA、C2A full、C1A reindex、C1A reuse、Engram、六段 MIX 链和均衡 MPMD 菱形。采集入口先跑六段链，再跑菱形及五个业务用例。

## 1. 复用原环境并准备七例

在黄区**上一轮已经能跑的 Simpler 目录和终端**执行。沿用该终端的 CANN 9.3.0、Python/venv、CMake、Ninja 和 OR-Tools。新目录只拉 Simpler 交付提交，脚本从该 checkout 导入 Simpler 工具。已确认七例的冻结任务、设备 C++、边界输入和参考输出与旧验收版一致，备齐的文件随仓库下载。蓝区已在原有 CANN 9.3.0 和 venv 下编出运行库、native-runner 和七例。

下面的命令会优先用当前 checkout 的 PTO-ISA 本地 Git 对象。已有其他本地镜像时，可把 `A6_PTO_CACHE` 指向它。缓存内没有新 pin 时，准备入口按交付 pin 下载对应 PTO-ISA。安装环境和原批数据保留在原位置。

~~~bash
a6_old=$(git rev-parse --show-toplevel) || exit 1
a6_rev=ff4f1003c5272df0bd3f983448d5c2c2c141888a
a6_checkout="$(dirname "$a6_old")/simpler-a6-hscb-dec08-fixed"

if [ "$(git -C "$a6_old" rev-parse HEAD)" = "$a6_rev" ]; then
  a6_checkout="$a6_old"
else
  if [ ! -e "$a6_checkout" ]; then
    git init -q "$a6_checkout" || exit 1
  fi
  if [ "$(git -C "$a6_checkout" rev-parse --show-toplevel 2>/dev/null)" = "$a6_checkout" ] &&
     ! git -C "$a6_checkout" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$a6_checkout" fetch --no-tags --depth 1 \
      https://github.com/HaoZhang1024/simpler-a6.git "$a6_rev" || exit 1
    git -C "$a6_checkout" switch --detach FETCH_HEAD || exit 1
  fi
fi

cd "$a6_checkout" || exit 1
if [ "$(git rev-parse --show-toplevel 2>/dev/null)" != "$a6_checkout" ] ||
   [ "$(git rev-parse HEAD 2>/dev/null)" != "$a6_rev" ]; then
  printf 'Expected A6 checkout %s in %s\n' "$a6_rev" "$a6_checkout" >&2
  exit 1
fi

export PYTHONPATH="$PWD/python:$PWD"
export batch="$PWD/build/hscb-limits-dec08-fixed"
mkdir -p "$batch/tmp" || exit 1
export TMPDIR="$batch/tmp"
a6_pto_pin=$(cat pto_isa.pin)
a6_pto_cache="${A6_PTO_CACHE:-$a6_old/build/pto-isa}"
if [ ! -e build/pto-isa ] && git -C "$a6_pto_cache" cat-file -e "$a6_pto_pin^{commit}" 2>/dev/null; then
  a6_isa_tmp=$(mktemp -d "$TMPDIR/pto-isa.XXXXXX") || exit 1
  git init -q "$a6_isa_tmp" || exit 1
  git -C "$a6_isa_tmp" fetch --no-tags --depth 1 "$a6_pto_cache" "$a6_pto_pin" || exit 1
  git -C "$a6_isa_tmp" switch --detach FETCH_HEAD || exit 1
  mv "$a6_isa_tmp" build/pto-isa || exit 1
fi

python3 tests/support/a6_calendar/field_hscb.py prepare "$batch" --jobs 8
~~~

准备成功应打印七行 `prepared`。本轮主线改了日历布局并更新 PTO-ISA，四份运行时产物和目标 callable 由入口在现有工具链下重建。重复执行同一批次时，复用本次已准备好的包。当前交付已同步主线的 A6 设备 include 和 native-runner 平台源码位置。

## 2. 同卡完成七例

设备 0、CANN 全局日志等级 WARNING。有 `task-submit` 的机器在提交端执行，脚本按一个用例的一趟分别申请、执行和释放。现场已有独占分卡终端时，由该终端提供 `TASK_DEVICE=0`。

~~~bash
export ASCEND_GLOBAL_LOG_LEVEL=2
unset ASCEND_MODULE_LOG_LEVEL ASCEND_SLOG_PRINT_TO_STDOUT

python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0 \
  --case full_wave_mix_chain --pass l0 --pass l2
python3 tests/support/a6_calendar/field_hscb.py report-chain "$batch"

python3 tests/support/a6_calendar/field_hscb.py collect "$batch" --device 0
~~~

六段链在 L0 与 L2 各用 1 轮预热、10 轮正式。其余六例每趟预热 2 轮，L0 正式 10 轮、L2 正式 5 轮。已有正确 L0/L2 的六段链会跳过这两趟，第二条采集命令会补它的冷 PGO，再完成其他用例。遇到失败先保留该趟 `feedback.json` 和日志，可在同一批次目录继续采其余用例。

- L0 是首个业务核开始至末个业务核结束，记录正式轮均值和 P50。Device wall 另列。六段链 L2 逐轮核对 434 次成员执行、五个 HSCB 阈值 54/162/216/324/326 和终点 434/434。
- 冷 PGO 另起进程，第一轮收集排表成本，第二轮验证缓存排表。保留 `IDEAL_TRIAL` 和 `IDEAL_BEST`。零间隙与 1 µs 各自从同批 Host 候选取最小值。1 µs 回放在有前序的组满足依赖且核可用后加一次开销。候选可改变落核和顺序，分别保留胜者及排表编号。该流程和当前 A5 的 Host 候选回放口径一致。用例规模和正式轮数按 A6 固定切片批次记录。[A5 当前测量方法](https://github.com/hw-native-sys/simpler/blob/d99a2dcfa6577adbfe9892e9ede8f853373e8e24/.claude/skills/dsv41-scheduler-benchmark/SKILL.md) · [A5 #3454 实测](https://github.com/hw-native-sys/simpler/pull/3454)

## 3. 生成表格并回填

沿用黄区已安装的 OR-Tools 9.15.6755。已有采集可以反复离线复算。

~~~bash
python3 tests/support/a6_calendar/hscb_suite_report.py "$batch/results" --solver-seconds 30
cat "$batch/results/a6-calendar-table.md"
~~~

- `a6-calendar-table.md` 为七例五列正式表，沿用前一批和 A5 #3410 的固定切片口径。PGO L0 取 AICore 正式轮均值。零间隙列取 100 ns 格点下界，1 µs 列固定实测落核和核内顺序。未证明最优的轮次保留可行上界和证明轮数。[A5 固定切片模型说明](https://github.com/hw-native-sys/simpler/pull/3410)
- `summary.md` 给出 AICore、Device 的均值/P50，HSCB 覆盖和 Host 冷 PGO 候选表。对照当前 A5 时读 Host 候选表，零间隙与 1 µs 分别记录。若一个用例产生多个排表 key，按 key 回填。六段链的五处交接见同目录的独立摘要及总报告。
- 交接回填七例 `a6-calendar-table.md` 全表、`summary.md` 中的 L0/L2 及 Cold Host 区段，再注明实测提交、设备和 CANN 版本。哪一趟缺测或失败，就附该趟的状态和首条错误。

## 本轮黄区回填

- 实测提交、设备、CANN、七例构建状态
- `a6-calendar-table.md`
- `summary.md` 中的 L0/L2 计时和 Cold Host 候选表
