# 从原理图生成、迁移和检查 plan.json

单独运行 plan_gate.py 只给规划结论，distances 为空即未覆盖该项。五管 OTA 可继续执行[候选生成和保存图形核对](layout-flow.md)，在同一版次检查摆位、路径和估算。

有相邻 MOS 源漏时，G3 对照[五级优先顺序](sd-priority.md)冻结每处物理单元、端别、接触列、M1 合并点和独立 VIA12 孔组。G4 用独立回读逐项对账，重查全网及回流。只通过计划清单不能省略这两次检查。

新绘、重排或重布时，先用独立网表生成计划。只修局部时固定其余对象，不因检查扩大可编辑范围。G0–G3 检查声明和源数据，G4 复查生成的几何及原生验证结果。缺证项不能按通过处理。

## 1. 使用同一输入完成整个流程

在技能根目录使用 Python 3.10+。从已保存的 OA schematic 用站点现有流程导出独立 auCdl，记录原理图库、单元、视图和依赖哈希。已有 CDL 可直接读。截图、手填器件表、版图提取网表和计划本身不能代替原理图网表。文件保存在项目私有目录，禁止上传工艺或设计数据。

```sh
python scripts/plan_gate.py --init --cdl source.cdl --top TOP --out run/draft
python scripts/plan_gate.py run/draft/plan.json --cdl source.cdl --top TOP --out run/check01
```

第一条命令生成带待填项的 `plan.json` 和来源摘要 `draft.json`。第二条每次从独立 CDL 重新展开并检查。在两步之间由 Agent 补全实际布局计划。运行结果为新目录中的 `plan_gate.json`，包含输入哈希、各关结果、首个阻断关卡、问题和未知项。输出目录不可复用。只读复查可省略检查命令的 `--out`。

| 返回值 | 意义 |
|---|---|
| 0 | 初始化或迁移时只表示草案生成。检查时仅表示所列 G0–G3 通过 |
| 1 | 规划失败或未知，按 first_blocked_gate 返回对应步骤 |
| 2 | 输入、格式、网表解析或输出目录错误。修正后重跑 |

**可直接试用**　使用[合成网表](../assets/examples/plan.cdl.example)和[填妥的同格式计划](../assets/examples/plan.json.example)。样例参数没有工艺含义。

```sh
python scripts/plan_gate.py assets/examples/plan.json.example --cdl assets/examples/plan.cdl.example --top DEMO
```

预期 4 条原始器件记录，8 个网络，1 个匹配候选，2 个载流端。试在副本删除 FB，G0 阻断。将 FB 的预算改为 null，G1 阻断。删除匹配记录，G3 阻断。

## 2. 五道关卡和唯一格式

`schema_version=1`。不要重写标识、修改计划内的源数据来规避检查。入口自动填写 schematic、devices、nets、match、collect、limits。新输入要重新生成计划并对照旧稿。

| 阶段 | 必填及判定 | 失败后的动作 |
|---|---|---|
| G0 电路 | 核对独立文件哈希、顶层、端口、每个层级实例的类型、模型、参数、端序及连接、每网完整端点和类别。端点不去重，短接的多个端子分别列出 | 回到原理图和 CDF 查原因，不得删网或交换端子 |
| G1 预算和通道 | 各网填写 layers、channel、正整数 tracks，通道给正数 width、pitch。敏感网须有正有限数值 R_ohm_max、C_fF_max。空值、字符串和布尔值不能代替数值 | 分清预算缺失与实测超限。先调出口、轨道、摆位和通道 |
| G2 平面图 | frame 为宽高。blocks 为左下原点系内的矩形 [左,下,右,上]，每个器件填 block。至少两个不同方案，选中项使用顶层 blocks，淘汰项须列出同名块的另一套坐标和 rejected_because | 量最窄处，解释大空带，重排整组。存在硬冲突的备选可如实保留 |
| G3 单元 | 每个匹配候选给 rows 与 pitch_um。每个载流端给 finger_um、taps_um 和 limit_um。缺组、换成员、少单位、漏端或抽头过远都阻断 | 复核最难接的边角与内部单元。比较排布和分布式接入，重新检查 |
| G4 分级复核 | 保存并回读代表单元、子模块、顶层，核对[器件和端子](drawing.md)、[实际走线](screen.md)、[位置矩及汇流](offline.md)和[原生验证](verification.md) | 未通过不得向上晋升。按授权范围执行，缺必需证据记未验收 |

- 类别为 signal、sensitive、bias、clock、digital、power、ground。普通 signal 可细分为其他局部类型。G1 支持 M1、M2、TM1、AP1 等规范层名。局部网默认最高 M2，升层须有 exception。供电及地使用高层须有 evidence，每个都要写 return，指向另一条电源或地。外部回路写 `external:实际接口名` 并给 evidence。脚本核非空及占位值，批准权限、低层方案、区域和代价仍按[用层约束](routing.md)逐段复核。
- 所有长度用 µm。每个网络给一条容量受限的主通道，按 width/pitch 向下取整。多段共享、拐角和孔包围仍按[通道规则](floorplan.md)逐段复算。空白为功能块占位网格估算，需核对用途和实际掩模。
- rows 为同宽字符串数组。A、B 分别按 members 顺序映射到器件，每字母一个有效单位，点号为空位。按 m × nf 守恒，支持两组数量不同。pitch_um 为两个正数。比较质心距离和两轴 RMS 比，单边零离散判失衡，两侧均为零时比值为 1。另报 xy 协方差差值。suggested_match 仅试有限的交错、分行及镜像方案，保留数量，可能改变行列或空位，需复核可放性、邻居、方向和末端 RC，不自动改版图。非均匀节距和不同单位贡献再用真实坐标复算。
- collect 逐端对应直线服务区间，taps_um 为从 0 到 finger_um 的不重复位置。最远距离取两端空档和相邻点间距一半中的最大值。断段、分支和多级孔栈需沿真实路径计算。

