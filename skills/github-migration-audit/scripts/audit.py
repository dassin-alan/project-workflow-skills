"""Read a committed Git snapshot and report differences without changing any ref."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
import unicodedata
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
            # Anchor a single leading slash at the repository root. Keep ".."
            # above root visible to the target check instead of clamping it.
            path = dest[1:] if dest.startswith("/") else posixpath.join(posixpath.dirname(name), dest)
            target = posixpath.normpath(path)
            if target not in targets:
                yield {"path": name, "rule": "broken-link", "line": number}


def scan(root, commit):
    rows = list(entries(root, commit))
    files, flags = {}, []
    modes, normalized = {}, {}
    targets = {name for name, *_ in rows}
    targets.update(str(p) for name, *_ in rows for p in PurePosixPath(name).parents)
    allowed = []
    checkout_paths = {}
    for name, mode, oid, size in rows:
        # A valid Git tree can lose a file on case-insensitive or normalizing
        # volumes. Include implicit directories and never log either spelling.
        for path in [name, *(str(parent) for parent in PurePosixPath(name).parents)]:
            key = unicodedata.normalize("NFC", path.casefold())
            if key in checkout_paths and checkout_paths[key] != path:
                if checkout_paths[key] is not None:
                    flags.append({"rule": "checkout-collision"})
                    checkout_paths[key] = None
            else:
                checkout_paths[key] = path
        if sensitive(name):
            flags.append({"rule": "sensitive-name"})
            continue
        if mode not in (b"100644", b"100755"):
            rule = "symlink-or-submodule"
        elif PRIVATE.search(name):
            rule = "review-path"
        elif size < 0 or size > LIMIT:
            rule = "size-limit"
        else:
            modes[name] = mode.decode("ascii")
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
                    normalized[name] = sha256(data.replace(b"\r\n", b"\n")).hexdigest()
                    if text.startswith("version https://git-lfs.github.com/spec/v1"):
                        flags.append({"path": name, "rule": "lfs-pointer"})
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
    return files, modes, normalized, flags, len(rows)


def sensitive(value):
    return any(pattern.search(value) for pattern in RULES.values())


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError("duplicate baseline field")
        fields[name] = value
    return fields


def compare(files, modes, normalized, path, strict, branch, commit):
    baseline = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    expected = baseline["files"]
    if not isinstance(expected, dict) or not expected or any(
            sensitive(name) or not valid_digest(value) for name, value in expected.items()):
        raise ValueError("invalid baseline")
    if "fingerprint" in baseline and baseline["fingerprint"] != fingerprint(expected):
        raise ValueError("baseline fingerprint mismatch")
    if strict:
        if not branch or not isinstance(baseline["branch"], str) or not baseline["branch"]:
            raise ValueError("branch required")
        if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", baseline["head"]):
            raise ValueError("commit required")
        if baseline["branch"] != branch:
            yield {"rule": "branch-mismatch"}
        if baseline["head"] != commit:
            yield {"rule": "head-mismatch"}
    previous = baseline.get("modes")
    if "modes" in baseline and (not isinstance(previous, dict) or previous.keys() != expected.keys()
            or any(value not in ("100644", "100755") for value in previous.values())):
        raise ValueError("invalid modes")
    lf = baseline.get("lf_sha256", {})
    if not isinstance(lf, dict) or not lf.keys() <= expected.keys() or not all(map(valid_digest, lf.values())):
        raise ValueError("invalid normalization data")
    for name in sorted(expected.keys() | files.keys()):
        if previous and name in previous and name in modes and previous[name] != modes[name]:
            yield {"rule": "mode-changed", "path": name}
        if expected.get(name) != files.get(name):
            change = "added" if name not in expected else "missing" if name not in files else "changed"
            if change == "changed" and name in lf and normalized.get(name) == lf[name]:
                change = "line-endings"
            yield {"rule": change, "path": name}


def fingerprint(files):
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


class RemoteError(Exception):
    """A short diagnostic that never includes gh output."""


def api_error(stderr):
    detail = (stderr or b"").decode("utf8", "replace").lower()
    if "rate limit" in detail or "http 429" in detail:
        return "rate-limit"
    for code, label in [(401, "authentication"), (403, "forbidden"), (404, "not-found-or-private")]:
        if f"http {code}" in detail:
            return label
    if "gh auth login" in detail:
        return "authentication"
    if any(s in detail for s in ("timeout", "timed out", "tls", "connect", "no such host", "resolve host")):
        return "network"
    return "github-api"


def check_remote(repo, branch, visibility, commit):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or any(p in (".", "..") for p in repo.split("/")):
        raise ValueError("expected owner/repo")
    run("git", "check-ref-format", "refs/heads/" + branch)
    def api(suffix):
        try:
            return json.loads(run("gh", "api", "--hostname", "github.com", "repos/" + repo + suffix))
        except subprocess.CalledProcessError as error:
            raise RemoteError(api_error(error.stderr)) from None
        except subprocess.TimeoutExpired:
            raise RemoteError("network") from None
        except FileNotFoundError:
            raise RemoteError("gh-unavailable") from None
    info = api("")
    sha = api("/git/ref/heads/" + quote(branch, safe="/"))["object"]["sha"]
    if not all(isinstance(x, str) and x and not sensitive(x)
               for x in (branch, info["full_name"], info["visibility"], sha)):
        raise RemoteError("invalid-response")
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
    branch = git(args.repo, "branch", "--show-current").decode().strip()
    if sensitive(branch) or (args.strict_ref and not args.baseline):
        raise ValueError("invalid reference")
    files, modes, normalized, flags, count = scan(args.repo, commit)
    if not count:
        flags.append({"rule": "empty-tree"})
    if args.noreply:
        identities = git(args.repo, "show", "--no-patch", "--format=%ae%n%ce", commit).splitlines()
        if len(identities) != 2 or any(not email.lower().endswith(b"@users.noreply.github.com")
                                       for email in identities):
            flags.append({"rule": "tip-email"})
    if args.baseline:
        flags.extend(compare(files, modes, normalized, args.baseline, args.strict_ref, branch, commit))
    remote = None
    if args.github:
        remote, extra = check_remote(args.github, args.branch, args.visibility, commit)
        flags.extend(extra)
    if (git(args.repo, "rev-parse", "--verify", "HEAD").decode().strip() != commit
            or git(args.repo, "branch", "--show-current").decode().strip() != branch):
        raise ValueError("HEAD moved")
    status = "REVIEW" if flags else "PASS"
    if args.redact:
        return {"status": status, "tree_entries": count, "counts": Counter(x["rule"] for x in flags)}
    return {"status": status, "head": commit, "branch": branch, "tree_entries": count,
            "modes": modes, "lf_sha256": normalized,
            "files": files, "fingerprint": fingerprint(files), "flags": flags, "github": remote}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--baseline", type=Path, help="Local JSON containing a files map of paths to SHA-256")
    p.add_argument("--strict-ref", action="store_true", help="Require matching branch and HEAD in baseline")
    p.add_argument("--redact", action="store_true", help="Report only status, entry count and findings by rule")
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
    except RemoteError as error:
        result = {"status": "UNKNOWN", "error": str(error)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        result = {"status": "UNKNOWN", "error": type(error).__name__}
    print(json.dumps(result, sort_keys=True, indent=2))
    return {"PASS": 0, "REVIEW": 1, "UNKNOWN": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
