# INV-001 · CMOS 反相器

用一根栅和一条局部互连读懂输入、输出与供电。 **SKY130 · v001 · 几何已回读，电气未验收。**

[打开 GDS](geometry/sky130_fd_sc_hd__inv_1.gds) · [sky130_fd_sc_hd__inv_1.spice](source/sky130_fd_sc_hd__inv_1.spice) · [sky130_fd_sc_hd__inv_1.cdl](source/sky130_fd_sc_hd__inv_1.cdl) · [来源与哈希](manifest.json)

![CMOS 反相器的分层投影](preview/full.svg)

[全图](preview/full.svg) · [器件层](preview/devices.svg) · [互连层](preview/routing.svg) · [局部放大](preview/detail.svg) · [逐层数据](geometry/summary.json)

分别点 A 和两处 Y，沿 LI 看输出怎样从上下两排汇到同一条导体。 白色虚线和圆点指向原始文字位置，图中引线不属于掩模。局部范围为 (0.06, 0.72) 至 (1.3, 1.96) µm。

> **使用限制**　两处 Y 属于一个逻辑输出。体端文字与供电文字重合，仍须单独核实阱和衬底接入。

### 先沿着 A 走一遍

1. [CDL](source/sky130_fd_sc_hd__inv_1.cdl) 里两管共栅 A，PMOS 用 HVT 型号，NMOS 用常规型号。两管的另一公共端是 Y。先确认模型和四端连接，再读摆位。
2. [器件图](preview/devices.svg) 里一根竖直 poly 跨越两块有源区。上方是 N 阱内的 PMOS，下方是 NMOS。栅在中间向左引出，避开右侧输出。
3. [接线局部](preview/detail.svg) 里 A 的 LI 文字中心是 (0.445, 1.190)。Y 的两个 LI 文字中心同在 x = 0.905，y 分别为 1.190、1.530。右侧 LI 连成一体。M1 只见顶底两条轨，单元内部没有 M2 走线。

### 读懂两种边界

[LEF](source/sky130_fd_sc_hd__inv_1.lef) 的放置尺寸为 1.38 × 2.72 µm，与 81/4 标识框相符，图中用白色虚框表示。计入阱与电源轨后，GDS 全图外接框更大。拼接时先问工艺库采用哪种边界。

[SPICE](source/sky130_fd_sc_hd__inv_1.spice) 有独立的 VNB 和 VPB。图中 VNB 与 VGND、VPB 与 VPWR 的文字投影各自重合，层和含义不同。本单元没有单独的 tap 绘图，需检查外围 tap 和父级供电。不要从 LEF 的四个可见 pin 推断体端已经接好。

### 迁移练习

用目标工艺的真实 PCell 试排共栅和两段独立栅两个方案。比较 A 的栅接入、Y 的寄生负载、两条供电轨的接入及 abutment 规则。目标工艺没有 LI 时，重新规划接触和 M1，不能把 LI 直接当成目标 M1。

![CMOS 反相器的局部接线](preview/detail.svg)

## 这份 GDS 的几何记录

顶层 `sky130_fd_sc_hd__inv_1`，外接框 1.76 × 3.2 µm，数据库单位 0.001 µm，实际绘图金属层 M1。端口集合为 A、Y、VPWR、VGND、VPB、VNB。实例化顺序以源网表为准。所有坐标均在原始 GDS 坐标系中。

| 层 | GDS 层号 / 类型 | 原始多边形数 | 同层合并面积 µm² |
|---|---|---:|---:|
| LI | 67/20 | 6 | 1.64570 |
| M1 | 68/20 | 2 | 1.32480 |

原始数按层级展开统计，面积按同层并集计算。过孔层单列。图层映射见[工艺层表](https://github.com/fossi-foundation/skywater-pdk/blob/e8fc249dc5d0a56a0cac5f04ecf618b2f634e9a7/docs/rules/gds_layers.csv)。预览省略部分非布线层与标记。文字落在导体上不能证明器件或网络连通。

## 证据与来源

**上游记录**　标准单元发布数据。未附此快照的 DRC、LVS 或寄生提取报告。



**本地检查**　逐文件校核上游 Git blob 与 SHA-256，用 KLayout 回读唯一顶层、层级、端口文字和几何。未运行晶圆厂 DRC、LVS、PEX、仿真或独立签核。

[google/skywater-pdk-libs-sky130_fd_sc_hd · ac7fb61f06e6](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/commit/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1) · [Apache-2.0 原文](source/LICENSE)。下表文件按原字节收录。预览和几何摘要由本库从该 GDS 另行生成，沿用对应上游许可，未改动版图。原仓库的代码和测试环境只提供固定链接。

| 本地文件 | 上游固定版本 |
|---|---|
| [sky130_fd_sc_hd__inv_1.gds](geometry/sky130_fd_sc_hd__inv_1.gds) | [cells/inv/sky130_fd_sc_hd__inv_1.gds](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/blob/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1/cells/inv/sky130_fd_sc_hd__inv_1.gds) |
| [sky130_fd_sc_hd__inv_1.spice](source/sky130_fd_sc_hd__inv_1.spice) | [cells/inv/sky130_fd_sc_hd__inv_1.spice](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/blob/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1/cells/inv/sky130_fd_sc_hd__inv_1.spice) |
| [sky130_fd_sc_hd__inv_1.cdl](source/sky130_fd_sc_hd__inv_1.cdl) | [cells/inv/sky130_fd_sc_hd__inv_1.cdl](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/blob/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1/cells/inv/sky130_fd_sc_hd__inv_1.cdl) |
| [sky130_fd_sc_hd__inv_1.lef](source/sky130_fd_sc_hd__inv_1.lef) | [cells/inv/sky130_fd_sc_hd__inv_1.lef](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/blob/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1/cells/inv/sky130_fd_sc_hd__inv_1.lef) |
| [LICENSE](source/LICENSE) | [LICENSE](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd/blob/ac7fb61f06e6470b94e8afdf7c25268f62fbd7b1/LICENSE) |
