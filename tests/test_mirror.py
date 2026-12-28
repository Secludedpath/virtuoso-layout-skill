"""Synthetic topology, geometry, verification and command-line regressions."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/'skills/virtuoso-layout/scripts'
sys.path.insert(0,str(SCRIPTS))
from mirror_core import recognize, check_cdl, plan, audit, compare_saved, ticks
from mirror_verify import drc_report, lvs_report, prepare
from mirror_rc import resistance
from mirror_bench import psf
from mirror import verify_unchanged, prereq, args
from mirror_site import configure
from mirror_oa import sha
from mirror_remote import payload

# All names, dimensions and limits below are synthetic unit-test fixtures.
def source():
    rows = [['PORT',n,n,'inputOutput'] for n in ('REF','RETURN','OUT')]
    for name,drain in [('MX','OUT'),('MY','REF')]:
        rows.append(['MOS',name,'toy','1u','400n','1u','1','1'])
        rows.extend(['END',name,pin,net] for pin,net in zip('DGSB',[drain,'REF','RETURN','RETURN']))
    return rows


def sample():
    c=recognize(source(),'toy')
    pv={'fw':'1e-6','l':'4e-7','fingers':'1','tap':'"Integrated"','connectGates':'"Top"',
        'connectSD':'"None"','leftTap':'"TRUE"','switchSD':'"FALSE"'}
    loc={'G':'((0.0 1.4) (0.4 1.6))','D':'((0.6 0.1) (0.8 1.0))',
         'S':'((-0.7 0.1) (-0.2 1.0))'}
    loc['B']=loc['S']
    access=[['BOX','((-0.9 -0.3) (1.0 1.9))']]
    access.extend(['PV',k,v] for k,v in pv.items())
    access.extend(['LAND',k,v] for k,v in loc.items())
    tech=dict(grid=.01,min_width=.2,spacing=.2,isolation=.5)
    site=dict(metal='M1',gap_um=.3,
              guard=dict(active='ACT',implant='IMP',contact='CUT',active_width=.4,
                         implant_extension=.1,metal_width=.4,cut_size=.2,pitch=.6,clearance=.5))
    return access,c,tech,site


CDL=""".SUBCKT UNIT OUT REF RETURN
MMY REF REF RETURN RETURN toy W=1000n L=0.4u m=1
MMX OUT REF RETURN RETURN toy W=1u
+ L=4e-07
.ENDS
"""


class MirrorTests(unittest.TestCase):
    def test_identity_is_from_connectivity(self):
        rows=source()
        c=recognize(rows[::-1],'toy')
        self.assertEqual(c['ref'],'MY')
        self.assertEqual(c['w'],1.0)
        for r in rows:
            if r[0]=='END' and r[2]=='D':
                r[3]='OUT' if r[3]=='REF' else 'REF'
        self.assertEqual(recognize(rows,'toy')['ref'],'MX')

    def test_block_bad_schematic(self):
        for key,pos,value in [('MOS',3,'pPar("w")'),('MOS',6,'2'),('MOS',7,'2'),
                              ('MOS',4,'3u'),('MOS',2,'unknown'),('PORT',2,'alias'),
                              ('END',3,'REF'),('MOS',1,'bad"string')]:
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                r=source()
                next(a for a in r if a[0]==key)[pos]=value
                recognize(r,'toy')
        with self.assertRaises(ValueError):
            recognize(source()[:-1],'toy')
        rows=source()
        rows[-1][-1]='OUT'
        with self.assertRaises(ValueError):
            recognize(rows,'toy')

    def test_cdl(self):
        c=recognize(source(),'toy')
        self.assertEqual(len(check_cdl(CDL,'UNIT',c)),2)
        for text in [CDL.replace('OUT REF RETURN RETURN','REF OUT RETURN RETURN'),
                     CDL.replace('m=1','m=2'),CDL.replace('MMX','mmy'),CDL.replace('.ENDS',''),
                     CDL.replace('1u','2u'),CDL.replace('.ENDS','R1 OUT RETURN 1\n.ENDS')]:
            with self.assertRaises(ValueError):
                check_cdl(text,'UNIT',c)

    def test_incomplete_site(self):
        with tempfile.TemporaryDirectory() as td:
            output=Path(td)/'site.json'
            template=SCRIPTS.parent/'assets/mirror-kit.json.example'
            options=args(['setup','--kit',str(template),'--runsets',td])
            with self.assertRaisesRegex(ValueError,'grid_um'):
                configure(options,output)
            self.assertFalse(output.exists())
            from unittest.mock import patch
            with patch('mirror.shutil.which',return_value='found'),self.assertRaisesRegex(ValueError,'run.drc'):
                prereq({'cdslib':'cds.lib','runsets':td},1)

    def test_frozen_source(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'sch.oa'
            f.write_bytes(b'original')
            frozen={str(f):sha(f)}
            verify_unchanged(frozen)
            lock=f.parent/'edit.cdslck'
            lock.touch()
            with self.assertRaises(ValueError):
                verify_unchanged(frozen)
            lock.unlink()
            f.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                verify_unchanged(frozen)

    def test_pair_and_technology(self):
        args=sample()
        p=plan(*args)
        self.assertEqual(p,plan(*args))
        self.assertEqual(p['instances'],{'MY':[-125,'R0'],'MX':[125,'MY']})
        self.assertEqual(set(x[1] for x in p['shapes']),{'M1','ACT','IMP','CUT'})
        args[2]['isolation']=.8
        self.assertEqual(plan(*args)['instances']['MX'][0],140)
        with self.assertRaises(ValueError):
            ticks(.123,.01)
        with self.assertRaises(ValueError):
            plan(args[0][:-1],*args[1:])

    def test_open_short_spacing_and_floating_pin(self):
        p=plan(*sample())
        for mode,why in [('open','开路'),('short','短路'),('space','间距不足'),('pin','引脚')]:
            trial=copy.deepcopy(p)
            if mode=='open':
                trial['shapes']=[x for x in trial['shapes'] if x[-1]!='diode']
            elif mode=='pin':
                trial['pins']['OUT']=[0,0,1,1]
            else:
                trial['shapes'].append(['REF','M1',[-45,40,45 if mode=='short' else 35,60],'fault'])
            with self.subTest(mode=mode),self.assertRaisesRegex(ValueError,why):
                audit(trial)

    def test_reports_must_be_complete(self):
        good='  CORRECT   UNIT  UNIT\n'
        lvs_report(good,'UNIT')
        for text in ['INCORRECT UNIT UNIT','CORRECT OTHER OTHER',good+'ABORTED','']:
            with self.assertRaises(ValueError):
                lvs_report(text,'UNIT')
        report=('RULECHECK BAD ... TOTAL Result Count = 1 (1)\n'
                'TOTAL DRC RuleChecks Executed: 1\nTOTAL DRC Results Generated: 1 (1)')
        self.assertFalse(drc_report(report)['clean'])
        for text in [report.replace('Executed: 1','Executed: 2'),report.replace('Generated: 1','Generated: 0'),'']:
            with self.assertRaises(ValueError):
                drc_report(text)

    def test_runset_substitutions(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'run.pex'
            f.write_text('LAYOUT PRIMARY "OLD"\nLAYOUT PATH "OLD.gds"\n'
                         'SOURCE PRIMARY "OLD"\nSOURCE PATH "OLD.src.net"\n'
                         'PEX NETLIST "OLD.pex.netlist" SPECTRE\n// OLD rule unchanged\n')
            digest=sha(f)
            d=Path(td)/'dest'
            d.mkdir()
            prepare(f,d,'OLD','NEW')
            result=(d/f.name).read_text()
            self.assertIn('"NEW.pex.netlist"',result)
            self.assertIn('// OLD rule unchanged',result)
            self.assertEqual(sha(f),digest)

    def test_rc_network(self):
        self.assertAlmostEqual(resistance([('p','a',2),('a','b',4),('p','b',6)],'p','b'),3)
        with self.assertRaises(ValueError):
            resistance([('p','a',2)],'p','b')

    def test_incomplete_psf(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'wave'
            f.write_text('VALUE\n"time" 0\n"out" 1\nEND\n')
            with self.assertRaises(ValueError):
                psf(f,'time')

    def test_cli_fails_closed_and_remote_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            run=subprocess.run([sys.executable,'-B',str(SCRIPTS/'mirror.py'),
                                '--site',str(Path(td)/'absent'),'doctor'],cwd=td,capture_output=True)
            self.assertNotEqual(run.returncode,0)
            self.assertFalse(list(Path(td).rglob('*.oa')))
            code=payload(['--help'])
            proc=subprocess.run([sys.executable,'-B','-'],cwd=td,input=code,capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertIn(b'build',proc.stdout)
