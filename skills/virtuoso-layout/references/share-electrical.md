# 共享扩散后的载流、漏极接入和 Dummy 附加寄生

先做[逐接缝预检](diffusion-share.md)，以独立原始 CDL 复核计划。保持[原生候选和回读](native-ir.md)的坐标、实例、工艺、端网和方向。旧版冻结 IR 与计划无需重写。测试时按相同源版本、同一负载与工况分别复核未共享和共享方案。

[源漏连接优先级](sd-priority.md)用于单个连接的试排、冻结和回读比对。本页按完整实例清单重建实测条带和并联孔组，整网回流、跨单元共享资源及提取证据须另行闭合。

## 运行与结果

以下命令在技能根目录执行。先生成空表，再用独立保存版和提取证据填表。原生 OA 与 PEX 证据均留在本地私有目录。

```sh
python scripts/share_electrical.py --template --ir ir.json --plan plan.json
python scripts/share_electrical.py measured.json --ir ir.json --plan plan.json --oa saved.oa --pex extracted.sp
```

Python 入口为 `template(ir, plan, rows=None)` 和 `check(data, ir, plan, rows=None, *, oa=None, pex=None)`。oa、pex 传原始字节。默认读 IR 的 `diffusion_rows`，外置表用 `--rows`。若两者均存在，必须一致。模块重新运行旧的行约束，要求已覆盖 IR 中的所有 MOS 及 Dummy，核对计划器件和配对指序。此入口服务于平行栅矩形 MOS 行，不能把缺失的非支持器件静默删去。

- `status=FAIL`（1）表示绑定、清单、格式或预算有问题。未实测的其他项不能抵消确定的越限。
- `status=UNKNOWN`（3）表示审查证据不足，检查 `unknown` 中的路径。输入读写或命令行错误为 2。
- `status=PASS`（0）只说明填写的这组本地量测均在提供的预算内。所有结果均为 `release=HOLD`、`signoff=false`。不能据此推断整网 EM、动态压降、失调、闩锁裕量或流片条件成立。
- `sections` 分列载流、接入、寄生。结果中的 `stripes`、`pairs`、`nets` 保留可核对的原始分项。

## 输入与独立证据

使用[合成表](../assets/examples/share-electrical/measured.json.example)的字段。真实值不明使用 JSON null，不能拿零、占位电流或设计习惯代替测量和预算。以下数据按每个工作模式、温度、工艺角及频率或占空比各建一表。

| 字段 | 填写方法 |
|---|---|
| version、condition | 版本 1，标明实际工况、工作模式、参考节点和计量口径。保存额定表、预算、工况与提取日志来源。 |
| ir_sha256、rows_sha256、plan_sha256 | 建库前封存的 `layout_ir.digest` 规范摘要。模板可计算，必须与独立保存记录核对。 |
| oa_sha256、pex_sha256 | 保存版和相应提取文件的原始 SHA-256。多文件提取可用逐个封存后的清单作为 PEX 证据，另行验证子文件。两项都需要与本版实际输入字节核对，缺项保留 UNKNOWN。摘要只检查字节是否一致，不认证来源，也不证明填写的值来自该文件。 |
| contacts、vias | 以顶层整数 DBU 列出实际 CONT 中心 `[x,y]` 及 M1 到 M2 每个物理孔的 `[net,x,y]`。同一物理孔在父子层重复出现时由采集器合并，证据表不得重复。保留全版接触孔也可，仅 OD 内部孔参与计数。 |
| native_m1（可选） | 顶层 IR 线段未包含原生子层金属时，按独立读回补充真实矩形列表。每项形如 `{"unit":"F0","endpoint":"A.D","net":"OA","layer":"M1","box":[37,22,43,78]}`。须先核对保存版和版图实形，再由脚本核对 OA 摘要、实例框、D/S 端网及其条带内实际 CONT。缺独立 OA 字节或 CONT 时不计入，`native_m1_count` 报告去重矩形数。不得把端口窗口、包围框或未实测区段填为金属。 |
| finger_peak_uA | 按实例 ID 列出自左到右各物理指最坏电流绝对值上界，单位 µA，包含 Dummy。来源应是电路工作电流包络或经核准的保守上界。 |
| ratings | 目标站点同工况的 `contact_uA`、`via_uA`、`m1_uA_per_um` 及并联有效因子 `parallel_factor`（大于 0 且不超过 1）。孔限值按单孔，金属限值按单位线宽。只有经核准可按满额并联时才可填 1。 |
| drains | 匹配实例 ID 对应一个数组，按横坐标升序每个实际 D 条带一项。实测从相同定义的扩散接入点到各自汇流参考面的 `length_um` 和 `r_ohm`。各支路使用相同截取规则。不得用整网金属 R、总线长或平均值代填局部数据。 |
| nets | 每条网记录同口径金属 R（`metal_r_ohm`）、参考电容 `ground_ff` 及按邻网列出的 `coupling_ff`。将衬底、地、电源和有限阻抗偏置分开，内部邻网双向数值应一致。若确有零耦合，按提取范围显式填零。另按网给出 Dummy 的本征、结和互连贡献 `dummy_intrinsic_ff`、`dummy_junction_ff`、`dummy_route_ff`。电容均用 fF。 |
| budgets | `max_length_um`、`max_delta_um`、`max_r_ohm`、`max_delta_r_ohm` 分别约束每个漏极接入和一对接入的绝对差。`budgets.nets` 逐网填写 `max_dummy_ff`、`max_total_ff`、`max_metal_r_ohm`、`max_coupling_ff`（逐邻上限）。 |

