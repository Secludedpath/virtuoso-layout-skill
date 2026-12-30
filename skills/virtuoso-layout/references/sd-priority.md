# 源漏连接优先级与独立回读

逐条检查相邻 MOS 的相向端。先判断两端能否直接连通，再确定整网还要接到哪里。对称位置成对试排，任何一侧不满足电流、压降、匹配、接入或寄生预算时，整对回到候选比较。单缝排名不能豁免整组验证。

## 先核对端网和实形

从独立网表生成并[复核计划](gates.md)。按[原生拼接检查](diffusion-share.md)确认实际左右端别、模型与方向、注入层、阱和体端、有效尺寸、栅距、LOD、Dummy 及原生拼接模式。栅同网不能证明源漏同网，D–S 互换必须有模型及工艺依据。独立 Kelvin 或感测分支必须保持独立至规定的汇合点。不能移动或重叠完整 PCell 来冒充合法拼接。

| 次序 | 本地连接 | 允许条件与回退 |
|---|---|---|
| 1 · `OD_ONLY` | 直接共享扩散，不加 CONT 或金属 | 只有两只独立单指管的 D–S，原生无接触拼接已实测。内部网恰好两个端点，不能有外部端口、其他指、栅、体、无源负载、Dummy、抽头、探测、汇流任务或金属支路。串联岛另核扩散电阻与通过电流。 |
| 2 · `OD_SINGLE` | 同一扩散条带共用一列接触 | 单列可以有多个物理 CONT。合并同时导通电流，检查电流密度、接触电阻、压降、局部拥挤与匹配。 |
| 3 · `OD_DUAL_M1` | 共享扩散，两列 CONT 在 M1 合并 | 单列不足或原生不支持时优先验证。核实物理 M1 连通、最窄颈部和两侧接入。记录是在局部短桥、落点还是整行电源轨相连。 |
| 4 · `SEPARATE_M1` | 分立扩散，各自接触后在 M1 就近连接 | 共享不可行或不满足预算时保留分立器件。逐侧检查接触和真实路径，整行同网不代表局部短桥已经验证。 |
| 5 · `COLLECT_M2` | 分开的 M1 分支分别上 M2 汇合 | 只在多个单元确需汇流、M1 方案受限、计划允许 M2 且各臂及共干均合规时使用。先比较重排与调整通道，不能借机越过无关器件。 |

前四级描述本地接法。第 2–4 级即使已经本地接通，整网仍可能需要 M2 干线。五管 OTA 的输入对公共源还有尾管漏极，负载公共源还要接电源和相应体端。两者都不能套用第 1 级。屏蔽、阱接触、保护环与返回路径独立检查。

## 运行

在技能目录执行。使用[合成试排](../assets/examples/sd-priority.json.example)和[五管计划](../assets/examples/ota5.json.example)可复现单列过载、双列在 M1 合并后共用一只 VIA12 的选择。所有数值仅供测试。

~~~sh
python scripts/sd_priority.py assets/examples/sd-priority.json.example --plan assets/examples/ota5.json.example
python scripts/sd_priority.py trial.json --plan plan.json --ir candidate-ir.json
python scripts/sd_priority.py frozen.json --plan plan.json --ir candidate-ir.json --observed saved-seam.json
~~~

每个物理接缝、工况和回流方向各建一表。先不填 `selected` 试排，再填选中项重跑并封存。传入 `OD_ONLY` 时必须提供该候选冻结 IR，通过 `diffusion_share.check` 核实 `contactless_ds` 声明、探针绑定和纯内部节点。其余拼接使用独立行检查及实物证据。输入不能用工艺默认值填补缺失额定。

- `version=1`，`plan_sha256` 用 `layout_ir.digest(plan)`，`condition` 写实际工况。`endpoints` 为左、右逻辑端点，`units` 为对应的两个不同物理 ID。同一逻辑器件的不同指数需要各自 ID。`access` 取 `normal`、必须引出的 `tap` 或禁止在此合并的 `separate`。所有非 MOS 负载也要保留在计划里。
- `left_uA`、`right_uA` 为两侧最坏同时导通电流的绝对值。接触方案保守相加，纯串联岛按两端较大值筛查。共干 `collector_uA` 至少覆盖本地和，还须包括该段其他汇入电流。多模式和反向回流分别验证。
- `limits` 给出降额后的单孔 `cont_uA`、`via12_uA` 和工艺、冗余所需的 `min_cont`、`min_via12`。每组下限取冗余要求和电流除以单孔限额向上取整两者较大值。M1 直接闭合时无需 VIA12。合并后只算一次共享孔组，分开上 M2 时按左右两臂独立校核。若分流不均，需按最坏支路降额并补独立检查。
- `limits` 还需最大 `R_ohm`、`C_fF`、`delta_R_ohm`、`delta_C_fF` 和 `drop_uV`。候选填同名实测或有依据的估算值，差值取绝对值。程序以最坏电流乘路径电阻估算压降，若计划中的电阻或电容预算更严则取更严值。另用[条带电气检查](share-electrical.md)核对逐指、最窄 M1、全邻域、Dummy、整网实孔分组与回流。
- `candidates` 按名称列出实际试排。每项带 `evidence`、`net`、`continuous_od`、`same_domain`、`same_m1`、`same_m2`、`cont_columns`、`cont_count`、`via12_count`、`capacity_uA` 和上述 R/C 数据。`capacity_uA` 取本地及共干有效承载瓶颈。共享需 `probe`，D–S 另需 `sd_approval`，引用对应探测和模型证据。程序只核对引用完整性，仍需复核原件。
- `contacts` 按从左到右各列的物理孔数填写。`via12` 写本次引出的独立孔组数量清单，例如 `[]`、`[2]`、`[1,2]`。`same_m1` 表示接触在同一 M1 连通域，`same_m2` 只计本处经实孔接入的同一条 M2 汇流轨。任何上 M2 的候选都要给 `m1_limit` 记录低层受限证据，超过计算下限写 `extra_via_reason`。不要把整行电源轨的孔分配给每个局部接缝重复计容。
- 用 `blocked` 按等级名记录未能建立的优先方案及具体淘汰证据。缺试排和缺证保留 UNKNOWN，已知违规候选会被淘汰。满足全部硬约束的同级可选方案按孔数、压降、寄生电容及名称稳定排序。若有可靠性、匹配或性能要求，先落实为预算和孔数下限。
- `--observed` 读取独立保存版实际几何。提供 `units`、`endpoints`、`plan_sha256` 和冻结报告中的 `trial_sha256`，其余字段为 `net`、四项几何布尔值、三项列孔数及 `contacts`、`via12`。摘要用于防止串版。几何字段必须从实际导体和接触提取。逐缝比对之外，按[原生回读](native-ir.md)另核全图、真实层、孔位、包围、走线与接口。
- Python 接口 `check(data, plan, *, ir=None, observed=None)`。仅观察历史实物时用 `observe(plan, endpoints, geometry, access)` 分类，结果始终未验收。程序不编辑版图，也不根据推荐自动删孔。

