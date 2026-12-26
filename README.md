# Virtuoso Layout Skill · 从原理图到可编辑版图

面向已经能在 Cadence Virtuoso 中打开原理图、拥有工艺设计套件（PDK），但第一次做模拟 IC 版图的人。目标是让你选中原理图，用一句话生成能在 Virtuoso 中继续编辑的版图，再逐项检查它离流片还差什么。

**当前进度**　仓库包含 Agent 操作指南、检查模板、三个离线工具和四类电路的五份开源 GDS。原生读写依赖你已配置的 Virtuoso 接口。自动识别工艺、从原理图生成完整候选版图及自动修复仍在规划中。首个计划支持的电路是两管电流镜。

**[从第一张版图到流片的路线图](ROADMAP.md)** · [技能入口](skills/virtuoso-layout/SKILL.md) · [离线示例](skills/virtuoso-layout/references/offline.md) · [交付模板](skills/virtuoso-layout/assets/review.md)

## 先看一张真实版图

下载解压后，用浏览器打开 [examples/index.html](examples/index.html)，可离线切换全图、器件层、互连层和局部。在线阅读请从[案例目录](examples/README.md)进入。每例都附原始 GDS、原理图或网表、图层数据、上游固定版本和检查范围。

| [反相器](examples/cases/INV-001_sky130_fd_sc_hd__inv_1/v001/README.md) | [电流镜](examples/cases/CM-001_NMIRROR3/v001/README.md) | [五管 OTA](examples/cases/OTA-001_sky130_leo_ip__ota5t/v001/README.md) | [StrongARM 核心](examples/cases/SA-001_strongarm/v001/README.md) | [含输出保持级](examples/cases/SA-002_comparator/v001/README.md) |
|---|---|---|---|---|
| 共栅与引脚 | 分指与中心 | 输入匹配 | 仅查拓扑与相位 | 时钟耦合 |

只安装技能目录时，可把仓库中的 `examples` 一并保留在项目根目录，供 Agent 查阅。用户指定了本地模板时，先按适用范围参考。SA-001 仅用于理解电路连接和相位。生成目标版图仍需按当前 PDK 创建原生器件并重新验证。

## 没有模板，怎样安排版图

只复制 `skills/virtuoso-layout` 也能使用[分区、阵列和汇流方法](skills/virtuoso-layout/references/floorplan.md)。以 LDO 为例，先追负载电流、采样反馈、栅驱动和返回四条路径，再根据实际端口安排器件组。试接一个内部单元和最难接的边角，核实过孔处的通道宽度，再展开阵列。父层汇流与单元内接入分开检查。

> 请用 $virtuoso-layout 从我的 LDO 原理图推导布局。先给出功能分区、每组朝哪边引出、最窄处能否容纳过孔，以及哪些网络需要专用汇流区。标明缺少的原始数据。先做只读规划。

## 第一次使用

1. 在 Virtuoso 的 Library Manager 里找到需要做版图的电路，记下库名（Library）、单元名（Cell）和原理图视图名（View）。先选不含测试电源和激励的电路本体。已有未保存修改时告诉 Agent。
2. 下载并解压仓库。让能读取本地文件的 Agent 打开 [SKILL.md](skills/virtuoso-layout/SKILL.md)。使用 Codex 时，也可以将整个 [`skills/virtuoso-layout`](skills/virtuoso-layout/) 目录放到 `$CODEX_HOME/skills/`，默认目录为 `~/.codex/skills/`。已有同名版本时先备份，安装后打开新会话。
3. 将下方示例中的 `myLib / myMirror / schematic` 换成自己的三个名称。第一次先做只读检查。

> 请用 $virtuoso-layout 检查 myLib / myMirror / schematic。我第一次画版图。先告诉我能否读取当前原理图和工艺库，识别出哪些器件、引脚和需要配对的连接，再给出摆放建议。请解释缺少的条件、影响和下一步。不要改图或启动仿真。

**如何判断第一步成功？** 如果 Agent 能列出真实器件、参数、逐端连接和数据来源，就可以核对它理解的电路。若只看到了截图，先核对推断，再补充原生访问或从原理图导出的网表。只有截图时无法确认隐藏体端、完整参数或物理连通。

如果 Agent 无法连接 Virtuoso，请先检查是否已有获授权的桥接或批处理环境。安装本技能不会自动安装或连接 Cadence。环境维护者可查看[接入与会话说明](skills/virtuoso-layout/references/native.md)。

## 现在可以做什么

