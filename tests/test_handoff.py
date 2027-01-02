import json
from pathlib import Path
import shutil
import tempfile
import unittest

from examples.handoff.check import inspect


class Handoff(unittest.TestCase):
    def test_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "case"
            shutil.copytree(Path(__file__).resolve().parents[1] / "examples/handoff", root)
            self.assertEqual(inspect(root), "PASS")
            receipt = root / "handoff.json"
            source = receipt.read_text()
            for fault in ("candidate", "exit", "missing", "duplicate"):
                data = json.loads(source)
                checks = data["checks"]
                if fault == "missing":
                    checks.pop()
                elif fault == "duplicate":
                    checks.append(checks[0])
                else:
                    checks[1][fault] = 1
                receipt.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    inspect(root)
            receipt.write_text(source)
            (root / "result.csv").write_text("changed")
            with self.assertRaises(ValueError):
                inspect(root)
