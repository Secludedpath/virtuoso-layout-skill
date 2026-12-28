# 从已有电流镜到原生版图

## 给第一次使用的人

保存好电路本体，关闭自己持有的编辑锁。保留其他人的窗口和锁。如果 Agent 能读取当前窗口，直接告诉它要使用的工艺。使用独立批处理时指出库、单元、视图。截图可做规划，不能替代保存的 OA。需要确认输入时先用 `inspect`。新手可以指定“只生成版图”“跑到 LVS”或“按站点测试台跑前后仿”。

每轮新建独立目录，终端第一行显示路径。结束后用 EDA 工程环境执行 `virtuoso -cdslib /本轮目录/cds.lib`，在 Library Manager 打开 `result.json` 的 `candidate` 三元组。原图留在原库。要回退就重新使用原库和旧版，候选不会自动注册到共享工程。不要直接打开单个二进制 OA 文件。

## 给 Agent 的执行顺序

1. 确认当前保存原理图与请求工艺。按[检索规则](sources.md)查本地和公开设计，先核对拓扑。参考中的第三支路、dummy 或其他工艺的尺寸不导入本例。
2. 用已有私有站点。主机上运行 [mirror.py](../scripts/mirror.py)，或从客户端运行 [mirror_remote.py](../scripts/mirror_remote.py)。在本技能目录执行下列命令，替换大写参数。不要为了检查而重开用户 CIW。只读检查不写入源设计，仍会在独立目录写日志、导出图和网表。
3. 使用实际输入运行 `build`。当源电路不满足受支持条件，保留诊断并回到通用版图流程。不得擅自改参数、交换源漏或用示例替换。只有获准验证时才追加相应阶段。负载、电压、温度和测试规格不明时不得猜测流片指标。

```sh
python3 scripts/mirror.py --work RUNS --tech TECH doctor
python3 scripts/mirror.py --work RUNS --tech TECH inspect --lib LIB --cell CELL
python3 scripts/mirror.py --work RUNS --tech TECH build --lib LIB --cell CELL --until layout
python3 scripts/mirror.py --work RUNS --tech TECH demo --until physical
python3 scripts/mirror_remote.py --host EDA_ALIAS -- --work RUNS --tech TECH build --lib LIB --cell CELL --until bench
```

`RUNS` 是 EDA 主机上**已存在、可写、位于代码库外**的输出目录。路径用无空格的 Linux 绝对路径。全局参数 `--site`、`--work`、`--cdslib`、`--tech` 放在动作之前。不同项目可用 `--cdslib` 指向当前项目的库定义，仍须匹配同一站点工艺。SSH 复用已配好主机密钥及认证的 OpenSSH，客户端可在 `--` 前指定 `--config`。不传凭据，临时部署仅包含 Python 脚本。远程结果保留在原机，按授权取回本轮报告与截图。超时或断线时先核实已打印的目录、日志、进程与锁，不盲目重放。

| 终点 | 必须核实的结果 |
|---|---|
| doctor | 工具位置、原生版本、PDK、制造网格、器件类型、层号和宽距。依赖存在不保证所有工具许可证都可用 |
| inspect | 读回三个端口、八个端点、回调后的参数，独立 si/auCdl 网表一致 |
| layout，默认 | 同上，再验证单个 PCell 落点、两管镜像、源体接触、闭合衬底环、平接 M1 和引脚，重开检查并导出原生 PNG 和 GDS |
| physical | 同上，再运行站点完整 Calibre DRC 和 LVS，不隐藏规则结果 |
| pex | 同上，再做提取用 LVS、xRC RCC，留存电阻网络、对参考电容和逐网耦合 |
| bench | 同上，再用同一模型和负载跑 Spectre 直流扫描和电流阶跃，对比前仿与完整 RC 后仿 |

## 一次性站点配置

实测环境为 Linux、Python 3.6.8、Virtuoso IC6.1.8 和一套 180 nm 工艺。建议使用受维护的 Python 3，运行脚本只依赖标准库。已有授权 shell 需能找到 `virtuoso`、`si`、`strmout`，物理验证用 `calibre`，前后仿用 `spectre`。主机必须支持独立无图形会话和 `hiExportImage`。本路径不依赖共享 daemon。已有 CIW 桥接可用来确定当前选择，仍按[共享会话约束](native.md)操作。

在 EDA 主机把[适配表示例](../assets/mirror-kit.json.example)复制到私有路径。由维护者使用目标 PDK 核对以下信息，任何未知项都不能用另一工艺的数字代填。可复用同一站点的现有表。

