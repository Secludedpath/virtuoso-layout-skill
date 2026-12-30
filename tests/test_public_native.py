"""Public offline adapters must stay portable and free of site deployments."""
import ast
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/"skills"/"virtuoso-layout"
ADAPTERS = ("native_site","ir_to_skill","oa_readback","pdk_probe","footprints","footprint_layout")


class PublicNative(unittest.TestCase):
    def test_text_only_adapters(self):
        for name in ADAPTERS:
            tree = ast.parse((SKILL/"scripts"/(name+".py")).read_text(encoding="utf8"))
            for item in ast.walk(tree):
                if isinstance(item,(ast.Import,ast.ImportFrom)):
                    modules = [item.module] if isinstance(item,ast.ImportFrom) else [n.name for n in item.names]
                    self.assertFalse({m.split(".")[0] for m in modules} &
                                     {"paramiko","socket","subprocess","virtuoso_bridge","os","requests"},name)

    def test_no_local_paths_or_addresses(self):
        pattern = re.compile(r'(?i)(?:[a-z]:[\\/](?:users|work|projects?)\b|/(?:users|home)/[^/\s]+/'
                             r'|\b(?:\d{1,3}\.){3}\d{1,3}\b|\.cdsinit\b|ssh_config|'
                             r'-----BEGIN [A-Z ]*PRIVATE KEY-----)')
        files = [SKILL/"scripts"/(name+".py") for name in ADAPTERS]
        files.extend(SKILL/"assets"/"examples"/(name+".example")
                     for name in ("site.json","footprints.json","mirror2.cdl"))
        for path in files:
            self.assertIsNone(pattern.search(path.read_text(encoding="utf8")),path.name)