## 计算边界

1. 工具以实测栅边切分 OD，拼接处取合并后的共享扩散岛。按相邻指统计最坏电流上界和，避免正负抵消。边界孔与冻结表核对，内部岛从独立接触坐标量取。仅[纯串联 D–S 例外](diffusion-share.md)可免 CONT。该条带标为 `diffusion_only`，用两端已知电流上界的较大值估算串联需求。缺一端即未知。若实物读回多出 CONT 则失败。扩散串阻和额定待单独确认，容量留空，载流审查保留 UNKNOWN。
2. 按下节核对 M1 和 VIA12。接触孔、过孔分别按单孔额定值乘实际唯一孔数及有效因子。每个条带单查 CONT，全组共用的金属和过孔按组校核。保留各级越限。实际接入窗、局部裁切、分流不均、公共供电轨及回流仍需在站点复查。
3. 同一行内按 A 从左至右、B 从右至左配对漏极。逐对检查最大长度、R 和差值，并列出各对绝对差之和。若实际拓扑需要非镜像对应，需先改用设计指定的接入映射，不能把不同功能负载强行解释为电气等效。
4. 每网参考电容加所有邻网耦合为该网的提取总量。按器件、结、互连分别归因的 Dummy 增量另行汇总，避免二次相加。金属 PEX 没有器件本征或结项时必须留空。对照候选总 C 的变化混合了其他布线与位置效应，不能直接视为 Dummy 的贡献。

## M1 连通与共享过孔

先从独立读回核对冻结 IR 的线段和孔。脚本按同网 M1 矩形的正面积重合分组，验证实际 CONT 中心能进入同一连通区。实际 VIA12 位置与冻结清单逐个相等，矩形阵列按 pitch 展开。使用站点提供的孔尺寸与 M1 包围核对落点，旧简化样本仅能检查中心。跨网短路、接缝工艺合法性及 M2 端包围仍需独立验证。只有点接、条带部分触点悬空或跨多个未连通区域时，保留 UNKNOWN，不能把别处同名网上的孔借过来。

- `local_m1` 允许零个 VIA12。要求本网上所有条带在同一 M1 连通区，计划和 IR 顶层端口相符，端口及 G/B 等引出在该区内，且无其他层走线或孔。独立实测为空列表与根本没有做过读回须区分。
- `m1_to_m2` 可单列多孔，也可双列共用一孔。孔数取决于实际连通、需求及额定。每个孔只归入一个 `via_groups` 项。成员 `stripes` 按 ID 指回各条带，组内需求按各条带峰值上界求和，不假设支路抵消或均分。以组内最窄线宽和连接处有效宽度保守检查 M1，再校核公用孔限额。组的 `capacity_uA` 覆盖金属与过孔，分条带的 CONT 仍单查。
- 仅有一条带时保留逐条带的 `via_count`、`capacity_uA` 等原有字段。多个条带共用时，这些字段留空，通过 `via_group` 查唯一公共记录。任一支路电流、适用额定或独立证据缺失均不能得出通过结论。局部上界不能替代整网电流求解。

## 离线合成对照

以下文件只演示计数、预算和字节绑定，包含人工构造的占位字节流。第一条应得到 PASS 与 HOLD，第二条因缺少独立字节核对得到 UNKNOWN 与 HOLD。真实项目不沿用示例额定值、预算或模型。

```sh
cd assets/examples/share-electrical
python ../../../scripts/share_electrical.py measured.json.example --ir ir.json.example --plan plan.json.example --oa oa.txt.example --pex pex.txt.example
python ../../../scripts/share_electrical.py measured.json.example --ir ir.json.example --plan plan.json.example
```

最后按[验证顺序](verification.md)分别保存物理、电气和独立复核报告。