| 你手上有什么 | 可以做什么 | 需要的环境 |
|---|---|---|
| 原理图、接口或版图截图 | 列出配对端点、噪声分区、供电回流、布局候选与待查项 | 可读取材料的 Agent |
| 两版聚合电容 CSV | 对比单端变化、差分邻网、直耦、交叉耦合和缺项 | Python 3.10+ 标准库 |
| 一份层级 GDS 与预定阵列参数 | [核对规则阵列](skills/virtuoso-layout/references/offline.md)的偏位、漏位、重位、方向和指定父层汇流窗口 | Python 3.10+ 与 `klayout.db` |
| 两版 GDS | 核对逐层增删面积、冻结层、离格顶点和允许变更的金属层与区域 | Python 3.10+ 与 `klayout.db` |
| 可访问的 Virtuoso 工程 | 由 Agent 按指南调用现有接口，分步摆放原生器件、布线、检查引脚和导出 | 已授权的 Cadence、PDK、工程和适用的桥接或 SKILL 接口。签核另需验证工具与规则 |

新绘、重绘和重新布局布线会触发[参考检索](skills/virtuoso-layout/references/sources.md)。只用公开通用词查询，保留实际文件、版本、许可和验证范围。可明确要求离线或限定来源。项目特有预算、精度算子与连接配置由使用者在项目内提供。

## 怎么避免随意绕线和滥用高层金属

每根线在动手前都要能说清从哪里到哪里、经过哪些层、在哪里换层、电流怎么返回。普通小单元优先在 M1/M2 解决。通道堵了先调整器件位置与引出方向。高层端口、供电和电容极板等专用连接只在有依据的网络和区域使用。

交付时检查全图是否整齐、局部是否干净，再逐层追踪信号和回流。对照实际寄生，避免两边看起来一样却接到了不同的电气环境。[布线约束](skills/virtuoso-layout/references/routing.md)规定如何取舍。[GDS 比较工具](skills/virtuoso-layout/references/offline.md)可限定改动层和坐标窗口。它能拦截越界的多边形变化，仍需逐网核对连接与性能。

## 可选练习 · 用一分钟比较两版电容

从仓库根目录运行。以下输入为合成数据，无需 Virtuoso、PDK 或网络。输出目录必须尚不存在。

```sh
python skills/virtuoso-layout/scripts/coupling.py --old skills/virtuoso-layout/assets/examples/base.csv --new skills/virtuoso-layout/assets/examples/trial.csv --pair IP IN --pair OP ON --out run/caps
```

在 `run/caps` 中核对三个结果。

| 文件 | 预期结果 |
|---|---|
| `neighbors.csv` | IP/IN 对 CLK 的有符号差从 +0.02 变为 −0.04 fF，增量为 −0.06 fF |
| `between_pairs.csv` | 直耦差的增量为 +0.07 fF。交叉项缺一条边，`dd_if_listed` 留空 |
| `screen.json` | `incomplete_between_pairs` 为 1。两版都未列出的边无法从稀疏表中恢复 |

重新运行时选择新目录。示例只验证数据处理。真实验收需检查提取设置、覆盖、工艺预算与独立证据。更多输入格式、GDS 命令和退出码见[离线手册](skills/virtuoso-layout/references/offline.md)。

## 实际版图交付

先看三件事。规则有没有违反（DRC）？版图提取的电路和原理图是否一致（LVS）？把真实布线的电阻和电容提取出来（PEX）后，电路还符合指标吗？

按[摆放和布线](skills/virtuoso-layout/references/drawing.md)、[电路专项](skills/virtuoso-layout/references/circuits.md)和[层级排查](skills/virtuoso-layout/references/integration.md)选取检查项。在一份记录中按[验收流程](skills/virtuoso-layout/references/verification.md)分列物理检查、全量电容比较和电路性能。单个模块通过 DRC/LVS 后仍需检查后仿、整片集成和目标工艺的流片要求。缺必要证据时标为**未验收**。

## 维护与测试

以下命令从仓库根目录执行。使用独立 Python 环境。第一行仅在需要 GDS 测试时安装依赖，缺少该模块时相关测试会标为跳过。

```sh
python -m pip install -r requirements-gds.txt
python -m unittest discover -s tests -v
```

测试使用合成数据、临时 GDS 和收录的开源快照，不连接 EDA。提交前检查暂存文件。除清单明确列出的开源案例外，保持连接配置、PDK、项目设计、截图和运行记录在仓库外。各案例附上游许可证和归属信息。本仓库其余原创内容尚未指定发布许可证。
