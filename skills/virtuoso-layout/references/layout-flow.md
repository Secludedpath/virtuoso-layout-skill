# 从独立 CDL 到可复核的合成版图

适用于外部偏置、单端输出、差分输入对、二极管连接的镜像负载和一只尾管组成的五管 OTA。本页介绍不传 `--footprints` 的默认路径，只生成**合成占位、端口和双层布线**。测量窗口、原生候选编译与独立回读见[原生候选接口](native-ir.md)。运行需要 Python 3.10+ 和 klayout.db。模型、节距、落点、金属和孔仅为演示。没有真实 PCell、阱、护环和制造层映射。另见[原生两管电流镜](mirror.md)。

## 两条可复跑的命令

在技能目录执行。首条写入新目录，第二条重新读取独立输入，复算规划与预估，并打开每一份已导出的 GDS。review 不写回结果。已有目录不可再用 build 覆盖。

~~~sh
python scripts/layout_flow.py build --cdl assets/examples/ota5.cdl.example --top OTA5 --rc assets/examples/early-rc.json.example --run run/ota01
python scripts/layout_flow.py review --cdl assets/examples/ota5.cdl.example --top OTA5 --rc assets/examples/early-rc.json.example --run run/ota01
~~~

先看 run/ota01/summary.json 和各 c00、c01 等目录的 preview.svg。用 KLayout 打开 synthetic.gds。选中的基线恒为 c00，另外几项是试验对照。报告中的最短项只在已知示例预算内按线长、孔数和跨线数排序，不替换原选择。查看 changes.json 的逐网升高项，也要读未能导出的候选的 reason。

- 退出码 0 表示选中候选的合成几何与当前核对范围一致。1 表示选中候选受阻或复核发现差异。2 表示输入或运行错误。预算缺失保留 UNKNOWN，允许查看几何。超限阻止该候选导出。即使返回 0，release 仍为 HOLD。REPACK、异层交叉、近距并行逐项复核，禁止以回归通过代替批准。正式验收沿用[原流程](verification.md)。
- 替换为自己的独立 CDL 时传实际顶层。默认仅认识 N 和 P，其他模型用 --models 指向独立 JSON，例如 `{"nmos_a":"n","pmos_b":"p"}`。按拓扑识别，不依赖实例名、语句顺序或管号。VDD、VSS 之外的轨名可用 --intent 传 `{"classes":{"hi":"power","lo":"ground"}}`。原理图端序、模型和尺寸变更必须重建。预算和工艺未知时省略 --rc，禁止给真实设计套示例系数。
- 原 [plan.json v1](gates.md) 仍可通过 --plan 输入，原有命令和门限保留。示例 ota5.json.example 的 stacked 可布，side 受框宽限制会列为受阻。自带计划不会被自动重写。--output-side left 可以整体交换输出和偏置的侧边通道，默认 right，改变接口条件后重新冻结基线。
- 适配器只接受五只四端 MOS、六个顶层口、八个独立网络。自动规划限定同组等尺寸、相同偶数单元且每管最多 64，尾管 1 至 64。单元数按 m × nf 推导，不自行改指。总宽模型与 nf > 1 的组合、未知极性、额外偏置管、超出四个抽象汇流点的端子等须补适配。合成占位按尺寸缩放并限幅，不按图中的核心尺寸反推 W/L。

## 四个环节和数据边界