退出码 0 表示试排证据在所填约束内，1 表示选中项违规、跳级、无可行方案、回读不符或协议错误，2 表示命令或读写错误，3 表示缺证。所有结果均保留 `release=HOLD`，独立 OA、DRC、LVS、PEX、可靠性和性能验收仍需分别完成。

## 冻结 IR 与整行回读

新生成的平行 MOS 行在确定候选后，把本工况的逐缝表存入 `ir.sd_priority`。键为本版唯一接缝编号，值为填写了 `selected` 的完整试排表。先冻结计划，再冻结各表和整个 IR 的规范摘要。必须覆盖 `diffusion_rows` 中每个相向端同网的相邻功能单元对，顺序由左到右。Dummy 另走行端检查。不同工况分别核对，避免在同一份冻结表中重复登记同一单元对。

在独立的 `NORMALIZED_OA_V1` 记录顶层追加同键的 `sd_priority`。每项采用上面的保存版格式，另带 `cont_xy` 和 `via12_xy`，分别为实测物理孔中心的 `[x,y]` 数组，均用 IR 顶层整数 DBU，确实无孔填空数组。只记该接缝的直接引出，整行公用孔组另由 `share_electrical.py` 对账。站点适配器从实形提取这些字段，禁止把冻结试排表原样复制到观测中。

按[冻结版原生复核](native-ir.md)运行 `layout_flow.py review --frozen-ir-sha256`。若任一侧含此字段，检查器要求两侧清单完整，重新推导相邻端、接触列与实孔、OD 连续性和域，禁止同一 VIA12 多次分配，并逐缝运行优先级复核。全图对账 `observation=MATCH` 仍可能伴随总结果 FAIL 或 UNKNOWN。只有总状态 PASS 时该命令才返回 0。旧 IR 与回读同时没有该字段时保持原流程，不能据此声称执行过源漏优先级检查。

## 在原生发射前选择接触列和孔数

适用于已证明连续扩散、必须汇到 M2 的匹配行。每条接缝有真实的多单元汇流依据。先排除无需引出的内部节点和能用 M1 完成的本地连接。普通平面 IR、无接触 D–S 及分立短接仍走各自流程。默认离线器件不会自动变成可拼接 PCell。

```python
from sd_generate import generate, landing, verify_choice

# build(columns, count) uses the actual PCell probe for each column option.
# Place cuts at landing(sorted_contact_x, count, pitch, grid) in integer DBUs.
result, report = generate(build, evidence)
if result is None:
    raise ValueError(report)
verify_choice(result["ir"], result["plan"])
emit_native(result["ir"])
```

- `build` 返回含 `ir` 和 `plan` 的字典。分别构造 1、2 列与 1、2 孔的完整组合，先验证端口、几何和 DRC 预检。站点无法实现的组合用 ValueError 给出依据。检查器从图形重算列数、接触、M1 岛、孔位和 M2 包围，并检查镜像关系。所有候选保持同一规划和接缝端点。
- `evidence(key, seam, artifact)` 返回两个字典。第一个包含 `condition/access/left_uA/right_uA/limits`，工况和预算跨候选一致。第二个包含本版 `m1_limit/capacity_uA/collector_uA/R_ohm/C_fF/delta_R_ohm/delta_C_fF`，必要时提供 `sd_approval/extra_via_reason`。字段含义见前文。用实测值或注明来源的保守边界，不得用平均电流代替最坏同时峰值。
- 逐缝淘汰过载、压降、绝对 R/C 和失配超预算的组合，再按局部连接优先级、总孔数、最坏压降和电容排序。跨组使用相同方案，保留较严接缝的决定。缺额定值默认停止，只有明确的几何实验允许 `allow_geometry_trial=True`，状态 UNKNOWN 且 HOLD。已知超限始终淘汰。
- 分别归档 report 和选中 IR。`sd_selection` 绑定方案、候选证据和实际几何。独立打开保存版，重建接缝、接触坐标和真实孔中心，再用 `sd_priority.review_rows` 核对。额定值完整时仍需独立验证和提取。可执行示例见仓库 `tests/test_sd_generate.py`。
