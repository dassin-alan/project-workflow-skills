"""Small, isolated Git repositories. GitHub API calls are mocked."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / "skills/github-migration-audit/scripts/audit.py"
spec = importlib.util.spec_from_file_location("audit", CLI)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "new repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.put("town/README.md", "[guide](../guide%20file.md#intro)\n[map](map.md)\n")
        self.put("town/map.md", "Local map\n")
        self.put("guide file.md", "# Intro\n")
        self.commit()

    def git(self, *args):
        env = dict(audit.git_env(), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Demo", "-c",
            "user.email=demo@users.noreply.github.com", "-c", "core.autocrlf=false",
            "-c", "core.hooksPath=disabled", *args], cwd=self.root, env=env)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf8", newline="\n")

    def commit(self):
        self.git("add", "--all")
        self.git("commit", "-qm", "Fixture")

    def check(self, *args, rc=0):
        proc = subprocess.run([sys.executable, "-B", CLI, "--repo", self.root, *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, rc, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_committed_bytes_only(self):
        before = self.check()
        self.put("town/map.md", "Uncommitted")
        self.assertEqual(before, self.check())
        self.assertEqual(self.git("status", "--porcelain").strip(), b"M town/map.md")

    def test_previous_manifest_detects_only_changed_readme(self):
        path = self.root.parent / "baseline.json"
        path.write_text(json.dumps(self.check()))
        self.put("town/README.md", "[map](map.md)\n")
        self.commit()
        result = self.check("--baseline", path, rc=1)
        self.assertEqual(result["flags"], [{"path":"town/README.md", "rule":"changed"}])

    def test_nested_references(self):
        self.put("town/README.md", "[x](absent.md)\n```md\n[ignored](example.md)\n```\n[x](../gone)\n")
        self.commit()
        self.assertEqual([f["line"] for f in self.check(rc=1)["flags"]], [1, 5])

    def test_redaction_and_repeated_matches(self):
        dummy = "gh" + "p_" + "q" * 30
        self.put("guide file.md", dummy + "\n" + dummy)
        self.put(".env", "synthetic")
        self.commit()
        result = self.check(rc=1)
        self.assertNotIn(dummy, json.dumps(result))
        self.assertNotIn(".env", result["files"])
        self.assertEqual([f["line"] for f in result["flags"] if f["rule"] == "token-like"], [1, 2])

    def test_malformed_manifest_is_unknown(self):
        self.assertEqual(self.check("--baseline", self.root / "missing", rc=2)["status"], "UNKNOWN")

    def test_root_and_email(self):
        self.assertEqual(self.check("--noreply")["status"], "PASS")
        self.assertEqual(self.check("--repo", self.root / "town", rc=2)["status"], "UNKNOWN")

    def test_private_repository_and_branch(self):
        outputs = [b"", b'{"full_name":"test/example","visibility":"public"}', b'{"object":{"sha":"other"}}']
        with patch.object(audit, "run", side_effect=outputs) as api:
            _, flags = audit.check_remote("test/example", "snapshot/example", "private", "tip")
        self.assertEqual([x["rule"] for x in flags], ["visibility-mismatch", "remote-head-mismatch"])
        self.assertEqual(api.call_args.args[-1], "repos/test/example/git/ref/heads/snapshot/example")
