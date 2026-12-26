# 原生操作手册

## 会话与目标

仅在任务需要原生环境时连接。从目标工程查已授权的 CLI、库定义、任务配置、PDK 与安装文档。以下 Bridge 示例仅适用于当前环境已提供这些接口的情况。其他接入方式沿用相同的身份、回执、保存与锁检查。

```powershell
# 在已激活的桥接环境中运行。$cfg 与 $guiPid 来自本轮核实的配置与 GUI。
$cli = (Get-Command virtuoso-bridge -CommandType Application -ErrorAction Stop).Source
& $cli --help
& $cli status --env $cfg
# SSH/X11 模式下，用当前远端 GUI 的实际 PID
& $cli inspect-dialogs --env $cfg --pid $guiPid --json
& $cli doc-info --env $cfg
& $cli skill-find dbOpenCellViewByType --env $cfg
```

- 如有配套桥接文档，先看桥接 `skills/virtuoso/references/` 下的 `connection.md`、`shared-ciw-dialogs.md`、`local-docs.md`，按任务追加 `layout-python-api.md`、`layout-skill-api.md`、`cellview-on-disk-layout.md`、`batch-netlist-si.md`。用实际安装文档核实函数和本地 Python 签名。配置放在子命令之后。保留认证，不打印环境内容。
- 先以带外方式核对主机、用户、项目目录、GUI PID、DISPLAY、CIW、daemon 与隧道归属，查存储和运行任务。只有隧道断且原 daemon 已核实时，通过同一配置的 `start --env` 恢复隧道。不要照提示重复 load，不占用别的隧道。blocked 或 indeterminate 时停止新的 CIW 请求。clear 也需确认没有其他写入或忙碌。
- 连接后核对 `getVersion(t)`、实际 `ddGetObj(lib)~>readPath`、技术库、视图类型、当前打开窗口、已修改状态和已有锁。库名相同可能对应另一目录。磁盘、驻留 master 或 GUI 画面不一致时，独立只读核实保存版与实际子视图，保留手改，不自动刷新或覆盖。共享 CIW 不执行 exit、全局 purge、清空选择或全库重载。

已核实空闲且版本支持可恢复请求的远程示例。用新进程，参数传入经核对的配置路径。若旧版不支持 guard 则先人工协调，不自动降级重放。

```python
import sys
from virtuoso_bridge import VirtuosoClient
from virtuoso_bridge.env import set_runtime_env_file, load_vb_env

set_runtime_env_file(sys.argv[1])
load_vb_env()
client = VirtuosoClient.from_env(timeout=100, log_to_ciw=False)
try:
    client.dialogs.enable_guard(protect_inflight=True, timeout=15)
    r = client.execute_skill("list(1+2 getVersion(t))", timeout=30)
    meta = r.metadata or {}
    print(r.status, meta.get("outcome"), meta.get("request_sent"))
    if meta.get("request_handle"):
        print("request_handle", meta["request_handle"])  # 留在任务私有记录
    print(r.output)  # 仅限本地只读探针
    # 先确认状态成功及返回值、目标和可写范围，才在本 client 上继续
finally:
    client.close()
```

认证拒绝且 `request_sent=False`、`not_started` 才按未发送处理。超时、断线、未获确认及 `running/unknown` 均保留原 handle、时间、history 和回执。优先在原 client 上用 `client.requests.receipt(handle, timeout=10)` 查询原请求。CIW 阻塞时不重建会发 SKILL 探针的普通 client。只用同 daemon 的认证回执接口或带外核实，未查清前不重提、不关闭未知弹窗、不重启。关闭 Python client 不会取消请求。回执 completed 后还要核对原始返回、实际保存版和输出。

## 独立批处理

只要任务允许批处理且仅依赖保存版，可在核实过的项目下为每轮建独立 `verify/任务/轮次/`，用本轮 cds.lib 显式引用项目定义并验证每个库的解析路径。若工程支持，在该目录运行经核实的 `virtuoso -nograph -cdslib ... -log ... -restore ...` 或对应批处理入口。先用只读探针验证工艺、对象、回调、日志和结束标记。需要用户未保存状态的任务不能改用磁盘副本代替现场事实。

