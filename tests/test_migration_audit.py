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

    def test_root_links_and_unresolved_targets(self):
        self.put("town/README.md", "[top](/guide%20file.md#intro)\n[map](/town/map.md?raw=1)\n"
                "[absent](/town/missing.md)\n[above](/../town/map.md)\n[site](//example.test)\n")
        self.commit()
        report = self.check(rc=1)
        self.assertEqual([(item["rule"], item["line"]) for item in report["flags"]],
                         [("broken-link", 3), ("broken-link", 4)])

    def test_repeated_baseline_keys_never_pass(self):
        path = self.baseline()
        raw = path.read_text()
        for key in ("files", "town/map.md"):
            with self.subTest(key=key):
                token = json.dumps(key) + ":"
                path.write_text(raw.replace(token, token + 'null, ' + token, 1))
                self.assertEqual(self.check("--baseline", path, rc=2)["status"], "UNKNOWN")

    def test_names_colliding_in_a_portable_checkout_require_review(self):
        # Update only the test index, even on a case-insensitive volume.
        oid = self.git("rev-parse", "HEAD:town/map.md").decode().strip()
        self.git("-c", "core.ignorecase=false", "update-index", "--add", "--cacheinfo",
                 "100644," + oid + ",town/MAP.md")
        self.git("commit", "-qm", "case clash")
        result = self.check("--redact", rc=1)
        self.assertEqual(result["counts"], {"checkout-collision": 1})
        self.assertNotIn("map.md", json.dumps(result).lower())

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

    def baseline(self):
        path = self.root.parent / "reference.json"
        path.write_text(json.dumps(self.check()), encoding="utf8")
        return path

    def test_mode_only(self):
        baseline = self.baseline()
        self.git("update-index", "--chmod=+x", "town/map.md")
        self.git("commit", "-qm", "Mode only")
        report = self.check("--baseline", baseline, rc=1)
        self.assertEqual(report["flags"], [{"rule": "mode-changed", "path": "town/map.md"}])

    def test_identity_requires_explicit_opt_in(self):
        baseline = self.baseline()
        self.git("checkout", "-qb", "other")
        self.git("commit", "--allow-empty", "-qm", "Same tree")
        self.check("--baseline", baseline)
        report = self.check("--baseline", baseline, "--strict-ref", rc=1)
        self.assertEqual({v["rule"] for v in report["flags"]}, {"branch-mismatch", "head-mismatch"})

    def test_crlf_is_reviewed(self):
        baseline = self.baseline()
        self.put("town/map.md", "Local map\r\n")
        self.commit()
        report = self.check("--baseline", baseline, rc=1)
        self.assertEqual(report["flags"][0]["rule"], "line-endings")

    def test_lfs_is_not_media(self):
        self.put("media.ptr", "version https://git-lfs.github.com/spec/v1\noid sha256:" + "1"*64 + "\nsize 12\n")
        self.commit()
        result = self.check(rc=1)
        self.assertIn({"rule":"lfs-pointer", "path":"media.ptr"}, result["flags"])

    def test_redaction_omits_paths_and_ids(self):
        self.put("personal.env.log", "synthetic")
        self.commit()
        result = self.check("--redact", rc=1)
        self.assertEqual(set(result), {"status", "tree_entries", "counts"})
        self.assertEqual(result["counts"], {"review-path": 1})

    def test_old_manifest_still_loads(self):
        baseline = self.baseline()
        report = json.loads(baseline.read_text())
        baseline.write_text(json.dumps({"files": report["files"]}))
        self.check("--baseline", baseline)
        self.check("--baseline", baseline, "--strict-ref", rc=2)

    def test_api_failure_classes(self):
        for detail, expected in [(b"HTTP 403", "forbidden"), (b"HTTP 404", "not-found-or-private"),
                                 (b"HTTP 401", "authentication"), (b"HTTP 429", "rate-limit"),
                                 (b"TLS handshake timeout", "network")]:
            error = subprocess.CalledProcessError(1, "gh", stderr=detail)
            with self.subTest(detail=detail), patch.object(audit, "run", side_effect=[b"", error]):
                with self.assertRaises(audit.RemoteError) as context:
                    audit.check_remote("org/repo", "main", "public", "tip")
                self.assertEqual(str(context.exception), expected)

    def test_no_secret_in_path_or_report(self):
        dummy = "gh" + "p_" + "q" * 30
        self.put("nested/" + dummy + ".txt", "synthetic")
        self.commit()
        report = self.check(rc=1)
        self.assertNotIn(dummy, json.dumps(report))
        self.assertIn("sensitive-name", [item["rule"] for item in report["flags"]])

    def test_oversized_and_private_paths(self):
        for name in (".ssh/config", "nested/.env.local", "cert.pem", "credentials.json"):
            self.put(name, "synthetic")
        self.put("large.dat", "a" * (audit.LIMIT + 1))
        self.commit()
        report = self.check("--redact", rc=1)
        self.assertEqual(report["counts"], {"review-path": 4, "size-limit": 1})

    def test_corrupt_modes_do_not_downgrade_check(self):
        path = self.baseline()
        report = json.loads(path.read_text())
        report["modes"] = {}
        path.write_text(json.dumps(report))
        self.assertEqual(self.check("--baseline", path, rc=2)["status"], "UNKNOWN")
