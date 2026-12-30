# 从器件测量数据编译原生候选

**适用范围**　五管 OTA 和三端 1∶1 两管镜。此处是 Step A 的离线工具。它们读取表格、生成候选、编译 SKILL 文本或对账，均不启动 Virtuoso。现有[电流镜原生流程](mirror.md)独立保留。未传 `--footprints` 时仍使用[合成 OTA 流程](layout-flow.md)。

## 可复现的合成演练

在技能目录用 Python 3.10+ 与 klayout.db 执行。命令只创建新文件，重新试验请更换输出目录。示例的工艺、层、器件尺寸、模型和预算全部为构造值，不可转作工艺依据。

~~~sh
python scripts/layout_flow.py build --cdl assets/examples/ota5.cdl.example --top OTA5 --footprints assets/examples/footprints.json.example --rc assets/examples/early-rc.json.example --run run/a01
python scripts/ir_to_skill.py --ir run/a01/c00/ir.json --site assets/examples/site.json.example --out run/a01/build_candidate.il
python scripts/pdk_probe.py --plan run/a01/c00/plan.json --site assets/examples/site.json.example --out run/a01/probe.il
python scripts/oa_readback.py --top OTA5 --site assets/examples/site.json.example --out run/a01/readback.il
python scripts/layout_flow.py review --cdl assets/examples/ota5.cdl.example --top OTA5 --footprints assets/examples/footprints.json.example --rc assets/examples/early-rc.json.example --run run/a01
~~~

这里先使用[预制测量示例](../assets/examples/footprints.json.example)构建，再展示如何导出三份独立文本。最后一条没有原生测量，预期为 `normalized_observation=NOT_CHECKED`。不要加载这些示例脚本到共享 CIW。完整仓库可在仓库根目录运行 `python -m unittest discover -s tests -p test_native_roundtrip.py -v`，覆盖从编译文本模拟采集、回读核对与三种篡改。测试中的 mock.bin 只是占位字节。

~~~sh
python scripts/layout_flow.py build --cdl assets/examples/mirror2.cdl.example --top MIRROR2 --footprints assets/examples/footprints.json.example --run run/m01
python scripts/ir_to_skill.py --ir run/m01/c00/ir.json --site assets/examples/site.json.example --out run/m01/build_candidate.il
~~~

[两管镜示例](../assets/examples/mirror2.cdl.example)为两个逻辑管，各四个并联单元。按二极管支路、同栅共源、体端、极性和顶层端口识别。这里要求两边各 2 至 64 个相等的偶数单元，按两行交错匹配。单倍单指电流镜沿用既有专用流程。三端例子的回流须在父层查证，外部回流压降和未标定的电气指标保留 UNKNOWN。

## 数据契约

- [site.json.example](../assets/examples/site.json.example) 只映射技术库、候选库及视图、实际层和用途、标准孔名、器件 master、CDF 名称与类型、允许朝向和识别层。不同逻辑金属须有可逆的实际映射。站点不得提供任意代码。探针和生成端只调用目标 master 的 CDF 回调。每轮使用全新独立目录及候选库，技术库、工艺文件、真实配置、网表和所有原生结果留在私有工程。
- footprints.json 顶层含 `schema_version=1`、`tech`、`dbu_per_um`、`grid`、`layers`、`rules`、`devices`、`probe_sha256`。坐标、宽度和间距均是整数 DBU。矩形按左下、右上排列。网格必须能精确换为十进制微米。中心线和孔的全宽为两倍网格的整数倍。layers 是离线预览的七个无冲突图层编号与类型，真实 OA 层映射只从 site 读取。
- `rules.min_width`、`min_space`、`via_enclosure` 分别按 M1、M2 列出。当前生成器支持 `rules.vias["M1:M2"]` 的方孔 size 和各向同性中心距 pitch、按阱类型的 min_well_space 和可选 min_implant_space。植入层数据只留档，不代替规则检查。斜线、非等向孔及偏心孔须另适配。验证器按声明的层对过滤连通，仅授权层可用。
- devices 由唯一规格键索引。每项含 model、resolved_params、bbox、core_box、well_box、well_type、allowed_orients、terminals。坐标是相对 R0 PCell 原点的局部值。well_box 可为 null，此时同类器件按共享衬底检查。每个 D/G/S/B 项均为非空的 `{layer,box}` 列表，接受多个矩形落点。没有合法金属窗口、需要外接体端或缺少实测数据时停止并补适配，禁止猜测端点。
- 源网表的 m × nf 只展开一次。探针按模型、有效 W/L 和原始 nf、m 登记，等价单元合并测量。resolved_params 的 w、l 是可求值的 SI 字符串，nf、m 是整数 1。实际多指共享扩散、总宽语义和额外 CDF 参数须在站点验证，禁止对未支持的模型偷偷缩放。
- `probe_sha256` 是去掉其自身后用 layout_ir.digest 计算的规范 JSON 哈希。IR 的 footprints_sha256 覆盖完整对象。探针另绑定 mapping_sha256，覆盖除新候选库名外的站点字段。真实流程须使用探针产生的绑定数据，换模型、参数映射或层表后重新采集。哈希只用于版本核对。

## 试排、筛查和编译