- `tech` 为绑定技术库兼器件库，`device` 和 `model` 为获准的原生 NMOS 及模型名。支持普通标识符、保存的 `schematic`、四端 D/G/S/B、直接数值尺寸、`fw=w`、`fingers=m=1`，同一栅网、参考管栅漏相连，两管源体接同一返回网。要求原生 CDF、symbol、auCdl、可编辑 layout 及适配的 formInitProc 和回调。支持的 PCell 具有 Top 栅接触、Integrated 左体接触、单矩形 M1 落点，允许 R0/MY。不同接口必须先扩展并验证适配器。
- `map` 为流片层表绝对路径或相对器件库目录的路径。`isolation` 为决定面对面间距的注入层，程序取原生最小间距、站点补充下限 `min_isolation_um`、预留通道 `gap_um` 的最大值。站点网格 `grid_um` 必须兼容制造网格与 DBU。护环 `guard` 中填有源区、体接触注入和接触孔的层名，设置有源环宽、金属宽、注入外扩、方孔边长、孔中心距下限及内边净距，长度均为 µm。核对工艺允许衬底接地的单环。原生子器件内部不会被手工圆整。
- `RUNSETS` 指向已验证的本地参考目录，至少含 `source/si.env`。物理验证需 `run.drc` 和 `run.lvs`，顶层名一致，使用 `TOP.gds` 和 `source/TOP.src.net`。从模板读取顶层与报告路径，只替换任务输入输出参数。模板需自包含或以绝对路径引用工艺文件。使用可信的本地配置。
- 可选 `PEX_RUN` 含已验证的 `run.pex`、`device_options.lvs`、`hcell_list`、`xcell_list`，使用同一顶层、同目录 CDL、`pex.lvs.report` 和 Spectre `TOP.pex.netlist` 三文件输出。没有该阶段就省略 `--pex`。本版只解析已验证的平坦 xRC 命名和端序。
- `chip_context` 默认空。只可填写已经按规则文本确认需在芯片环境核查的规则名，例如按全片面积计算的密度。此列表只允许继续做带缺口的诊断，不能使结果变为通过。其他 DRC 结果、端序不明、LVS 不符时停止。没有通用 DRC 自动修复。
- 若要运行诊断测试，额外声明 `models` 模型库地址和 `bench` 对象，其字段为正数 `uA`、至少三个递增正电压组成的 `volts`、已验证的 `corners` 模型 section 列表及摄氏 `temperature`。可用 `spectre` 指定程序绝对路径。在加载工程环境后执行下面的初始化。站点配置、PDK、设计数据和报告全部放在仓库外。

```sh
python3 scripts/mirror.py --cdslib CDS_LIB setup --kit PRIVATE_KIT --runsets RUNSETS --pex PEX_RUN
python3 scripts/mirror.py --work RUNS doctor
```

配置默认写入 `~/.config/virtuoso-layout/mirror.json`，可用 `VIRTUOSO_MIRROR_SITE` 或 `--site` 选取。初始化拒绝覆盖，规则模板变化后重新核对再建立新配置。故障排查时查本轮 `result.json` 的 `error`、`review`、`bindings` 和日志。勿公开路径、连接或网表。

## 读结果

- `completed` 只表示指定阶段执行完毕。DRC 总数与分项见 `drc.json`。LVS、ERC、天线、提取警告和整片要求逐项列明。未独立签核一律标为**未验收**。
- `parasitics.json` 按提取端序把每个物理端子映射到外部网，用单位电流解电阻网络。区分提取参考点与有限阻抗地网，耦合按网对只计一次。
- `measurements.json` 给出输出电流及相对参考电流的有符号误差。前仿使用经 CDL 核对的连接与 OA 的模型几何生成诊断网表，后仿只对提取副本的模型名恢复大小写。将输出钳位在电压列表的中间点，参考电流于 10–10.1 ns 从一半升至全值，记录至 100 ns。建立时间从阶跃结束计至最后一次越出本版 DC 终值 ±1% 后的首个采样点。该窗口是诊断定义，不能推出系统负载下的性能。
- 新站点先跑 `demo`，再用 `demo --swap --width 2.4 --length 0.6` 验证改名和尺寸响应（示例数值先核实合法性）。用 `build` 读取已有示例时指定它的 `cds.lib`。检查前后源文件哈希相同、旧候选受保护、新文件可重开。对导出的副本检查开短路、非法间距和逐层重跑差异。故障样例不得写入用户库。
