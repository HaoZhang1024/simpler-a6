# A6 日历调度交接 · 复核 WaitSpr 的 Device 时间

**本轮只读已有记录，执行一段 Bash，回填一份 `audit.md`。** 沿用上次运行的服务器和 Python 环境，无需申请设备、编译或重跑用例。

## 本轮回填
## 1. 任务与执行

- **任务**：蓝区 `e68af8df5`（waitspr_audit.py），离线复核上轮 N/C/W 的 Device 时间异常（同 C 组包：EXIT 批 39.473 µs vs WaitSpr 批 540.216 µs，核内仅差 0.085 µs）。
- **执行**：在 `simpler-a6-waitspr.aAg6HRQk` 仓库根按 README 执行一段 Bash，一次通过（AUDIT_RC=0）。上轮 EXIT 记录经相邻目录 glob 自动唯一定位（`simpler-a6-suite.HJj28fFz/build/calendar-mix-check/exit-poll`），两批主机、设备、runner 和运行库记录**匹配**。
- **环境**：无设备、无编译；原 venv Python；脚本取自 FETCH_HEAD @e68af8df5。

## 2. audit.md 全文（回填正文）

# A6 WaitSpr 离线复核 · 设备 0

日志变量依次为全局等级 / 模块配置 / 标准输出。

- 本批 未设 / 未设 / 未设
- 上轮 C 2 / 未设 / 未设，主机、设备、runner 和运行库记录匹配

| 用例                | 组     | AICore L0 | 零间隙下界 | 1 µs 模型 | L0 相对模型 |
| ------------------- | ------ | --------: | ---------: | --------: | ----------: |
| mpmd_diamond        | N      |     5.164 |      1.920 |     3.920 |     +31.74% |
| mpmd_diamond        | C      |     4.546 |      1.840 |     3.840 |     +18.39% |
| mpmd_diamond        | W      |     3.875 |      1.720 |     3.720 |      +4.17% |
| full_wave_mix_chain | N      |    14.958 |      3.080 |     8.080 |     +85.13% |
| full_wave_mix_chain | C      |    10.717 |      3.120 |     8.120 |     +31.98% |
| full_wave_mix_chain | W      |     9.117 |      3.280 |     8.280 |     +10.11% |
| mpmd_diamond        | 上轮 C |     4.564 |      1.740 |     3.740 |     +22.02% |
| full_wave_mix_chain | 上轮 C |    10.802 |      3.180 |     8.180 |     +32.06% |

| 用例                | 组     | Device L0 | 窗口外正序 / 逆序 | 端点误差 ns | 入口日志行 | L2 启动前 / 执行至终点 / 终点后 |
| ------------------- | ------ | --------: | ----------------: | ----------: | ---------: | ------------------------------: |
| mpmd_diamond        | N      |   537.145 | 539.546 / 524.415 |           1 |        130 |      327.629 / 10.816 / 385.827 |
| mpmd_diamond        | C      |   499.979 | 481.428 / 509.438 |           1 |        130 |      347.443 / 10.866 / 374.040 |
| mpmd_diamond        | W      |   533.433 | 547.205 / 511.911 |           1 |        130 |      332.231 / 10.449 / 377.126 |
| full_wave_mix_chain | N      |   547.406 | 527.151 / 537.744 |           1 |        130 |      355.506 / 20.416 / 372.559 |
| full_wave_mix_chain | C      |   540.216 | 522.722 / 536.276 |           1 |        130 |      309.605 / 19.855 / 333.492 |
| full_wave_mix_chain | W      |   542.513 | 517.341 / 549.449 |           1 |        130 |      333.811 / 18.032 / 368.043 |
| mpmd_diamond        | 上轮 C |    31.986 |   28.113 / 26.732 |           1 |          0 |        64.028 / 10.376 / 20.265 |
| full_wave_mix_chain | 上轮 C |    39.473 |   28.578 / 28.764 |           1 |          0 |        63.064 / 18.897 / 18.015 |

时间单位 µs，端点误差取两段 L0 的最大绝对误差（含预热）。入口日志行含预热。缺项用 — 表示，未找到日志时无法判定实际等级。

## 3. 黄区读数

