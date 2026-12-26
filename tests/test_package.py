"""Keep the skill usable when copied without the repository root."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "virtuoso-layout"


class PackageTest(unittest.TestCase):
    def test_local_links(self):
        for doc in [ROOT / "README.md", *SKILL.rglob("*.md")]:
            base = ROOT if doc.parent == ROOT else SKILL
            for uri in re.findall(r"\[[^\]]+\]\(([^)]+)\)", doc.read_text(encoding="utf-8")):
                if uri.startswith(("https://", "#")):
                    continue
                with self.subTest(page=doc.name, link=uri):
                    target = (doc.parent / uri.split("#")[0]).resolve()
                    self.assertTrue(target.is_relative_to(base))
                    self.assertTrue(target.exists())

    def test_each_reference_reachable_from_entry(self):
        pending = [SKILL / "SKILL.md"]
        seen = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            for item in re.findall(r"\]\(([^)]+\.md)\)", current.read_text(encoding="utf-8")):
                target = (current.parent / item).resolve()
                if target.is_relative_to(SKILL):
                    pending.append(target)
        self.assertEqual(set(SKILL.rglob("*.md")), seen)