1. **规划**　plan_source 从 CDL 展开逐端网络，ota_plan 沿二极管、输出、共源点及尾管识别角色，plan_gate 用独立意图检查 G0–G3。自动计划按参考与输出支路固定单元归属。四次试排分别采用初始分组、尾管远离输入对、两组缩小横向节距、缩小节距并枚举各行最多 24 种走线顺序。末项优先减少近端跨线，再减少引出长度。保持框、端口和电气条件一致。
2. **生成**　layout_ir.place_group 展开匹配阵列，add_unit 建立核心、有效占位、D/G/S/B 窗口和抽象抽头。comb、wire、via 将端点接到横向 M2 汇流线和纵向 M1 干线。early_rc 在写出几何前估算支路电阻、供回路压降及邻网寄生，见[模型及缺证处理](early-rc.md)。通道需求仍来自 v1，只有实际建出的导体接受实形检查，逻辑通道预算不代表已验证真实工艺容量。
3. **验证**　ir_verify 按阵列行列与节距反推成员，按同网导体交集和过孔检查连通，调用 route_screen 检查层与禁穿，调用 route_choice.gap 检查相向行与邻居，记录整轨富余、跨线与近距并行，逐段冻结长度。净距只覆盖列出的截面。检查器保留[分组试排](packing.md)，对齐行的有效框使用 slot，故同高行可不适用。若行高比或利用率触发比选却缺表，阻止导出。用 --packing 输入按候选名和行 ID 索引的表，例如 compact → input.0 → 对象，内含 selected 字段及 comparison 字段，后者为 packing.py 输入。逐一核对所选位置与占位，不接受另一版的表。
4. **复核**　独立运行 review。重新从源推导预期数据，ir_review 逐字段核对记录，ir_gds 使用 KLayout 重读磁盘文件，按单位变换、实际几何、端口金属承托、逐网金属异或与孔位核对。另去掉 GDS 图形属性，用裸金属合并连通区域并通过真实孔位连接，按端口和端子窗口检查开路、短路和悬空。即便 IR 和导出文件同时存在相同错误，这项仍会独立查连通。缺项、同名旧版、改一格、调换单元、端口换序、改层及少孔均阻止通过。重放同一组算法可能保留共同错误。此环节只核对生成物，不能替代独立人员复核或物理 LVS。

## IR v1 和证据

- inputs.json 固定源、意图、计划、模型映射、估算系数、接口条件、试排名单与试排证据。源 CDL 摘要按原始字节，其余配置按规范 JSON 比较。每项有独立 plan.json、gates.json、ir.json、geometry.json、estimate.json。readback.json 只在有实际导出时生成。哈希用于追溯版本，不能证明采集方独立性。
- ir.json 包含 ir_version、scope、top、candidate、source、plan_sha256、dbu_per_um、grid、origin、frame、instances、terminals、ports。合成版另有 layers、segments、vias。坐标为整数 DBU，1000 DBU/µm，5 DBU 网格。框为左下与右上坐标，原点为零，plan 的物理尺寸用 µm。每个段的两端延伸半线宽，孔位为两个中心线交点。GDS 使用自定义属性保存身份，删除属性或重写层表须重新核对。
- 可选的 --parent JSON 预先冻结 orient 和 origin，支持 R0、MX、MY、R180 和 DBU 平移。若要核对另行采集的标准化记录，在 review 另传 --observation 和 --oa。记录须为 NORMALIZED_OA_V1，含 kind、ir_sha256、oa_sha256、observed。字段投影见 ir_review.measurement，使用父层时还要单独采集 parent_ports，按网核对变换后窗口与位置。必须有独立导出的实际数据和相应 OA 原始文件，禁止把预期数据复制为回读。本页合成模式保留原字段投影。原生候选用 oa_readback.py 模板采集，未提交时为 NOT_CHECKED，不能由此升级到 G4。
- 有完整的两管镜归档时，另运行 `python scripts/mirror_ir.py RUN --out mirror-ir.json`。推荐用 --result-sha256 指定独立留存的 result.json 哈希。输出放在归档之外。NATIVE_MIRROR_RECTANGLES 保留实测网格、PCell 落点与矩形，检查原生重开表及独立 CDL。矩形角色与网由计划提供，GDS 仅核验文件摘要。原生矩形没有猜测的中心线，不直接套用合成 RC 模型。

## 设计参考

[analog-layout-skills 4ffc7c8](https://github.com/w1213ph/analog-layout-skills/tree/4ffc7c8ce45bc53850ca28feefa810e43b707b09) 的 [接口约定](https://github.com/w1213ph/analog-layout-skills/blob/4ffc7c8ce45bc53850ca28feefa810e43b707b09/als/ir.py#L303-L326) 与[工程核对](https://github.com/w1213ph/analog-layout-skills/blob/4ffc7c8ce45bc53850ca28feefa810e43b707b09/als/project_verifier.py#L348-L353) 给出分工思路。上游 [NOTICE](https://github.com/w1213ph/analog-layout-skills/blob/4ffc7c8ce45bc53850ca28feefa810e43b707b09/NOTICE) 标明 GPL-3.0。本实现沿用本项目独立网表、v1 计划和检查器，未引入上游代码。公开 OTA-001 v001 仅供辨认五管核心与额外偏置器件，示例为独立合成电路。