1. **Device 差异全额落在 runner 固定开销，核内时间两批一致**：L2「执行至终点」两批完全同量级（10.4–20.4 vs 10.4–18.9 µs）；差异在「启动前」309.6–355.5 vs 63.0–64.0（**+250~290 µs**）与「终点后」333.5–385.8 vs 18.0–20.3（**+315~365 µs**）。即 WaitSpr runner 每趟比 EXIT runner 多 ~570–650 µs 的进程外开销，与等待方式（N/C/W）无关——三组 Device 同量级。端点换算误差两批均 1 ns。
2. **C 组跨批复现性极好**：同镜像 a69a55da9b，链 10.717 vs 上轮 10.802（Δ0.085）、菱形 4.546 vs 4.564（Δ0.018）——核心数据不受 runner 开销影响。
3. **日志环境勘误（黄区认领）**：本批三段日志变量**未设**（README 第 2 步未含 `ASCEND_GLOBAL_LOG_LEVEL=2`，黄区照抄执行未补），130 条 AICPU 入口 INFO 行为证；上轮 C 为 2（WARNING）。上批回执环境行写 WARNING 不准确，特此更正。依据 12-07 批 INFO/WARNING 对照（窗口差 ≤1.4%），本批 AICore/核窗口数据有效性不受影响，供蓝区裁量。
4. **W 对 1 µs 模型差距历史最小**：菱形 W +4.17%（C +18.39%、N +31.74%）、链 W +10.11%（C +31.98%、N +85.13%）。零间隙下界三组接近（1.72–1.92 / 3.08–3.28），差距主体在交接。

## 4. 工件

- 本地：`hscb-waitspr-20261216/audit.md`（其余本批工件已在同目录）
- 服务器（保留）：`simpler-a6-waitspr.aAg6HRQk/build/waitspr-run/`（audit.json、原始日志与泳道）
把 `build/waitspr-run/audit.md` 全文贴在这里。脚本报错时贴第一条报错和最后 10 行。原始日志、泳道和 `audit.json` 留在黄区。

<!-- WaitSpr audit 回填开始 -->

待回填。

<!-- WaitSpr audit 回填结束 -->

## 黄区执行

在上次运行 N/C/W 的 `simpler-a6-waitspr.*` 仓库根目录打开 Bash。这里应是 `83edbc957`，保留了 `build/waitspr-run/`。下面的命令只取新脚本，沿用当时的分析代码和产物。若当前终端还保留 `ws_batch`，会从中读取上轮 EXIT 结果，否则会在相邻目录查找唯一一份上轮记录。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  root="$PWD/build/waitspr-run"
  test -f "$root/details.json" && test -f "$root/matrix.json" || {
    echo "Run from the completed N/C/W checkout with build/waitspr-run"
    exit 1
  }
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git refs/heads/calendar-cntnotify
  git show FETCH_HEAD:tests/support/a6_calendar/waitspr_audit.py > "$root/waitspr_audit.py"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  opts=()
  if [ -n "${ws_batch:-}" ] && [ -f "$ws_batch/exit-poll/details.json" ]; then
    opts=(--previous "$ws_batch/exit-poll")
  else
    shopt -s nullglob
    prior=(../simpler-a6-suite.*/build/calendar-mix-check/exit-poll/details.json)
    if [ "${#prior[@]}" -eq 1 ]; then opts=(--previous "$(dirname "${prior[0]}")"); fi
  fi
  python3 -B "$root/waitspr_audit.py" "$root" "${opts[@]}"
)
~~~

## 本次要核对什么

| 项目 | 蓝区已核对 | 脚本从原记录提取 |
| --- | --- | --- |
| 等待方式 | 18 趟通过，菱形和六段链的 W 组 AICore L0 比 C 组约短 15% | N、C、W 各自的 AICore L0、零间隙下界、固定落核 1 µs 模型和相对差值 |
| Device | 同一份 C 组用例包，六段链从 39.473 变成 540.216 µs，核内只变了 0.085 µs | L0 正逆序窗口外时间、端点换算误差、L2 启动前和终点后的时间 |
| 日志环境 | 本批回执写了 WARNING，实际日志输出待核对 | 两批记录的日志变量、AICPU 入口 INFO 行数，含压缩日志 |

脚本会比对两批的主机、设备、runner 和 C 组构建记录。若上轮目录缺失或信息不匹配，回填本批即可。表里 `—` 表示缺少对应证据。入口日志计数为 0 仅表示导出的文件中未找到这条记录。黄区按原样回填，由蓝区分析。

[性能对比和逐段数据](comparison.md) · [本次离线脚本](../../../tests/support/a6_calendar/waitspr_audit.py) · [N/C/W 原始回执和执行命令](https://github.com/HaoZhang1024/simpler-a6/blob/364df18fc5c9cb4e1105164c072075742171f4d3/docs/zh-cn/a6-calendar/README.md)
