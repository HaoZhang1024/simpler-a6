# A6 日历调度 · 黄区交接

## 最新回填区

**本任务以我们自己的 barm `host_build_graph_hscb` 跑通为验收。** 当前 B 臂首轮没有完成；A0 读开写关已经通过六路输出和 padding。黄区本轮待执行项为 0，保留 `7606d6b1d`、两处现场改动和原环境。蓝区已准备仅改 Host 等待选路的候选，在 CPU 上核对了 434 行。barm 的 A6 放行、终点与退出仍待证实。[本方 run2 原始回执](https://github.com/HaoZhang1024/simpler-a6/blob/b658004acd9717c55cbc045cde3f997072e9078e/docs/zh-cn/a6-calendar/README.md#最新回填区) · [自己的排表实验](comparison.md#own-wait-route)

| 项目 | 本次状态 | 若现有材料中已记录，可补入此处 |
| --- | --- | --- |
| A · SRAM DONE 加对端提醒 | A0 读开写关已通过。正式 A 的 AIV 写端点仍待蓝区确认 | 平台支持的发送接口及访问方向 |
| B · barm HBG-HSCB | 进程首轮、peer 行为零、wait 描述符的六个阈值正确。10.4 s 后同步失败，107/108 个 worker 有退场确认 | 同一次运行实际的队列身份、add 命令对应的槽，以及末端 434 的发布和 supervisor 首个执行结果。优先复用旧资料或源码片段 |

<a id="yellow-next"></a>

## 本轮处置

- 现场的两处改动保留在原树。旧版 runner 配套的六段链清单使用其原生数字格式；010 的 runner 会把 `on_return` 写进 callable 的同步返回声明，010 须配套该版本生成的包。HSCB 构建单独关闭 peer hints，SRAM 读开写关仍沿用原配置。
- 六段链 bundle、runner、两臂库和设备识别程序都已准备好。SRAM 的六路正确性来自 `run_full_wave`；本次 native-runner 冒烟因前一作业失败尚未执行。现场可直接保留两个结果各自的状态。
- 蓝区先处理已在本仓生成表中定位的等待选路问题，再核对 barm 观察终点水位与发 EXIT 的顺序。候选只针对 barm 定义了 `PLATFORM_CALENDAR_HSCB_COUNTERS` 的 Host 构建，尚未在黄区实际构建树或 A6 上验证。本轮没有上卡或下载任务。[Host 候选](../../../tests/support/a6_calendar/barm-hscb-wait-list.patch)

## 已验证的现场版本

| 项目 | 结果与用途 |
| --- | --- |
| 1C1V 排表 | 蓝区 `56c594e3b` 在现场对应 `227d1c501`。满波 MIX 掩码 3、Vector 掩码 2；带提醒的 SPMD 边数 4 → 3，等待行数 163 → 109。CntNotify 绑定 2 槽，六段链累计 target 为 54、162、216、324、326、434 |
| A0 · 读开写关 | `diag5` 关闭读、写，`diag6` 打开核侧 IPC0 读、保持对端写关闭。两组 L0 都是 1 次预热、1 次正式，六路输出及 padding 均通过。保留 `diag6` 为现场功能基线 |
| A · SRAM DONE + 对端寄存器提醒 | `diag1`、`diag7` 启用 AIV 向对端窗口的标量写时均出现 `EZ9999`，随后看门狗超时并需要复位。本轮结束这条写法的验证，A 组性能栏留空。核侧 IPC0 读、AICPU 绑定和 Host 规划沿用现场已验版本 |
| B · HSCB | 010 的 `host_build_graph_hscb` 已实卡通过，AICore L0 均值 12.875 µs；009 的 `percounter_hscb` 为 14.375 µs。barm 晚间镜像本轮未通过，时延留空 |

AICPU 能读目标窗口和 AIC 能读自己的 IPC0，分别覆盖两个读端。HAL 给出的是指定目标进程的虚拟地址，本仓对寄存器窗指定 CP1。现有资料与实测支持“该 AIV 标量写路径在此环境不可用”；其他物理接口的能力仍需平台依据。HSCB 的核间通知已有实测。后续发送接口的确认与改动归蓝区。[HAL 地址约定](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h) · [数据与对照范围](comparison.md#field-barm)

## 复用环境与补丁

- **现场工作目录。** 继续使用 barm 现有 checkout、CANN 9.3.0（1022）和已激活的 Simpler Python 3.11 环境。Python 包和本地 `_task_interface` 从 barm 取，解释器可以沿用已验证的 venv。现场已用 `build/pybind` 构建绑定。
- **已有产物。** 现场 CntNotify 在 `build/lib/a6/onboard/host_build_graph`，barm 的 `--calendar-hscb` 产物目录名是 `host_build_graph-hscb`。工具可以直接接收包含三个 runtime 文件的目录；沿用原 runner 接受的 runtime 名，在本次输出目录临时对应到原库，原库继续留在现场构建位置。
- **环境修复。** 更新交接记录时，绑定按参与编译的源码检查；六段链按原清单中的后端、runtime 源码、PTO pin 和四个库文件校验，保留原构建提交。后续确有库代码变动时，普通 A6 CntNotify 构建成功会写清单。运行时只读清单。蓝区使用已有 Python 3.11 绑定做过改前、改后对照，原绑定、四个库和原清单均逐文件核验一致。
- **交付。** 环境工具补丁文件为 `a6-env-reuse-3fd0f98d5.patch`，对应蓝区 `3fd0f98d5`。已对上次交付基线 `56c594e3b` 试应用并逐文件核对；`7606d6b1d` 是黄区本地提交。补丁可留到下次需要更新工具时再用。后续上卡沿用现场持有 `/tmp/a6-device.lock` 的入口。[工具补丁](https://github.com/HaoZhang1024/simpler-a6/commit/3fd0f98d5ba8fa82665623666c76cd018d1907d3.patch)

### 复用已有记录

原始六段链 L2 可在已有的工具目录用系统 Python 离线读，输出写到新目录；这一动作只在需要核对某一轮时使用。

```bash
python3 tests/support/a6_calendar/hscb_pair.py inspect "$CHAIN_L2_JSON" --output "$OUT"
```

源日志保存在黄区。barm 本批的 `diag1/5/6/7`、绑定明细、库与构建来源见[原始回填](https://github.com/HaoZhang1024/simpler-a6/blob/5323c6281ba0d99bb405bfc20fcfade4769e7018/docs/zh-cn/a6-calendar/README.md#最新回填区)。009 的十轮、五处间隔和统计口径见[已测结果](comparison.md#field-009)。

## 12 月 2 日 · 54 组布局修复已通过实卡验证

| 项目 | 黄区结果 |
| --- | --- |
| 环境 | Ascend960DT_966B7，逻辑卡 0，54 AIC + 54 AIV，CANN 9.3.0（1022），PTO-ISA `d5008d76` |
| 版本与批次 | 首轮 `52dad1f2a`，`build/yellow-20261201/`。补跑用 `26cd74733`，`build/yellow-layout54/`。结果同步到分支的提交为 `c46a4feea`。本批没有测后来加入的本仓 GM 对照 |
| GM 与单核 INC | 从原批次接续 GM 实测、设备识别和 INC 记录。INC 映射读回长度为 4 字节，核向 `SET + 0x20` 写 1，两次启动均读回 `[0,1,2]` |
| 六段 MIX 链 | `chain-dfj4hsys` 为 `ok`。L0 10 轮共 60 份输出校验，L2 1 轮共 6 份，均含 padding。t0–t5 分别执行 54、108、54、108、2、108 个成员，合计 434；绑定槽数为 2 |
| 冻结 SWA | `swa-vwmgsf6k` 为 `ok`。L0、L2 每轮均通过 25 份参考输出，L2 记录 645 次成员执行，绑定槽数为 5。冻结数据来源版本 `2f3053ca0` |
| 首轮错误 | 旧版六段链两次、SWA 一次均在 Host 的 `plan_layout` 返回 `-1000`：把 A6 的 54 个 cluster 与 A5 的 36 组上限比较。补跑将容量改为平台定义后，两项业务均已执行并正常退出 |

本批 L0 预热 2 轮、正式 10 轮，L2 另行预热 2 轮、正式 1 轮。分支里收到的是黄区的文字汇总，逐轮 L0、L2 原始记录与 `feedback.json` 存在黄区批次目录。[当批原文](https://github.com/HaoZhang1024/simpler-a6/blob/c46a4feeabc64288e7d6478084927b893ba9d4e3/docs/zh-cn/a6-calendar/README.md#批次与环境) · [时延和交接分解](comparison.md)

### HSCB 回传进度

黄区在 12 月 2 日转交了现场未提交的 `a6-hscb.md`（623 行）的实测摘要。此前登记的现场报告、GroupSync 参考头及两个 SDK 头文件用于核对接口和映射；这次补充的是按新版 GroupSync 邮箱协议编写的指令级探针结果。原始日志和探针源码留在黄区，Git 中可复查的是这份摘要。[本次回填原文](https://github.com/HaoZhang1024/simpler-a6/blob/8f20d26289d0298999ab4ac6513b7ee93a5de375/docs/zh-cn/a6-calendar/README.md#L7-L21)

| 探针场景 | 黄区已观察到 |
| --- | --- |
| 核间收发与到齐 | C→C、V→V、C→V、V→C 四方向 1→1 均通过；54C、54V 各自的组屏障，以及 54C+54V 同组、阈值 108 的屏障均通过 |
| 前驱先完成、后继晚到 | 同 launch 先发 54 次 `Record` 再用 `Wait(clearFlag=0)` 通过。先报到再 `WaitClr(clearFlag=1)` 出现 507046 超时；先登记 `WaitClr` 再上报通过 |
| 复用与版本 | group 0 的 `WaitClr` 在同 launch 两轮、同 stream 两次 launch 通过，每轮清本核回执。009 每轮启动时清组，随后使用普通 Wait。现场 CANN 9.3.0 缺少新版公共 `GroupSync<scb_id>` 封装，探针复刻了参考实现 |

本仓默认日历使用 CntNotify。009 的六段链和跨轮探针结果已归入[性能对比](comparison.md#field-009)。
