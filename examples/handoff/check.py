"""Validate local handoff receipts. A receipt never executes a command."""
import hashlib
import json
from pathlib import Path
import sys


def inspect(folder):
    root = Path(folder).resolve()
    receipt = json.loads((root / "handoff.json").read_text(encoding="utf8"))
    evidence = receipt["checks"]
    missing = {"build", "restore"}
    for item in evidence:
        name = item["name"]
        if name not in missing:
            raise ValueError("unexpected or repeated check")
        missing.remove(name)
        if item["candidate"] != receipt["candidate"] or not receipt["candidate"]:
            raise ValueError("different candidate")
        if type(item["exit"]) is not int or item["exit"] != 0:
            raise ValueError("check failed")
    if missing:
        raise ValueError("missing check")
    # Exactly one expected artifact. No paths from a receipt are followed.
    file = root / "result.csv"
    if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != receipt["candidate"]:
        raise ValueError("artifact changed")
    return "PASS"


if __name__ == "__main__":
    try:
        print(inspect(sys.argv[1]))
    except (OSError, KeyError, ValueError, IndexError, TypeError) as exc:
        print("BLOCKED", exc)
        raise SystemExit(2)