目录隔离不隔离 OA 写入。先复核锁、目标库实际路径及保护对象哈希，再按授权写独立候选。长任务在授权的作业环境记录运行目录、PID 与启动时间、进度日志、终态、退出码和产物。等待超时先查原任务，避免重复提交。回收仅限本次可确认归属的资源，保留旧波形与用户状态。截图使用受保护的图形会话，保持鉴权和访问控制。

## 只读采集和建图

1. 先核实视图存在及真实 viewType。自取的只读引用要在异常路径中同样配对关闭。以下是送给 `client.execute_skill` 的只读表达式结构，把三个示例字符串按实际目标安全转义后替换。大设计分批限量导出。已驻留写态或有未保存修改时停止，把磁盘版本与用户当前内存分开记录。

```lisp
let((cv)
  unwindProtect(
    progn(
      cv=dbOpenCellViewByType("LIB" "CELL" "VIEW" "maskLayout" "r")
      unless(cv && cv~>mode=="r" error("No clean read-only view"))
      list(cv~>libName cv~>cellName cv~>viewName cv~>DBUPerUU cv~>bBox
           length(cv~>instances) length(cv~>shapes) length(cv~>vias)
           foreach(mapcar term cv~>terminals list(term~>name term~>direction)))
    )
    when(cv dbClose(cv))
  )
)
```

2. 上述表达式只给摘要。逐项遍历 `cv~>instances` 和不重复的 mosaics，取 master、transform、instTerms、网络与全部参数。对 `i~>master~>terminals → pins → figs` 先用 `dbTransformBBox(fig~>bBox i~>transform)` 初筛，再变换完整多边形，阵列逐元叠加行列向量，多级先子后父。读取 shapes 的 LPP、路径点、宽度、延伸、标签和 net，vias 的定义、原点、方向、阵列和真实上下包围。核对物理连接。使用 `layout_read_geometry` 等便捷函数前先看本机实现，某些版本打开 cv 后未配对关闭，不要在共享会话里直接循环调用。
3. 在独立任务库核对技术绑定、实际 master、CDF 回调和 layer/purpose、viaDefs、原理图 pin 顺序。建立参数表，核对每指与总宽、长度单位、nf、m、结构选项和派生值。Python `layout_create_param_inst` 在部分版本只接受 master、名字、位置和朝向。自定义参数须用已核实的参数化接口。先试一个真实器件并回读，再复制阵列。mosaic 节距取原点到原点。
4. 新建前禁止撞名，先核实目标库路径且 `ddGetObj(lib cell view)` 为空。新建才用 `client.layout.create(lib, cell, view=view)`，它可能覆盖已有对象。原生复制出的独立候选已经存在，用 `client.layout.modify(lib, cell, view=view)`。核实目标存在后再用追加方式。上下文退出会批量执行并保存，默认关闭自己打开的引用，可能复用同名当前窗口。检测到用户正在编辑时不要借窗。禁止在共享窗口依赖当前选择进行清空、整层删除或试错。
5. 几何用 `virtuoso_bridge.virtuoso.layout` 下的 `layout_create_rect`、`layout_create_path`、`layout_create_via_by_name` 等生成待审查命令。复杂对象通过已核实的 SKILL 接口完成。下表为新对象构造顺序，变量都指本轮已核实的对象。逐次检查非 nil 返回，失败立即停止并查候选实际状态。既有网、端子或 pin 先匹配原对象，不重复创建。

| 目的 | 候选内的调用结构 |
|---|---|
| 确认技术和原生孔 | `techFindViaDefByName(techGetTechFile(cv) viaName)`，再 `dbCreateVia(cv viaDef point orient viaParams)` |
| 参数化实例 | `dbCreateParamInst(cv master name origin orient 1 params)`，params 用该 PDK 已确认的名称、类型、值三元组 |
| 绑定实例网络 | `net=dbMakeNet(cv netName)`，再 `dbCreateConnByName(net inst termName)` |
| 创建所需导体并赋网 | `fig=dbCreateRect(cv lpp box)`，再 `dbAddFigToNet(fig net)`，核对 via 网络 |
| 端口 | 完成主线后，建或复用 `term=dbCreateTerm(net pinName direction)`，用已核实位于该导体内的图形 `dbCreatePin(net pinFig pinName term)`，再同步文字 |

