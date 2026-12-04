# A6 日历调度 · 黄区交接

<a id="yellow-next"></a>

## 黄区本轮执行
**结果：`a6_pass`**（附一次包本身失败的记录，见文末"包错误"）

- 设备：Ascend960DT_966B7，逻辑卡 0，54 AIC + 54 AIV，CANN 9.3.0（1022）
- revision：`114bb0942ede8aa0aaac1c14697763731e5c18fc`；pto_isa `d5008d76c67d180e2a8a184001576b68d81d6c3e`
- **执行包为黄区按同源码本机重建**（原因见文末），runtime sha256 为本机（x86_64 宿主）构建：

```
a6/onboard/host_build_graph/libhost_runtime.so       f14e96d10eaa93a7d32bc091736d71f99d680c26851bfbb52667b46f51a04cb1
a6/onboard/host_build_graph/libaicpu_kernel.so       39e57c74e4591ce117ca676e9eaaf7ccb0133aa608fe84196d2c9c654e0e001a
a6/onboard/host_build_graph/aicore_kernel.o          83384278a4854446ca74674ea0d937d012d38ea2ed9d60035a2dd325ffd29f25
a6/dispatcher/libsimpler_aicpu_dispatcher.so         2e0047c5a5fc417381dfcf61dd4aa385ec207eacb0cf5be61af8865dba7f6b0d
```

## 三轮明细（replay 同进程 2 轮 + fresh 新进程 1 轮，均通过）

| 轮次           | members                       | waits（task, group, 阈值）                       | terminal                           | aicpu_observed_sink |
| -------------- | ----------------------------- | ------------------------------------------------ | ---------------------------------- | ------------------- |
| replay epoch 1 | 54 / 108 / 54 / 108 / 2 / 108 | (1,0,54) (2,0,162) (3,0,216) (4,0,324) (5,0,326) | t5 group 0 target=434 observed=434 | true                |
| replay epoch 2 | 54 / 108 / 54 / 108 / 2 / 108 | (1,0,54) (2,0,162) (3,0,216) (4,0,324) (5,0,326) | t5 group 0 target=434 observed=434 | true                |
| fresh epoch 1  | 54 / 108 / 54 / 108 / 2 / 108 | (1,0,54) (2,0,162) (3,0,216) (4,0,324) (5,0,326) | t5 group 0 target=434 observed=434 | true                |

- 六路输出及 padding 数值校验三轮全过（numerical_validation=true）
- layout hash 三轮一致：`ef183a0fb82549c333eddeb1248c902259a5f3288e9b78269aca094f9a653327`

## 五处阶段交接间隔（µs，首次实测）

| 轮次           | t0→t1 | t1→t2 | t2→t3 | t3→t4 | t4→t5 |
| -------------- | ----: | ----: | ----: | ----: | ----: |
| replay epoch 1 | 3.490 | 3.175 | 1.227 | 1.827 | 1.275 |
| replay epoch 2 | 1.299 | 2.018 | 1.448 | 1.485 | 0.696 |
| fresh epoch 1  | 4.076 | 3.074 | 1.206 | 1.960 | 0.853 |

## 包错误（需蓝区处理）

release `a6-hscb-six-stage-r1` 的 `a6-hscb-smoke.pyz` **宿主侧二进制为 AArch64**（native-runner、libhost_runtime.so），现场宿主为 x86_64。下载校验无误（sha256 `de4801968a4b9fba9b45b308cec9d11621f7a33976c8d37ba0ab0dbe128bffb4` 与 release 一致），自检第一步 `--describe-layout` 即失败：

```
Failed: [Errno 8] Exec format error: PosixPath('.../bin/native-runner')
```

错误回执（含蓝区原构建的 runtime sha256）：`/tmp/a6-hscb-smoke/hscb-4_z7f41a/feedback.json`。

**黄区处置**：worktree detach 于 `114bb0942`（`/npu/machine/z00880344/a6-swa-port/src/a6-hscb-repo`），用仓内 `make_hscb_smoke.py` 本机重建执行包（宿主侧 x86_64，设备侧同 pto-isa pin），离线自检 `offline_pass` 后上卡执行如上。barm 现场树（`7606d6b1d` + 2 个未提交修复）未动。

## 现场备注

