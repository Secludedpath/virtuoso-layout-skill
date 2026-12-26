# 开源模拟版图案例

第一次看版图，建议先做反相器，再读电流镜和五管 OTA，最后对比 StrongARM 的核心与保持级。解压后双击 [index.html](index.html) 即可离线看图，无需 Cadence、PDK 或本地服务器。在线阅读可以直接打开下表中的案例说明。

**如何选用**　先看用户指定的本地版图模板。下列开源案例只借鉴索引中列出的具体内容。SA-001 仅供核对电路连接和时序，不用于器件摆位、布线或版图风格示范。SA-002 适合学习如何用提取数据发现不对称，不能照搬它的高层通道。

| 说明与原始文件 | 工艺 | 用这份图解决的问题 | 证据边界 |
|---|---|---|---|
| [INV-001 · CMOS 反相器](cases/INV-001_sky130_fd_sc_hd__inv_1/v001/README.md) | SKY130 | 为什么 Y 标了两次，实际只有一个输出？ | 标准单元 GDS、LEF、CDL 和 SPICE。未附签核报告 |
| [CM-001 · 1∶1∶2 电流镜](cases/CM-001_NMIRROR3/v001/README.md) | SKY130 | 两端加了 dummy，三组栅的中心就相同吗？ | 有上游 DRC、LVS 记录。按含 dummy 的参考比较 |
| [OTA-001 · 五管 OTA](cases/OTA-001_sky130_leo_ip__ota5t/v001/README.md) | SKY130 | 为什么实际原理图有九只管，差分输入最终经过哪些层？ | 上游 CACE 报告与本次外接框尺寸不同 |
| [SA-001 · 只查 StrongARM 拓扑](cases/SA-001_strongarm/v001/README.md) | GF180MCU-D | 哪四只管负责复位，交叉反馈怎样建立？ | 有器件级提取，缺同版 DRC 通过证据。排除摆位与布线模仿 |
| [SA-002 · StrongARM、缓冲与保持级](cases/SA-002_comparator/v001/README.md) | SKY130 | 两条线看起来整齐，为什么时钟耦合仍相差约 2.96 fF？ | 有 Netgen 与提取电容，缺完整线阻和有效 MC 样本 |

### 从一个例子开始

![电流镜按原始几何展开的器件层](cases/CM-001_NMIRROR3/v001/preview/devices.svg)

从左往右数十根栅指。D 为 dummy，1 是参考支路，2 和 3 是输出支路。切到[互连层](cases/CM-001_NMIRROR3/v001/preview/routing.svg)，从 IREF 开始找栅漏短接，再核对[提取网表](cases/CM-001_NMIRROR3/v001/source/NMIRROR3_lvs.spice)。最后比较各支路的栅指中心、源端回流与漏端接入。只画两管镜时，把这个例子当作分指练习，按实际电路重排。

### 图该怎么读

- 全图按原始比例叠加选定工艺层。器件图保留有源区、多晶硅、阱与相关接触。互连图突出局部互连、金属与切孔。局部图对应案例标出的原始坐标窗口。圆点和细虚线是文字引线。
- LI 表示局部互连，M1–M4 表示金属层，V1–V3 表示相邻金属间的孔，图例 cuts 合并显示接触孔和通孔。各图可见层不同。准确层号以每例 `geometry/summary.json` 和工艺层表为准。
- 用 KLayout 打开 `geometry/*.gds` 可继续放大、展开层级和隐藏图层。预览没有画出全部工艺标记。外接框包含层边界及标签范围，不直接等于可拼接尺寸。DBU 是坐标单位，不代表制造网格。
- GDS 可用于几何对照。转到 Virtuoso 时新建独立参考库或只读查看。用目标工艺的 PCell、真实 pin 和层表重新实现。跨工艺不套尺寸，看到 M3/M4 也不自动放开高层金属。导入 GDS 不会恢复原电路的 PCell 参数、约束和原生连接。

### 给 Agent 的检索入口

[机器索引](index.json) 按模块、标签、工艺和版本检索。每例的 `manifest.json` 记录固定提交、Git blob、SHA-256、上游许可、局部窗口与证据范围。`source/` 存原理图或网表及许可，`geometry/` 存 GDS 和统计，`preview/` 存图。另有报告时放在 `evidence/`。上游代码和测试环境使用固定链接，未在本库执行。引用时写明编号、版本、具体区域、采用的做法与差异。

> 示例指令　先从 CM-001 v001 找出 XM1 与 XM2 的栅中心、接入和回流差异。对照我的原理图给出两种低层布线方案，列出需要从当前 PDK 和寄生提取中核实的条件。先不改图。

### 复核与收录

安装仓库根目录的 `requirements-gds.txt` 后，可在仓库根目录重算几何。脚本只读取 GDS，结果写到标准输出。两套层表只覆盖本批案例。

```sh
python examples/measure.py sky130 examples/cases/CM-001_NMIRROR3/v001/geometry/NMIRROR3.gds
python -m unittest discover -s tests -p "test_examples.py" -v
```

所有案例只标记为 `geometry_verified`。本地校验涵盖来源字节、几何读取、端口标注与部分网表数据，未重跑 DRC、LVS、PEX 或后仿。缺失项保留，不把某个文件名、另一版的通过记录或某一项数值当成流片结论。

筛选时还核对了 [IHP 教学版 CMP7345](https://github.com/KrzysztofHerman/IHP__CMP7345/tree/9a5e8bd68f07fadb1822278311632b47f0ea0fc5)。该提交的 [DRC 日志](https://github.com/KrzysztofHerman/IHP__CMP7345/blob/9a5e8bd68f07fadb1822278311632b47f0ea0fc5/CMP7345-main/verification/drc/drc_report.log) 记录通过，但 [LVS 日志](https://github.com/KrzysztofHerman/IHP__CMP7345/blob/9a5e8bd68f07fadb1822278311632b47f0ea0fc5/CMP7345-main/verification/lvs/CMP7345.log) 末尾报告网表不匹配，未收作范例。

新增案例先审查来源、许可、依赖和敏感信息。只允许清单列出的文件进入本目录，变更新建版本。每例保留原许可，电流镜另附 [NOTICE](cases/CM-001_NMIRROR3/v001/source/NOTICE)。各例预览和几何统计由对应 GDS 派生，随原案例许可分发。
