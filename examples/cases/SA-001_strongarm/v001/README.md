# SA-001 · StrongARM 独立核心

沿 11 管动态锁存器追踪复位、差分放电和正反馈。 **GF180MCU-D · v001 · 几何已回读，电气未验收。**

[打开 GDS](geometry/strongarm_LVS_CLEAN_2026-07-10_10h44m1783694640.gds) · [strongarm.sch](source/strongarm.sch) · [strongarm.spice](source/strongarm.spice) · [来源与哈希](manifest.json)

![StrongARM 独立核心的分层投影](preview/full.svg)

[全图](preview/full.svg) · [器件层](preview/devices.svg) · [互连层](preview/routing.svg) · [局部放大](preview/detail.svg) · [逐层数据](geometry/summary.json)

从底部尾开关向上走，依次找到输入对、再生对与四只预充电管。观察 CK 的长路径。 白色虚线和圆点指向原始文字位置，图中引线不属于掩模。局部范围为 (-16.7, -11.2) 至 (19, 13.75) µm。

> **使用限制**　这是上游明确对应器件级提取的快照。DRC 修复另存为不同 GDS，两份结果不能合并。

### 先辨认哪份文件可用

本例选择上游工作记录中 2026-07-19 重新提取时点名的 GDS，并保留完整文件名。原仓库另有 DRC 修复快照和曾经短接 VOUT2、VSS 的旧提取结果。这里只配 [指定快照的器件网表](source/strongarm_extracted_clean.spice)。文件名中的 CLEAN 描述上游用途，不能替代当前签核。

### 用电路相位读图

对照 [Xschem](source/strongarm.sch) 和 [原理图 SPICE](source/strongarm.spice) 的编号。提取网表重编号，按端口和模型核对。

1. CK 为低时，M3–M6 预充输出 VOUT1、VOUT2 以及内部节点 net3、net1。M11 关断。图上方的 PMOS 有两只参与再生，不能把整排都算作预充开关。
2. CK 为高时，M11 导通。M10 接 VIN1，M8 接 VIN2，两者共用 net2。沿[输入与再生局部](preview/detail.svg)检查差分放电支路。
3. M1、M9 与 M2、M7 形成交叉正反馈。两路动态输出直接引出，外部缓冲及负载会改变判决速度和回踢。比较完整锁存输出时另看 SA-002。

### 哪些地方要重做

GF180MCU-D 这份图只用 M1、M2。VIN1、VIN2 的 M1 标注 y 分别为 −6.03、−5.75 µm，底部尾开关和上部器件没有全部落在理想镜像位置。CK 从左边沿外侧长距离绕行。这里用它训练找对端点和分辨相位，避免将松散摆位与绕线直接作为美观或低失调标准。

重新布局先定中轴和匹配负载，压短内部高阻节点，检查两路至尾管的 R、交叉耦合、CK 到输入的注入及复位余量。保持输入对的局部环境一致，再比较回踢、失调与最慢判决时间。器件网表不能代替分布式 RC。

![StrongARM 独立核心的局部接线](preview/detail.svg)

## 这份 GDS 的几何记录

顶层 `strongarm`，外接框 83.25 × 49.63 µm，数据库单位 0.005 µm，实际绘图金属层 M1 / M2。端口集合为 VDD、CK、VOUT2、VOUT1、VIN1、VIN2、VSS。实例化顺序以源网表为准。所有坐标均在原始 GDS 坐标系中。

| 层 | GDS 层号 / 类型 | 原始多边形数 | 同层合并面积 µm² |
|---|---|---:|---:|
| M1 | 34/0 | 64 | 626.83110 |
| V1 | 35/0 | 29 | 1.86640 |
| M2 | 36/0 | 26 | 51.24950 |

原始数按层级展开统计，面积按同层并集计算。过孔层单列。图层映射见[工艺层表](https://github.com/fossi-foundation/gf180mcu-pdk/blob/25ed9c64b64b8e1b93cc4d2d5cade4cd82383a9a/docs/physical_verification/design_manual/tables_clear/06_Drawn_layer10.csv)。预览省略部分非布线层与标记。文字落在导体上不能证明器件或网络连通。

## 证据与来源

**上游记录**　上游记录该快照 LVS 匹配。配套器件网表没有线阻线容。未核实同一 GDS 的 DRC 通过记录。

[设计者复提记录](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/comparator/WORKLOG.md) · [完整项目说明](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/README.md)

**本地检查**　逐文件校核上游 Git blob 与 SHA-256，用 KLayout 回读唯一顶层、层级、端口文字和几何。未运行晶圆厂 DRC、LVS、PEX、仿真或独立签核。

[brubru6707/hungry-chippos-chipathon-2026 · db5886bf1980](https://github.com/brubru6707/hungry-chippos-chipathon-2026/commit/db5886bf19809222c2535e2699d8d8371280fdb7) · [MIT 原文](source/LICENSE)。下表文件按原字节收录。预览和几何摘要由本库从该 GDS 另行生成，沿用对应上游许可，未改动版图。原仓库的代码和测试环境只提供固定链接。

| 本地文件 | 上游固定版本 |
|---|---|
| [strongarm_LVS_CLEAN_2026-07-10_10h44m1783694640.gds](geometry/strongarm_LVS_CLEAN_2026-07-10_10h44m1783694640.gds) | [comparator/layout/backups/strongarm_LVS_CLEAN_2026-07-10_10h44m1783694640.gds](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/comparator/layout/backups/strongarm_LVS_CLEAN_2026-07-10_10h44m1783694640.gds) |
| [strongarm.sch](source/strongarm.sch) | [comparator/schematic/strongarm.sch](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/comparator/schematic/strongarm.sch) |
| [strongarm.spice](source/strongarm.spice) | [comparator/schematic/strongarm.spice](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/comparator/schematic/strongarm.spice) |
| [strongarm_extracted_clean.spice](source/strongarm_extracted_clean.spice) | [comparator/layout/strongarm_extracted_clean.spice](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/comparator/layout/strongarm_extracted_clean.spice) |
| [LICENSE](source/LICENSE) | [LICENSE](https://github.com/brubru6707/hungry-chippos-chipathon-2026/blob/db5886bf19809222c2535e2699d8d8371280fdb7/LICENSE) |