### 提交前核对实际发送的数字和对象

- 部分桥接版本的几何构造器用 Python `:g` 格式。离线调用 `layout_create_rect("M5","drawing",1186.825,1005,1187.675,1260.900)` 得到的 X 边界是 1186.83 和 1187.67 µm，名义宽度由 0.850 变成 0.840 µm。两个边界仍在 5 nm 格上，单查网格查不出。把生成的 SKILL 数字反解为整数 DBU，与计划逐点核对，检查中心、端延伸和宽度。发现丢精度时换成经验证的定点文本和显式 SKILL，不能只把输入多写几位小数。
- 以下离线示例仅产生数值文本。执行时用实际的整型 DBUPerUU。导出后再比对实际掩膜边界。

```python
from decimal import Decimal

def um_text(dbu_value, units_per_um):
    if not isinstance(dbu_value, int) or not isinstance(units_per_um, int) or units_per_um <= 0:
        raise ValueError("expected integer DBU and a positive scale")
    text = format(Decimal(dbu_value) / Decimal(units_per_um), "f")
    a, b = Decimal(text).as_integer_ratio()
    if a * units_per_um != dbu_value * b:
        raise ValueError("inexact conversion")
    return text

assert um_text(1186825, 1000) == "1186.825"
```

- 生成增量时按库、单元、视图、网络、类型、LPP、完整几何、方向和孔参数唯一定位受管对象。旧状态唯一匹配才改，目标状态已存在且旧状态消失则跳过。重复、缺件、局部已变或保护区不符时停止并重新比对。自定义 view 名须核对真实 viewType 和桥接推断，不能用错误的类型创建空视图。

只在本任务的目标窗口按[绘制网格](drawing.md)设置 `w~>xSnapSpacing` 与 `w~>ySnapSpacing`，回读两值。无窗口的批绘直接检查整数 DBU。不要修改用户全局偏好。原始 SKILL 自己管理 master、cv 引用和保存，写前复核源哈希，异常时不要自动保存半成品。只读重开后核对参数、逐端网、几何与哈希。

## 导出、截图与释放

- 确认本轮保存版与依赖。高层 `client.layout.export_gds(lib, cell, output_path, view=view, stream_map=map_path, log_path=log_path)` 使用前核对版本对路径的解释，区分 Python 调用端与远端文件系统。查 `result.ok`、reason、errors、warnings、当前 XStream 完成行与新文件哈希。该接口可能留下完成弹窗关闭设置，需保留共享窗口状态时优先独立批处理。核对 stream map、单位、顶层、大小写、pin/文字、PCell、过孔转换和重名。独立 CDL 及物理验证见[验证流程](verification.md)。
- 优先在本任务独立图形会话用 `deOpenCellView(lib cell view "maskLayout" nil "r")` 打开保存版。确认是新建的任务窗口 w，核对 `geGetWindowCellView(w)` 身份、模式、外框、实例数和端口。读回 `w~>stopLevel`，按实际层级展开，历史示例为 32。用 `hiExportImage(?window w ?fileName pngPath ?exportRegion 'entireDesign ?width 2600 ?transparentBG nil ?decorations nil)` 导出到主机端新路径。核对返回值、PNG 可解码、图边无裁切、环和器件层可见、OA 前后哈希一致。小图形受显示细节级别影响时另看局部和 GDS。
- 用 `unwindProtect` 关闭仅自己新建的窗口。窗口托管引用勿双重 dbClose。对显式 dbOpen 的每次自取引用一一配对，异常时核对是否仍有本任务未保存变更。记录退出前后模式、窗口、原有锁和自己残留的 .cdslck。不得删除锁文件或关用户窗口。保留编辑状态跨步骤或跨对话须用户明确许可。
