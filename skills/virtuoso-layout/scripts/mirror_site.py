"""Build a private site profile from an approved kit and existing runset paths."""
import json
import re
from pathlib import Path
from mirror_oa import ident, require, sha


def single(text, pattern, label):
    matches=re.findall(pattern,text,re.MULTILINE)
    require(len(matches)==1,'请核对模板中唯一的 '+label)
    return matches[0]


def configure(args, target):
    """Read existing controls. Never search a home directory or guess a deck."""
    kit=json.loads(Path(args.kit).expanduser().read_text())
    require(not target.exists(),'已有站点配置，未覆盖。需要新版本时指定新文件名')
    for k in ('grid_um','gap_um'):
        require(isinstance(kit.get(k),(float,int)) and kit[k]>0,'请按 PDK 填写正数 '+k+'（µm）')
    for k in ('tech','device','model','isolation','map'):
        require(kit.get(k) and not str(kit[k]).startswith('REPLACE_'),'请填写私有适配表 '+k)
        if k!='map':
            ident(kit[k])
    require(not args.tech or args.tech==kit['tech'],'所选技术库与已审查的映射不符')
    require(kit['metal']=='M1' and kit.get('grid_um',0)>0,'核对普通金属和网格')
    guard=kit['guard']
    for k in ('active','implant','contact'):
        require(not str(guard.get(k,'REPLACE_')).startswith('REPLACE_'),'请填写 guard.'+k)
        ident(guard[k])
    for k in ('active_width','implant_extension','metal_width','cut_size','pitch','clearance'):
        require(isinstance(guard.get(k),(float,int)) and guard[k]>0,'核对工艺接触参数 '+k)
    require(kit['map'] and kit['gap_um']>0,'缺少流片层表或隔离通道')
    root=Path(args.runsets).expanduser().resolve()
    cds=Path(args.cdslib or 'cds.lib').expanduser().resolve()
    require(cds.is_file() and (root/'source/si.env').is_file(),'请显式选择 cds.lib 和含 source/si.env 的原生参考目录')
    kit.update(cdslib=str(cds),runsets=str(root))
    files=[root/'source/si.env']
    if (root/'run.drc').is_file() or (root/'run.lvs').is_file():
        drc,lvs=[(root/n).read_text(encoding='latin1') for n in ('run.drc','run.lvs')]
        primary=r'^\s*LAYOUT\s+PRIMARY\s+"([^"]+)"'
        top=ident(single(drc,primary,'LAYOUT PRIMARY'))
        require(top==single(lvs,primary,'LAYOUT PRIMARY'),'DRC 与 LVS 模板顶层不同')
        kit.update(template_top=top,
                   drc_summary=single(drc,r'^\s*DRC\s+SUMMARY\s+REPORT\s+"([^"]+)"','DRC SUMMARY REPORT'),
                   lvs_report=single(lvs,r'^\s*LVS\s+REPORT\s+"([^"]+)"','LVS REPORT'))
        files.extend(root/x for x in ('run.drc','run.lvs'))
    if args.pex:
        pex=Path(args.pex).expanduser().resolve()
        require('template_top' in kit,'需要与 xRC 配套的 DRC、LVS 模板')
        kit['pex']=str(pex)
        files.extend(pex/x for x in ('run.pex','device_options.lvs','hcell_list','xcell_list'))
    kit['runset_hashes']={str(f):sha(f) for f in files}
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('x',encoding='utf8') as stream:
        json.dump(kit,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    print('已创建私有站点配置。请运行 doctor 核实本机和 PDK。',target)
