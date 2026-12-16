# A6 日历调度交接 · 复核 WaitSpr 的 Device 时间

**本轮只读已有记录，执行一段 Bash，回填一份 `audit.md`。** 沿用上次运行的服务器和 Python 环境，无需申请设备、编译或重跑用例。

## 本轮回填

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
