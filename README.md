# Virtuoso Layout Skill · 从原理图到可编辑版图

面向已经能在 Cadence Virtuoso 中打开原理图、拥有工艺设计套件（PDK），但第一次做模拟 IC 版图的人。目标是让你选中原理图，用一句话生成能在 Virtuoso 中继续编辑的版图，再逐项检查它离流片还差什么。

**当前可运行的例子**　两只同型号、等尺寸、单指单倍的四端 NMOS 组成 1∶1 电流镜。已在一套 180 nm 工程中实测从已有原理图生成原生可编辑版图、导出 GDS、DRC、LVS、xRC 和 Spectre 前后仿。完整规则仍有芯片边界及密度结果，未签核。其他电路保留设计指南与离线工具。

**2026.12.29.6 更新**　[共享源漏连接生成器](skills/virtuoso-layout/references/sd-priority.md)在输出 SKILL 前分别试排单列、双列接触与单孔、双孔引出。它会检查各接缝的载流、压降、失配和寄生预算，并在回读时核对选中的孔位。缺少额定值时默认停止选型。显式启用的几何试验保留 `UNKNOWN` 和 `HOLD`。

### 先试一次快速回归

没有 Virtuoso 也可以从仓库根目录运行 44 个合成用例，检查[源漏共享与连接优先级](skills/virtuoso-layout/references/sd-priority.md)、[混合高度试排](skills/virtuoso-layout/references/packing.md)、基础器件走线、五管 OTA 规划和抽象 LDO 接口。使用 Python 3.10+，建议在独立虚拟环境运行。

```sh
python -m pip install -r requirements-gds.txt
python skills/virtuoso-layout/scripts/quick_regression.py --out run/quick01
```

打开 `run/quick01/results.json` 和 5 张 SVG。PASS 表示行为符合预期，包括成功拦截跨管、越层和规划漏项。重复执行请换新输出目录，或省略 `--out`。这些测试不需要访问私有设计。[通道压缩与平行、横跨判定](skills/virtuoso-layout/references/distances.md) · [查看测试范围和实画方法](skills/virtuoso-layout/references/regression.md) · [五管 OTA 示例网表](skills/virtuoso-layout/assets/examples/ota5.cdl.example) · [完整计划](skills/virtuoso-layout/assets/examples/ota5.json.example)

### 用测量窗口生成原生候选文本

[原生候选离线演练](skills/virtuoso-layout/references/native-ir.md)用合成 footprint 走通五管 OTA 与匹配两管电流镜的规划、布线、SKILL 编译和模拟 OA 核对。支持逐层线宽、正交短连、镜像、体端隔离、孔阵列和环路电阻预估。

五管 OTA 已通过独立站点适配器完成原生 PCell 实画、保存后回读、DRC、LVS 和 PEX。回读匹配，LVS 通过，金属密度仍有违规，载流与性能未验收。实测中减少通孔缩短了走线，也增大了部分串阻和输入电容差。仓库提供通用接口和[可执行的合成选型用例](tests/test_sd_generate.py)。在自己的工艺上实画 OTA 需另行接入 PCell 测量数据和站点构造器。

### 从独立网表离线试排五管 OTA

安装上面的依赖后，可在仓库根目录执行以下两条命令。更换输入时按[说明](skills/virtuoso-layout/references/layout-flow.md)指定实际模型极性和网名。不使用示例预算评价真实芯片。

~~~sh
python skills/virtuoso-layout/scripts/layout_flow.py build --cdl skills/virtuoso-layout/assets/examples/ota5.cdl.example --top OTA5 --rc skills/virtuoso-layout/assets/examples/early-rc.json.example --run run/ota01
python skills/virtuoso-layout/scripts/layout_flow.py review --cdl skills/virtuoso-layout/assets/examples/ota5.cdl.example --top OTA5 --rc skills/virtuoso-layout/assets/examples/early-rc.json.example --run run/ota01
~~~

查看 run/ota01/summary.json 和各候选目录内的 preview.svg、estimate.json、changes.json 与 synthetic.gds。重新运行 build 请换新目录。合成导体可以回读检查，器件用占位框表示。当前原生可编辑入口仍限于下方的电流镜。

### 让 Agent 画第一张版图

安装下方技能并让工程维护者完成一次[站点配置与自检](skills/virtuoso-layout/references/mirror.md)。在 Virtuoso 保存原理图，用实际工艺与单元名替换下面的示例。

> 请用 $virtuoso-layout 把 myLib / myMirror / schematic 画成一份可编辑版图，使用 myTech 工艺，不覆盖原图，完成后告诉我在哪打开。

若 Agent 能核实当前窗口，也可以直接说“帮我用 myTech 工艺画这个原理图的版图”。只有库名或窗口不确定时才补充对象信息。尚无原理图可以说“在独立库演示两管电流镜，跑到 LVS”。脚本不会安装 Cadence 或下载商用工艺包。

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

每根线在动手前都要能说清从哪里到哪里、经过哪些层、在哪里换层、电流怎么返回。普通小单元优先在 M1/M2 解决。任何层都不能借道跨越无关器件。通道堵了先调整器件位置与引出方向。高层端口、供电和电容极板等专用连接只在有依据的网络和区域使用。

交付时检查全图是否整齐、局部是否干净，再逐层追踪信号和回流。对照实际寄生，避免两边看起来一样却接到了不同的电气环境。[布线约束](skills/virtuoso-layout/references/routing.md)规定如何取舍。[GDS 比较工具](skills/virtuoso-layout/references/offline.md)可限定改动层和坐标窗口。它能拦截越界的多边形变化，仍需逐网核对连接与性能。

## 没有参考版图时怎么自检

在相同接口条件下试排，先验证最难接的支路，再复制单元。从仓库根目录运行下面的[合成算例](skills/virtuoso-layout/references/offline.md)，只需要 Python 3.10+。

```sh
python skills/virtuoso-layout/scripts/group_audit.py skills/virtuoso-layout/assets/examples/groups.json --out run/groups
```

打开 `run/groups/groups.json`。单排 ABBA 的两组质心重合，横向分布仍相差 2 µm。两处换层点沿同一根直条分散后，最远汇流距离从 10 降至 3 µm。真实设计需要提供有效单元坐标和已核实的落点，另查隔离、连通、压降与寄生。

## 从原理图网表生成并核对计划

从保存版原理图导出独立的 CDL。用 [规划检查器](skills/virtuoso-layout/references/gates.md) 生成 `plan.json`，补全通道、预算、两套布局和代表单元，再用同一份原始网表核查。已有旧计划可用 `--migrate old-plan.json` 代替 `--init`，生成新草案。每次输出使用新目录。

```sh
python skills/virtuoso-layout/scripts/plan_gate.py --init --cdl source.cdl --top TOP --out run/draft
python skills/virtuoso-layout/scripts/plan_gate.py run/draft/plan.json --cdl source.cdl --top TOP --out run/check01
```

也可以在仓库根目录直接验证附带的合成算例，无需安装 Virtuoso 或 KLayout。

```sh
python skills/virtuoso-layout/scripts/plan_gate.py skills/virtuoso-layout/assets/examples/plan.json.example --cdl skills/virtuoso-layout/assets/examples/plan.cdl.example --top DEMO
```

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