1. 从独立 CDL 或保存版原理图的独立导出获取 source、intent 和模型极性。实际探测的输入用 plan_gate 从独立 CDL 初始化的 plan，先生成隔离 `probe.il`。在获得授权的独立批处理采集后，给同一条 pdk_probe 命令增加 `--table probe.tsv` 并把 `--out` 改为新的 footprints.json。表需有同源签名、实际 DBU、网格、规则、master 框、端子和回调结果，末行必须为 DONE。
2. 把该文件传入 build。自动规划根据实际窗口、行两侧网数、轨距、阱距及侧边通道计算行高、节距和框，固定端口比较 measured 与 offset。自动方案另出同摆位的 all_drops 对照，逐端打孔。c02/local-links.json 记录相对于该对照，选中方案的逐项退化。若预估缺失或越限，先看状态，不能用空清单证明无退化。提供 `--plan` 时保留原计划，不能放入就报告受阻。plan.match 的 allowed_orients 可缩小许可范围。支持 R0、MY、MX、R180。G0–G3、配对朝向、体端、槽位、混合高度、禁穿、分层净距和阵列包围分别检查。
3. `plan.nets[网名].widths` 可声明各层 DBU 宽度，`via_array` 为 [行数,列数]，单孔默认 [1,1]。未给宽度时结合最小线宽与阵列包围定宽。给定宽度不足就拒绝。器件在 IR 中同时记录 spec_key、origin_xy、box、core_box 与变换后的端子 access_box。M1 自动短连仅替代 M2 末段，限定同单元、同网、同侧、无异网引出阻挡、单段不超过三轨，保留供电和阵列汇流孔。可用逐网 local_links=false 禁止短连。仍须通过全量几何和电气检查。其他水平汇流用 M2，M2 端口先检查局部过渡，受阻不借高层。内部 planned_tap_um 是规划抽头，真实指端最远距离仍待测量。
4. 调用[布线前电气预估](early-rc.md)。FAIL 阻止编译。UNKNOWN 仅能输出带 HOLD 的文本草稿。命令行编译器读取 ir.json 同目录的计划、估算、几何与合成 GDS 回读，复算几何与回读，核对版本和站点。使用了外部混排记录时向编译器传同一个 `--packing`。仅供嵌入调用的 `compile_skill(ir, site)` 是底层文本生成函数，不能替代完整检查。
5. 生成的候选脚本检查新库和新视图、网格、CDF、实例端子、金属和孔的网络绑定、pin 与标签。先画承托金属，再建 pin。已有目录、库或视图会拒绝覆盖。未适配护环时显式拒绝 guard_rings。实际执行、保存后锁检查和同版 stream-out 由 Step B 的授权包装器负责。`stream_argv` 只在 OA 摘要一致、无锁、有独立层表和新输出位置时返回参数。

## 独立回读

只读脚本仅依赖站点与目标顶层，独立进程以 r 模式打开保存版，输出 readback.tsv。禁止使用生成器的坐标充当观察值。对齐三个阶段各自的日志和 BATCH_DONE，确认没有 BATCH_FAILED 或异常，核对保存前后文件身份和独立进程退出状态。以下命令用于已有采集表和同版 OA 的私有环境，替换文件名和编译摘要。

~~~sh
python scripts/oa_readback.py --site site.json --top OTA5 --table readback.tsv --ir-sha256 IR_DIGEST --oa layout.oa --out observation.json
python scripts/layout_flow.py review --cdl source.cdl --top OTA5 --footprints footprints.json --rc rc.json --run run/a01 --observation observation.json --oa layout.oa
~~~

复核须复用构建时的顶层、意图、模型、计划、预算与父层变换。有 `--parent` 时采集器还需独立的 `--parent-ports`。NORMALIZED_OA_V1 含 kind、ir_sha256、oa_sha256、映射摘要与 observed。observed 核对顶层、工艺、DBU、网格、实例原点与朝向、回调后参数、完整框、逐端网与窗口、端口和标签坐标、分网分层金属区域、孔位与行列。金属按区域异或比较，顺序、等价拆分或合并不产生差异。过孔按多重集合核对，重复和缺失分别报告。

退出码 0 表示当前检查通过，1 表示差异或选中方案受阻，2 表示输入、版本或运行错误。缺少独立回读时为 NOT_CHECKED。模拟 MATCH、合成 GDS 连通或脚本文本编译成功均保留 HOLD。站点物理规则、实际 PCell 可编辑性、DRC、LVS、PEX 和性能验收仍须按[正式流程](verification.md)逐项取证。

### 站点生成的冻结 IR 独立对账

新平行 MOS 行同时冻结[逐缝连接优先级](sd-priority.md)的 `ir.sd_priority`，独立观测顶层另交同名实测表。漏缝、换对、改孔、未解释跳级或预算未知均无法通过整体验证。

共享单元先按[拼接和失配](diffusion-share.md)复核接缝。带实体 Dummy 的候选必须冻结 `diffusion_rows`，严格登记每个附加实例及四端。核对时实体 Dummy 数量独立于源端功能指数，仍参与完整 OA 实例比较。

当私有适配器已独立生成、筛查和冻结多指 MOS 候选时，可以只核对保存版。将建库前单独封存的 `layout_ir.digest(ir)` 传入 `--frozen-ir-sha256`。禁止从待验的 observation 取期望值。`--run` 指向同一版 `plan.json` 与 `ir.json` 所在目录。`--oa` 使用对应保存视图的原始字节文件。采用逐指 W，按 nf × m 累加单元数。有意图或父层时补充同版 `--intent` 和 `--parent`。

```sh
python scripts/layout_flow.py review --cdl input.cdl --top OTA5 --run candidate \
  --observation observation.json --oa saved.oa --frozen-ir-sha256 "$PINNED_IR_SHA256"
```

`FROZEN_OA_COMPARISON` 复查独立源码、规划门、器件及端口清单、IR 和 OA 摘要与可观察实物。它不重放生成器、工艺特有辅助图形、RC 或物理验证。站点另行重放并逐项对账额外端子、回调字段、接触、阱和护环，所有结果保持 HOLD。常规候选仍执行默认完整重放。
