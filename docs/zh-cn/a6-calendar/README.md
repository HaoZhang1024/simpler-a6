# A6 日历调度交接 · 八例离线核对

**上轮 48 趟已全部通过。本轮只执行一段 Bash，读取原有结果，回填 `audit.md`。** 无需申请设备、编译、重新采集或运行求解器。

[完整实测与 A5 对照](comparison.md) · [上轮原始回执和采集命令](https://github.com/HaoZhang1024/simpler-a6/blob/9ce9e27999feabc4c982a62c9d0e2f095dc39c49/docs/zh-cn/a6-calendar/README.md) · [离线脚本](../../../tests/support/a6_calendar/mixed_audit.py)

## 本轮回填

把 `build/mixed-suite/audit.md` 全文贴在这里。脚本报错时贴第一条报错和最后 10 行。保留原始文件，黄区无需修改代码或分析。

<!-- 八例离线核对开始 -->

待回填。

<!-- 八例离线核对结束 -->

## 黄区执行

进入上轮完成八例的 `simpler-a6-mixed.*` 仓库，沿用原来的 Python 环境。保留 `efda0038e` checkout，命令只下载新脚本，原来用于生成 48 趟结果的分析代码保持不变。

~~~bash
(
  set -eo pipefail
  cd "$(git rev-parse --show-toplevel)"
  out="$PWD/build/mixed-suite"
  test -f "$out/details.json" && test -f "$out/matrix.json" || {
    echo "Open the completed eight-case checkout with build/mixed-suite"
    exit 1
  }
  git fetch --no-tags --depth=1 https://github.com/HaoZhang1024/simpler-a6.git refs/heads/calendar-cntnotify
  git show FETCH_HEAD:tests/support/a6_calendar/mixed_audit.py > "$out/mixed_audit.py"
  export PYTHONPATH="$PWD/tests/support/a6_calendar:$PWD/python:$PWD"
  python3 -B "$out/mixed_audit.py" "$out"
)
~~~

## 核对内容

| 已有结果 | 本轮从原始记录再提取 |
| --- | --- |
| Lowlat 投影交接 C 0.425、W 0.289 µs | 三轮各自均值，43 对按前驱和后继任务号对应后有多少对缩短 |
| 五个业务图的 L2 报告提示落核和等待目标有变化 | 分别统计 N/C/W 的落核种数，去掉物理核号后比较 C/W 的等待组合，再找落核、核内顺序和等待记录同时相同的轮次 |
| W 在八例的 AICore L0 均值最低 | 同批 C/W 各 10 轮的最小值、中位数、最大值和中位数之差，核对原均值 |

C 为通用 HSCB 软件确认，W 为通用 HSCB 硬件等待。缺少匹配轮次时脚本显示 `—`，按原样回填即可。蓝区已用模拟记录验证换核、阈值变化、核内顺序变化、重复投影对和部分可匹配样本的处理。
