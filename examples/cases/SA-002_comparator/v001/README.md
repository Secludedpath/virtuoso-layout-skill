# SA-002 · StrongARM 与输出保持级

从镜像摆位一直检查到实际的时钟耦合差。 **SKY130 · v001 · 几何已回读，电气未验收。**

[打开 GDS](geometry/comparator.gds) · [comparator.spice](source/comparator.spice) · [来源与哈希](manifest.json)

![StrongARM 与输出保持级的分层投影](preview/full.svg)

[全图](preview/full.svg) · [器件层](preview/devices.svg) · [互连层](preview/routing.svg) · [局部放大](preview/detail.svg) · [逐层数据](geometry/summary.json)

先在中轴两侧找半尾管，再切到布线层观察来自左侧的 inp、clk、inn 三根平行线。 白色虚线和圆点指向原始文字位置，图中引线不属于掩模。局部范围为 (-0.4, 12.09) 至 (45.1, 24) µm。

> **使用限制**　上游提取网表中 inn 和 inp 对 clk 的直接耦合相差约 2.96 fF。规则的轨道仍会造成不对称。

### 先分清两对输出

[设计网表](source/comparator.spice) 的 M0a、M0b 是并联的两个半尾管。M1、M2 为输入对，M3–M6 形成再生对，M7–M10 完成预充。outn_l、outp_l 是动态节点，各经过一个反相器，再进入交叉 NOR 保持级。q、qb 是保持后的逻辑输出。只需锁存核心时，仍要按实际下一级负载重算输出环境。

[器件图](preview/devices.svg) 的中轴约在 x = 54.8 µm。两只尾管单元中心 x = 51.3、58.3 µm。输入器件靠内，缓冲和保持级分置外侧。先学它如何隔离两侧负载，再检查通道占用和端口方向。

### 用提取网表反查布线

[布线局部](preview/detail.svg) 中 inp、clk、inn 的 M4 标签 y 依次为 19.48、20.38、21.28 µm。三线从同一侧入场。沿 y 所在的连续 M4 图形，inp 的 x 覆盖 0–40.4 µm，inn 延伸到 69.8 µm。等间距无法保证等长或等耦合。

在 [上游电容提取网表](source/comparator_pex.spice) 顶层查以下器件。表中使用原始单位 fF，只比较相应节点间明确列出的电容。

| 与 clk 直接耦合的两侧 | 一侧 | 另一侧 | 绝对差 |
|---|---|---|---|
| 输入 | inp · C37 · 3.573400 | inn · C1 · 6.536807 | 2.963407 |
| 内部放电 | dp · C45 · 0.430597 | dn · C57 · 0.656382 | 0.225785 |
| 动态输出 | outn_l · C13 · 1.267801 | outp_l · C68 · 1.060167 | 0.207634 |

这些差值提示优先复核的位置。没有隔离变量，无法仅凭表格归因于某一段线或直接换算失调。先试对称进线、缩短平行段或重排时钟通道，随后检查每侧绝对 R、全邻域 C、回流与跨层代价。禁止直接把整排 M4 通道设为目标设计的默认用层。

### 核对覆盖范围

[布局提取](source/comparator.lay.spice) 与 [Netgen 报告](evidence/lvs.txt) 可对照，报告合并后双方均为 23 个器件、16 个网络，并出现基础器件 placeholder 提示。上游自述 DRC 为零，单独的 drc.txt 为空，不能单凭空文件判通过。[后仿摘要](evidence/comparator_summary_postlayout.txt) 的 MC 行为 n=0 和 nan，不能据此报告失调分布。提取网表中有 C 元件，未见独立 R 元件。

![StrongARM 与输出保持级的局部接线](preview/detail.svg)

## 这份 GDS 的几何记录

顶层 `comparator`，外接框 110.4 × 32.705 µm，数据库单位 0.001 µm，实际绘图金属层 M1 / M2 / M3 / M4。端口集合为 inp、inn、clk、q、qb、vdd、vss。实例化顺序以源网表为准。所有坐标均在原始 GDS 坐标系中。

| 层 | GDS 层号 / 类型 | 原始多边形数 | 同层合并面积 µm² |
|---|---|---:|---:|
| LI | 67/20 | 104 | 97.27280 |
| M1 | 68/20 | 250 | 179.29720 |
| V1 | 68/44 | 76 | 1.71000 |
| M2 | 69/20 | 74 | 76.52000 |
| V2 | 69/44 | 74 | 2.96000 |
| M3 | 70/20 | 74 | 307.90800 |
| V3 | 70/44 | 78 | 3.12000 |
| M4 | 71/20 | 176 | 510.96000 |

原始数按层级展开统计，面积按同层并集计算。过孔层单列。图层映射见[工艺层表](https://github.com/fossi-foundation/skywater-pdk/blob/e8fc249dc5d0a56a0cac5f04ecf618b2f634e9a7/docs/rules/gds_layers.csv)。预览省略部分非布线层与标记。文字落在导体上不能证明器件或网络连通。

## 证据与来源

**上游记录**　上游 Netgen 记录唯一匹配。有电容网表，缺完整线阻。上游 DRC 声明与空白输出分开记录，失调统计样本为 0。

[版图生成器](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator_layout.py) · [通道实现](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/rowcell.py) · [原生 Magic 顶层](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator/comparator.mag) · [项目验证说明](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/docs/verification.md) · [空白 DRC 输出](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator/drc.txt)

**本地检查**　逐文件校核上游 Git blob 与 SHA-256，用 KLayout 回读唯一顶层、层级、端口文字和几何。未运行晶圆厂 DRC、LVS、PEX、仿真或独立签核。

[SanskaarUndale21/sar10-cdac-sky130 · 88f57ad010ea](https://github.com/SanskaarUndale21/sar10-cdac-sky130/commit/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d) · [Apache-2.0 原文](source/LICENSE)。下表文件按原字节收录。预览和几何摘要由本库从该 GDS 另行生成，沿用对应上游许可，未改动版图。原仓库的代码和测试环境只提供固定链接。

| 本地文件 | 上游固定版本 |
|---|---|
| [comparator.gds](geometry/comparator.gds) | [layout/comparator/comparator.gds](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator/comparator.gds) |
| [comparator.spice](source/comparator.spice) | [spice/comparator.spice](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/spice/comparator.spice) |
| [comparator.lay.spice](source/comparator.lay.spice) | [layout/comparator/comparator.lay.spice](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator/comparator.lay.spice) |
| [comparator_pex.spice](source/comparator_pex.spice) | [layout/pex/comparator_pex.spice](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/pex/comparator_pex.spice) |
| [lvs.txt](evidence/lvs.txt) | [layout/comparator/lvs.txt](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/layout/comparator/lvs.txt) |
| [comparator_summary_postlayout.txt](evidence/comparator_summary_postlayout.txt) | [results/comparator/comparator_summary_postlayout.txt](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/results/comparator/comparator_summary_postlayout.txt) |
| [LICENSE](source/LICENSE) | [LICENSE](https://github.com/SanskaarUndale21/sar10-cdac-sky130/blob/88f57ad010ea1d8a1f4e9dab260b0e2f4c73910d/LICENSE) |
