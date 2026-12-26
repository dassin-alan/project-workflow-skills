import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]


class Links(unittest.TestCase):
    def test_relative_files(self):
        for doc in ROOT.rglob("*.md"):
            if ".git" in doc.parts or doc.name == "project-map.local.md":
                continue
            for url in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf8")):
                if url.startswith(("#", "https://", "http://")):
                    continue
                path = (doc.parent / unquote(url.split("#")[0])).resolve()
                self.assertTrue(path.is_relative_to(ROOT) and path.exists(), (doc.name, url))