- GitHub release 的 CDN（objects.githubusercontent.com）被现场代理拦截，经 api.github.com 资产端点下载，逐字节 sha256 校验一致
- 137 根分区已满（~100%），本次构建与结果均在 /npu 卷；pyz 原包与两份 feedback.json 已留档
用本仓 `calendar-cntnotify` 的预编译包，在一张 54 AIC + 54 AIV 的 A6 上运行六段 MIX 链。它使用 `host_build_graph` 日历的 HSCB 后端。上次本方 B 首轮在约 10.4 秒后失败，108 个 worker 收到 107 个退场确认。这次用同一条链检查等待选路、终点和跨轮复用。A0 的六路结果已通过。[上次本方回执](https://github.com/HaoZhang1024/simpler-a6/blob/b658004acd9717c55cbc045cde3f997072e9078e/docs/zh-cn/a6-calendar/README.md#最新回填区) · [本版实现和证据](comparison.md#own-hscb)

1. 从下载页取 `a6-hscb-smoke.pyz`，放在黄区可写的工作目录。包内已有 Host、AICPU、AICore、dispatcher、native-runner、六段链 callable、输入和六份参考输出。[下载本轮执行包](https://github.com/HaoZhang1024/simpler-a6/releases/tag/a6-hscb-six-stage-r1)
2. 在已分配 Ascend960 的终端，沿用现场 CANN 9.3.0 和系统 Python 3.11。分卡入口提供 `TASK_DEVICE`。执行包会申请或复用 `/tmp/a6-device.lock`，识别实卡型号，在当前目录新建结果目录。

   ```bash
   python3 ./a6-hscb-smoke.pyz
   ```

3. 包在一个进程里连续跑两轮 L2，再开一个进程跑一轮 L2。每轮逐字节核对六路输出及 padding，查 434 个 kernel、五次阶段交接的实际组号和累计阈值，并读回终点 GM 水位。首个失败会结束这批测试，输出保留在现场。程序最后打印 `feedback.json` 的路径。

## 最新回填区

| 回填项 | 本轮结果 |
| --- | --- |
| 本方 B，A6 实卡 | 待执行。粘贴程序打印的 `a6_pass` 或 `failed`、设备型号及包的 `revision` |
| 通过时 | 粘贴三轮的 `members`、`waits`、`terminal`、`aicpu_observed_sink`。每轮应为 54 / 108 / 54 / 108 / 2 / 108，group 0 的五个阈值为 54 / 162 / 216 / 324 / 326，最后 `target=observed=434` |
| 失败时 | 粘贴 `error`、`runs` 中最后一轮的状态及 `log_lines`。若已有一轮 L2 通过，保留该轮结果。原始日志和泳道继续留在黄区 |

这批确认我们自己的日历能否在 A6 完成并正常退出。拿到三轮实卡回填后，再在同卡、同排表下比较调度间隔及 L0。

蓝区用固定版本 Simpler 和 `build/pto-isa`、AArch64 Linux 与 CANN 9.3.0 生成执行包。以下命令在仓库根目录的项目 Python 环境执行；生成过程会重新装配 callable，并用 native-runner 读取打包后的两个 kernel 核对指令与声明。

```bash
PYTHONPATH="$PWD/python:$PWD" python3 tests/support/a6_calendar/make_hscb_smoke.py build/a6-hscb-smoke.pyz
```

## 已验证的现场版本

| 项目 | 结果与用途 |
| --- | --- |
| 1C1V 排表 | 蓝区 `56c594e3b` 在现场对应 `227d1c501`。满波 MIX 掩码 3、Vector 掩码 2；带提醒的 SPMD 边数 4 → 3，等待行数 163 → 109。CntNotify 绑定 2 槽，六段链累计 target 为 54、162、216、324、326、434 |
| A0 · 读开写关 | `diag5` 关闭读、写，`diag6` 打开核侧 IPC0 读、保持对端写关闭。两组 L0 都是 1 次预热、1 次正式，六路输出及 padding 均通过。保留 `diag6` 为现场功能基线 |
| A · SRAM DONE + 对端寄存器提醒 | `diag1`、`diag7` 启用 AIV 向对端窗口的标量写时均出现 `EZ9999`，随后看门狗超时并需要复位。本轮结束这条写法的验证，A 组性能栏留空。核侧 IPC0 读、AICPU 绑定和 Host 规划沿用现场已验版本 |
| B · HSCB | 010 的 `host_build_graph_hscb` 已实卡通过，AICore L0 均值 12.875 µs；009 的 `percounter_hscb` 为 14.375 µs。barm 晚间镜像本轮未通过，时延留空 |

AICPU 能读目标窗口和 AIC 能读自己的 IPC0，分别覆盖两个读端。HAL 给出的是指定目标进程的虚拟地址，本仓对寄存器窗指定 CP1。现有资料与实测支持“该 AIV 标量写路径在此环境不可用”；其他物理接口的能力仍需平台依据。HSCB 的核间通知已有实测。后续发送接口的确认与改动归蓝区。[HAL 地址约定](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h) · [数据与对照范围](comparison.md#field-barm)

## 历史批次的构建与环境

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
