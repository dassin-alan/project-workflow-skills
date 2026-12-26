"""Read a committed Git snapshot and report differences without changing any ref."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
from urllib.parse import quote, unquote


# Refuse common private paths before opening blobs. Never print matched text.
PRIVATE = re.compile(
    r"(^|/)(\.env($|\.)|\.ssh/|\.npmrc$|\.pypirc$|id_(rsa|ed25519)$|credentials([./]|$)|"
    r"node_modules/|\.venv/)|\.(db|sqlite3?|pem|key|p12|log|jsonl|zip|exe|dll)$", re.I)
RULES = {
    "key-marker": re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    "token-like": re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|AKIA|AIza)[\w-]{15,}"),
    "credential-url": re.compile(r"https?://[^\s/@]+:[^\s/@]+@", re.I),
    "personal-path": re.compile(r"(?:\b[a-z]:[\\/]+users[\\/]+|/(?:home|Users)/)[\w.-]+", re.I),
}
LINK = re.compile(r"\]\(\s*(?:<([^>\n]+)>|([^()\s]+))(?:\s+[\"'][^()\n]*[\"'])?\s*\)")
LIMIT = 8 * 1024 * 1024


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=60).stdout


def git_env():
    # Do not fetch missing objects in a partial clone or inherit another index.
    env = {k: v for k, v in os.environ.items() if k not in
           {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY"}}
    return dict(env, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")


def git(root, *args):
    return subprocess.run(["git", "--no-optional-locks", "--no-replace-objects", "-C", root, *args],
                          check=True, capture_output=True, timeout=60, env=git_env()).stdout


def entries(root, commit):
    rows = git(root, "ls-tree", "-rlz", "--full-tree", commit)
    for row in rows.split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            mode, kind, oid, size = meta.split()
            yield name.decode("utf-8"), mode, oid, int(size) if kind == b"blob" else -1


def markdown_issues(name, text, targets):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            value = marker[1]
            if fence is None:
                fence = value
            elif value.startswith(fence):
                fence = None
            continue
        if fence:
            continue
        for match in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
            raw = match[1] or match[2]
            if raw.startswith(("#", "//")) or re.match(r"^(https?|mailto|tel):", raw, re.I):
                continue
            dest = unquote(re.split(r"[?#]", raw, 1)[0])
            if not dest:
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), dest))
            if target not in targets:
                yield {"path": name, "rule": "broken-link", "line": number}


def scan(root, commit):
    rows = list(entries(root, commit))
    files, flags = {}, []
    targets = {name for name, *_ in rows}
    targets.update(str(p) for name, *_ in rows for p in PurePosixPath(name).parents)
    allowed = []
    for name, mode, oid, size in rows:
        if mode not in (b"100644", b"100755"):
            rule = "symlink-or-submodule"
        elif PRIVATE.search(name):
            rule = "review-path"
        elif size < 0 or size > LIMIT:
            rule = "size-limit"
        else:
            allowed.append((name, oid, size))
            continue
        flags.append({"path": name, "rule": rule})
    # Read only pre-screened objects. Bound memory by processing one blob at a time.
    if allowed:
        with subprocess.Popen(["git", "--no-optional-locks", "--no-replace-objects", "-C", root,
                               "cat-file", "--batch"], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=git_env()) as proc:
            try:
                for name, oid, size in allowed:
                    proc.stdin.write(oid + b"\n")
                    proc.stdin.flush()
                    if proc.stdout.readline().split() != [oid, b"blob", str(size).encode()]:
                        raise ValueError("missing blob")
                    data = proc.stdout.read(size)
                    if len(data) != size or proc.stdout.read(1) != b"\n":
                        raise ValueError("incomplete blob")
                    files[name] = sha256(data).hexdigest()
                    try:
                        text = data.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        text = None
                    if text is None or "\0" in text:
                        flags.append({"path": name, "rule": "binary-or-encoding"})
                        continue
                    for number, line in enumerate(text.splitlines(), 1):
                        for rule, pattern in RULES.items():
                            if pattern.search(line):
                                flags.append({"path": name, "rule": rule, "line": number})
                    if name.lower().endswith((".md", ".markdown")):
                        flags.extend(markdown_issues(name, text, targets))
            finally:
                proc.stdin.close()
                proc.stdin = None
        if proc.returncode:
            raise ValueError("blob reader failed")
    return files, flags, len(rows)


def compare(files, path):
    baseline = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    expected = baseline["files"]
    if not isinstance(expected, dict) or not expected or any(
            not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
            for value in expected.values()):
        raise ValueError("invalid baseline")
    if "fingerprint" in baseline and baseline["fingerprint"] != fingerprint(expected):
        raise ValueError("baseline fingerprint mismatch")
    for name in sorted(expected.keys() | files.keys()):
        if expected.get(name) != files.get(name):
            change = "added" if name not in expected else "missing" if name not in files else "changed"
            yield {"rule": change, "path": name}


def fingerprint(files):
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def check_remote(repo, branch, visibility, commit):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or any(p in (".", "..") for p in repo.split("/")):
        raise ValueError("expected owner/repo")
    run("git", "check-ref-format", "refs/heads/" + branch)
    def api(suffix):
        return json.loads(run("gh", "api", "--hostname", "github.com", "repos/" + repo + suffix))
    info = api("")
    sha = api("/git/ref/heads/" + quote(branch, safe="/"))["object"]["sha"]
    result = {"repo": info["full_name"], "branch": branch, "visibility": info["visibility"], "head": sha}
    flags = []
    if result["repo"].casefold() != repo.casefold():
        flags.append({"rule": "repository-mismatch"})
    if result["visibility"] != visibility:
        flags.append({"rule": "visibility-mismatch"})
    if sha != commit:
        flags.append({"rule": "remote-head-mismatch"})
    return result, flags


def audit(args):
    top = git(args.repo, "rev-parse", "--show-toplevel").decode("utf8").strip()
    if not Path(top).samefile(args.repo):
        raise ValueError("expected a worktree root")
    commit = git(args.repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    files, flags, count = scan(args.repo, commit)
    if not count:
        flags.append({"rule": "empty-tree"})
    if args.noreply:
        identities = git(args.repo, "show", "--no-patch", "--format=%ae%n%ce", commit).splitlines()
        if len(identities) != 2 or any(not email.lower().endswith(b"@users.noreply.github.com")
                                       for email in identities):
            flags.append({"rule": "tip-email"})
    if args.baseline:
        flags.extend(compare(files, args.baseline))
    remote = None
    if args.github:
        remote, extra = check_remote(args.github, args.branch, args.visibility, commit)
        flags.extend(extra)
    if git(args.repo, "rev-parse", "--verify", "HEAD").decode().strip() != commit:
        raise ValueError("HEAD moved")
    return {"status": "REVIEW" if flags else "PASS", "head": commit, "tree_entries": count,
            "files": files, "fingerprint": fingerprint(files), "flags": flags, "github": remote}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--baseline", type=Path, help="Local JSON containing a files map of paths to SHA-256")
    p.add_argument("--noreply", action="store_true", help="Check author and committer of HEAD only")
    p.add_argument("--github", metavar="OWNER/REPO", help="Opt in to GitHub API reads via gh")
    p.add_argument("--visibility", choices=("public", "private", "internal"))
    p.add_argument("--branch")
    args = p.parse_args()
    if any(x is not None for x in (args.github, args.branch, args.visibility)) and not all(
            (args.github, args.branch, args.visibility)):
        p.error("--github, --branch and --visibility must be supplied together")
    try:
        result = audit(args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        result = {"status": "UNKNOWN", "error": type(error).__name__}
    print(json.dumps(result, sort_keys=True, indent=2))
    return {"PASS": 0, "REVIEW": 1, "UNKNOWN": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
