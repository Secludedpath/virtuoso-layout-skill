# CM-001 · NMOS 电流镜

对照 1∶1∶2 的器件比例、分指、边缘 dummy 和参考支路。 **SKY130 · v001 · 几何已回读，电气未验收。**

[打开 GDS](geometry/NMIRROR3.gds) · [mirror3.cdl](source/mirror3.cdl) · [来源与哈希](manifest.json)

![NMOS 电流镜的分层投影](preview/full.svg)

[全图](preview/full.svg) · [器件层](preview/devices.svg) · [互连层](preview/routing.svg) · [局部放大](preview/detail.svg) · [逐层数据](geometry/summary.json)

切到器件层，读出 D 3 3 1 1 2 2 3 3 D。比较三组栅指的几何中心。 白色虚线和圆点指向原始文字位置，图中引线不属于掩模。局部范围为 (1.85, -0.35) 至 (6.2, 4.12) µm。

> **使用限制**　XM3 分置两端。XM1 和 XM2 的中心相差 1.56 µm，不能把三组都叫作共质心。

### 从原始电路到十根栅

[设计 CDL](source/mirror3.cdl) 中 XM1 栅漏同接 IREF，XM2、XM3 分别输出 OUT1、OUT2。三支共栅，源和体均接 VSS。三支 W 分别为 4、4、8 µm，L 均为 0.5 µm，按 2、2、4 指拆分。比例指几何设计目标，实际电流还取决于偏置、输出电压和失配。

[器件图](preview/devices.svg) 中 D 表示 dummy，数字对应上游排列记录中的 XM 编号。最外两指在 [LVS 参考 CDL](source/NMIRROR3_lvs.cdl) 中四端接 VSS。原始 CDL 只有三个功能管，若忽略额外器件，会得到错误的比对预期。

| 分组 | GDS 中各栅中心 x，单位 µm | 均值 x |
|---|---|---|
| XM1 · 参考 | 2.855、3.635 | 3.245 |
| XM2 · 1 倍输出 | 4.415、5.195 | 4.805 |
| XM3 · 2 倍输出 | 1.295、2.075、5.975、6.755 | 4.025 |

数字分组取自上游生成记录，坐标来自 poly 与有源区交叠。XM3 的中心与八根有效栅的总中心重合。XM1 与 XM2 分居两侧，对线性梯度仍有风险。高精度项目要比较等单元交叉排列或更细拆分，核算代价。

### 先定引脚，再比较回流

[布线图](preview/routing.svg) 左侧 IREF、OUT1 和 OUT2 都在 M2，VSS 在 M1。看 IREF 的栅漏汇接、两支输出长度、源端到回流轨的路径以及接触孔数量。GDS 有 19 个 V1 原始孔图形，生成器摘要的 8 是路由统计量。两个口径不能混用。

### 如何核对证据

对照 [Magic 提取网表](source/NMIRROR3_lvs.spice) 的十个单指实例和 [Netgen 报告](evidence/NMIRROR3_lvs.rpt) 中合并后的 4 对 4。Netgen 记录了 primitive placeholder / black box 警告，须连同器件映射复核。没有用静态图推算电流误差。只做两管镜时先保留参考和一支输出的关系，按目标 PDK 重排，不能直接切掉两端。

![NMOS 电流镜的局部接线](preview/detail.svg)

## 这份 GDS 的几何记录

顶层 `NMIRROR3`，外接框 12.74 × 5.35 µm，数据库单位 0.001 µm，实际绘图金属层 M1 / M2。端口集合为 IREF、OUT1、OUT2、VSS。实例化顺序以源网表为准。所有坐标均在原始 GDS 坐标系中。

| 层 | GDS 层号 / 类型 | 原始多边形数 | 同层合并面积 µm² |
|---|---|---:|---:|
| LI | 67/20 | 17 | 10.59440 |
| M1 | 68/20 | 37 | 16.11520 |
| V1 | 68/44 | 19 | 0.42750 |
| M2 | 69/20 | 33 | 13.32040 |

原始数按层级展开统计，面积按同层并集计算。过孔层单列。图层映射见[工艺层表](https://github.com/fossi-foundation/skywater-pdk/blob/e8fc249dc5d0a56a0cac5f04ecf618b2f634e9a7/docs/rules/gds_layers.csv)。预览省略部分非布线层与标记。文字落在导体上不能证明器件或网络连通。

## 证据与来源

**上游记录**　上游 Magic 报告 0 项，Netgen 报告唯一匹配。比对参考含两只 dummy，报告也列出器件占位提示。

[版图生成器](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/02_current_mirror.py) · [排列与验证摘要](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/results.json) · [Magic DRC 日志](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/NMIRROR3_drc.log)

**本地检查**　逐文件校核上游 Git blob 与 SHA-256，用 KLayout 回读唯一顶层、层级、端口文字和几何。未运行晶圆厂 DRC、LVS、PEX、仿真或独立签核。

[naveenrnq/inside-silicon-analog-layout · da491d05f13d](https://github.com/naveenrnq/inside-silicon-analog-layout/commit/da491d05f13d38f0354a5159cfef712bd63fc389) · [Apache-2.0 原文](source/LICENSE)。下表文件按原字节收录。预览和几何摘要由本库从该 GDS 另行生成，沿用对应上游许可，未改动版图。原仓库的代码和测试环境只提供固定链接。

| 本地文件 | 上游固定版本 |
|---|---|
| [NMIRROR3.gds](geometry/NMIRROR3.gds) | [flows/out/02_current_mirror/NMIRROR3.gds](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/NMIRROR3.gds) |
| [mirror3.cdl](source/mirror3.cdl) | [flows/mirror3.cdl](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/mirror3.cdl) |
| [NMIRROR3_lvs.cdl](source/NMIRROR3_lvs.cdl) | [flows/out/02_current_mirror/NMIRROR3_lvs.cdl](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/NMIRROR3_lvs.cdl) |
| [NMIRROR3_lvs.spice](source/NMIRROR3_lvs.spice) | [flows/out/02_current_mirror/NMIRROR3_lvs.spice](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/NMIRROR3_lvs.spice) |
| [NMIRROR3_lvs.rpt](evidence/NMIRROR3_lvs.rpt) | [flows/out/02_current_mirror/NMIRROR3_lvs.rpt](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/flows/out/02_current_mirror/NMIRROR3_lvs.rpt) |
| [NOTICE](source/NOTICE) | [NOTICE](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/NOTICE) |
| [LICENSE](source/LICENSE) | [LICENSE](https://github.com/naveenrnq/inside-silicon-analog-layout/blob/da491d05f13d38f0354a5159cfef712bd63fc389/LICENSE) |
