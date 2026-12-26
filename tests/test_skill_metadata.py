import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Metadata(unittest.TestCase):
    def test_entries(self):
        readme = (ROOT / "README.md").read_text(encoding="utf8")
        paths = sorted((ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(paths), 4)
        for path in paths:
            meta = path.read_text(encoding="utf8").split("---", 2)[1]
            self.assertEqual(re.search("^name: (.+)$", meta, re.M)[1], path.parent.name)
            self.assertIn(path.relative_to(ROOT).as_posix(), readme)
            self.assertTrue((path.parent / "agents/openai.yaml").is_file())

    def test_example_index(self):
        for name in ("project-handoff", "delivery-report", "migration-review"):
            self.assertTrue((ROOT / "examples" / (name + ".md")).is_file())

    def test_invocation_examples(self):
        for entry in (ROOT / "skills").glob("*/SKILL.md"):
            with self.subTest(skill=entry.parent.name):
                config = (entry.parent / "agents/openai.yaml").read_text(encoding="utf8")
                self.assertRegex(config, r"(?m)^\s*default_prompt:.*\$" + re.escape(entry.parent.name) + r"\b")
