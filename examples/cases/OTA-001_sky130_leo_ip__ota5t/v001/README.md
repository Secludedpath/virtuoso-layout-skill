# OTA-001 · 五管 OTA

分开看输入对、镜像负载、尾管和额外偏置器件。 **SKY130 · v001 · 几何已回读，电气未验收。**

[打开 GDS](geometry/sky130_leo_ip__ota5t.gds) · [sky130_leo_ip__ota5t.sch](source/sky130_leo_ip__ota5t.sch) · [来源与哈希](manifest.json)

![五管 OTA的分层投影](preview/full.svg)

[全图](preview/full.svg) · [器件层](preview/devices.svg) · [互连层](preview/routing.svg) · [局部放大](preview/detail.svg) · [逐层数据](geometry/summary.json)

在中部找到 Vp 和 Vn 的 M3 引出。比较最后几微米内的转接和邻近导体。 白色虚线和圆点指向原始文字位置，图中引线不属于掩模。局部范围为 (-3.77, -4.2) 至 (6.36, 1.9) µm。

> **使用限制**　五管指放大核心。原理图还有 M6 偏置管和 M7–M9 三只辅助管，合计九个 MOS 实例。

### 五管核心与实际交付电路

打开 [Xschem 原理图](source/sky130_leo_ip__ota5t.sch) 和 [符号](source/sky130_leo_ip__ota5t.sym)。M4、M3 的栅分别接 Vp、Vn。M2 栅漏短接，与 M1 组成 PMOS 镜像负载。M5 为尾管，Vout 在 M1 与 M3 的公共节点。本页器件编号 M1、M2 与图例中的金属层名须按上下文区分。

偏置输入是电流 Ib。M6 二极管连接并驱动 M5。M7、M8、M9 的栅分别绑电源或地，但漏端仍连 Vout 或公共源节点 node。器件关断仍可引入寄生。原理图有 9 个实例，版图中观察到 24 处有源区与栅交叠，两者计数单位不同。

### 按原坐标读四排

| 区域 | 有源区 y 范围，单位 µm | 检查重点 |
|---|---|---|
| 上排 | 12.60 到 13.60 | PMOS 镜像的栅漏汇接与右侧 Vout 引出 |
| 中间两排 | 1.10 到 6.10、−8.60 到 −3.60 | 输入对的方向、共源节点、护环距离和两端的邻近导体 |
| 底排 | −15.92 到 −14.92 | Ib、尾部偏置和 VSS 回流 |

层级里有三组 guard_ring_gen 实例。[局部图](preview/detail.svg) 直接比较 Vp、Vn 的 M3 着陆点与过孔，尤其检查两侧最后 2–5 µm。Vp、Vn、Ib、Vout 文字位于 M3，VDD、VSS 位于 M4。M4 还存在内部图形，不能仅凭电源文字就把所有 M4 判成供电。目标设计应先排出低层方案，每项升层单独给出端口、阻抗或耦合依据。

### 报告的适用范围

上游 CACE 表列举 Magic、KLayout、Netgen 的通过结果，另有 RCX 增益、带宽和相位裕量。表中面积工具给出 11.260 × 18.350 µm，本次 GDS 的全图外接框是 17.000 × 32.170 µm。另有两个空几何单元定义 nfet$4 和 vias_gen$22。两者未贡献图形，保留原文件，不能按名称推断缺失器件。缺少一致的边界定义及输入哈希，只将报告作为验证方法参考。迁移后分别量化输入失配、输出负载、尾节点耦合及偏置源有限阻抗，再用目标负载做后仿。

![五管 OTA的局部接线](preview/detail.svg)

## 这份 GDS 的几何记录

顶层 `sky130_leo_ip__ota5t`，外接框 17 × 32.17 µm，数据库单位 0.001 µm，实际绘图金属层 M1 / M2 / M3 / M4。端口集合为 Vp、Vn、Vout、Ib、VDD、VSS。实例化顺序以源网表为准。所有坐标均在原始 GDS 坐标系中。

| 层 | GDS 层号 / 类型 | 原始多边形数 | 同层合并面积 µm² |
|---|---|---:|---:|
| LI | 67/20 | 55 | 69.52440 |
| M1 | 68/20 | 126 | 98.33065 |
| V1 | 68/44 | 256 | 5.76000 |
| M2 | 69/20 | 57 | 60.33270 |
| V2 | 69/44 | 180 | 7.20000 |
| M3 | 70/20 | 55 | 57.76410 |
| V3 | 70/44 | 149 | 5.96000 |
| M4 | 71/20 | 40 | 89.56040 |

原始数按层级展开统计，面积按同层并集计算。过孔层单列。图层映射见[工艺层表](https://github.com/fossi-foundation/skywater-pdk/blob/e8fc249dc5d0a56a0cac5f04ecf618b2f634e9a7/docs/rules/gds_layers.csv)。预览省略部分非布线层与标记。文字落在导体上不能证明器件或网络连通。

## 证据与来源

**上游记录**　上游有 CACE 物理检查和 RCX 结果。报告尺寸与当前 GDS 全图外接框不同，尚未建立同一输入的证据。

[CACE 版图结果](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/docs/sky130_leo_ip__ota5t_layout.md) · [RCX 结果](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/docs/sky130_leo_ip__ota5t_rcx.md) · [测试配置](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/cace/sky130_leo_ip__ota5t.yaml) · [原理图预览](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/docs/sky130_leo_ip__ota5t_schematic.svg)

**本地检查**　逐文件校核上游 Git blob 与 SHA-256，用 KLayout 回读唯一顶层、层级、端口文字和几何。未运行晶圆厂 DRC、LVS、PEX、仿真或独立签核。

[mole99/sky130_leo_ip__ota5t · 7c2cd7a68db5](https://github.com/mole99/sky130_leo_ip__ota5t/commit/7c2cd7a68db53ce5ba928d368c51bcd770df820c) · [Apache-2.0 原文](source/LICENSE)。下表文件按原字节收录。预览和几何摘要由本库从该 GDS 另行生成，沿用对应上游许可，未改动版图。原仓库的代码和测试环境只提供固定链接。

| 本地文件 | 上游固定版本 |
|---|---|
| [sky130_leo_ip__ota5t.gds](geometry/sky130_leo_ip__ota5t.gds) | [gds/sky130_leo_ip__ota5t.gds](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/gds/sky130_leo_ip__ota5t.gds) |
| [sky130_leo_ip__ota5t.sch](source/sky130_leo_ip__ota5t.sch) | [xschem/sky130_leo_ip__ota5t.sch](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/xschem/sky130_leo_ip__ota5t.sch) |
| [sky130_leo_ip__ota5t.sym](source/sky130_leo_ip__ota5t.sym) | [xschem/sky130_leo_ip__ota5t.sym](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/xschem/sky130_leo_ip__ota5t.sym) |
| [LICENSE](source/LICENSE) | [LICENSE](https://github.com/mole99/sky130_leo_ip__ota5t/blob/7c2cd7a68db53ce5ba928d368c51bcd770df820c/LICENSE) |