## 3. 自动提取的范围与独立设计意图

读取自包含、已求值的 CDL / SPICE 子集。指定 .SUBCKT 顶层，支持 X 层级调用和可选分隔符 /、续行、.GLOBAL、0 和 ! 全局网，M 四端、R/C 两端、Q 三端、D 两端。MOS 宽长须为数值。数字后缀按 SPICE 解释。以导出端序为准，须核实器件极性、单位和端别。大小写敏感。遇到外部 include、参数表达式、未解析子电路、黑盒和递归时先重新导出或核对转换，不得跳过。用 / 连接层级，保留原始 X 和 M 前缀。

脚本按常用电源、偏置、时钟和敏感网名作初分。按同一父层、同模型、相同源体连接和相同单位宽长识别共栅二极管镜像及非供电共源异栅差分候选，标注相应敏感栅网。多单位供电至端口 MOS 的两个载流端另列候选。无法由连线唯一判定的跨层匹配、无源阵列、隔离域、热源和内部大电流路径，必须对照原理图逐组补充。候选可能误报，不能由器件名断定设计意图。未知的电流、R/C 和工程限值不猜填。

每次命令均可追加 `--intent intent.json`，从独立、经项目确认的文件补充或校正。示例适用于上述 DEMO，使用后须重新初始化。

```json
{
  "classes": {"OUT":"power"},
  "budgets": {"FB":{"R_ohm_max":40,"C_fF_max":16}},
  "collect": ["MB.D"],
  "collect_limits_um": {"MP.D":3,"MP.S":3,"MB.D":2},
  "limits": {"aspect":2.0,"gap_frac":0.08,"rms_ratio":1.5,"centroid_um":0.5,"signal_max_layer":2}
}
```

- `collect_limits_um` 按已识别或显式补充的端点绑定最大抽头距离。计划可收紧，不能放宽。未绑定的端点列在 `unbound_collect_limits`，只能检查计划自报值与抽头位置是否相符，不能证明该值满足电流、压降或电迁移要求。将 OUT 改为 power 后仍保留原识别的 MP.D、MP.S 和 DRIVE 敏感网要求。
- 可用 `match` 增补组名到两个原始层级实例名的映射。已知某 X 模型是 D/G/S/B 顺序的 MOS 时列入 `x_mos` 字符串数组。W 表示多指总宽的模型另列入 `total_width_models`，用于按 W/nf 匹配单位宽度。只有已核实工艺定义才能这样映射。
- 上述 limits 是默认筛查值，不是工艺定值。预算和例外来源写入[记录](../assets/review.md)。单改计划放宽门限、改类别绕过预算或改输入哈希均不能通过。如果确需改变约束，先由项目方确认依据，更新独立文件，重新生成、检查和复核。
- 不要从待查计划选取权威输入。复核者从原工程取得同版网表、顶层及确认的意图文件，独立重跑并查漏项、淘汰理由、抽头与升层证据。作者不得自行放行。没有独立复核时保留未复核状态。

## 4. 距离证据与通道复排

新绘、压缩及重布时，复核涉及的组与支路。检查命令增加 `--distances 距离文件`，按[距离格式](distances.md)计算。间隙过紧或剩余整轨会阻断 G2，路径选错、未选、用层不在计划中或无可行方案会阻断 G1。报告的 distances 为 null 时没有执行距离检查。沿用 plan.json v1，既有计划可直接附上距离文件。由复核者核对该文件的来源、覆盖范围和许可，不能删项换取通过。

## 5. 旧计划迁移

```sh
python scripts/plan_gate.py --migrate old-plan.json --cdl source.cdl --top TOP --out run/migrate
python scripts/plan_gate.py run/migrate/plan.json --cdl source.cdl --top TOP --out run/check02
```

- 旧 source/net 格式按层级展开映射旧别名，核对器件、倍数、MOS 尺寸、逐端连接和端点清单。整数层号转为 M 层，保留回流。名称碰撞、不匹配时停止，不能猜。旧模型名与网表不同时在 `draft.json` 逐组提示，须检查别名和极性。旧 PCell 参数、无源尺寸和非结构化预算仍须按原文件复查。
- 无版本号的旧规划表保留可对应的网络、通道和几何。未绑定的匹配组与汇流项在 draft.json 列出，须按原实例重新绑定。只有 trunks/bands/count 的旧表缺少可靠端点，只重建原理图清单，不猜测布线授权。
- 迁移输出仅为草案，不覆盖原文件。逐项核对 draft.json，补齐缺项，再用同一独立输入检查。旧版的单文件检查命令不再能给出通过结论。
