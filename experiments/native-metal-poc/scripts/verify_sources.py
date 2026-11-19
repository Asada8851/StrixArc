#!/usr/bin/env python3
"""Verify tracked source bytes against Git index object IDs without fetching blobs."""
# SPDX-License-Identifier: MIT
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def verify(tree, revision):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tree), *args], timeout=30)
    head = git("rev-parse", "HEAD").decode().strip()
    if head != revision:
        raise ValueError(f"revision mismatch: {head} != {revision}")
    git("diff", "--cached", "--exit-code", "HEAD")
    checked, missing, mismatch, sparse = 0, [], [], 0
    # Sparse reference trees can intentionally omit files; code dependencies cannot.
    skipped = {v[2:] for v in git("ls-files", "-t").decode().splitlines() if v.startswith("S ")}
    records = git("ls-files", "--stage", "-z").split(b"\0")
    filenames = [r.split(b"\t", 1)[1] for r in records if r and os.fsdecode(r.split(b"\t", 1)[1]) not in skipped]
    attrs_raw = subprocess.check_output(["git", "-C", str(tree), "check-attr", "-z", "--stdin", "eol"],
                                        input=b"\0".join(filenames) + b"\0", timeout=30).split(b"\0")
    crlf = {os.fsdecode(attrs_raw[i]) for i in range(0, len(attrs_raw) - 2, 3) if attrs_raw[i + 2] == b"crlf"}
    for record in records:
        if not record:
            continue
        header, filename = record.split(b"\t", 1)
        mode, expected, stage = header.decode().split()
        name = os.fsdecode(filename)
        if name in skipped:
            sparse += 1
            continue
        path = tree / name
        if not path.exists() and not path.is_symlink():
            missing.append(name)
            continue
        if mode == "160000":
            continue  # gitlink is not a file blob
        data = os.fsencode(os.readlink(path)) if mode == "120000" else path.read_bytes()
        if name in crlf:
            data = data.replace(b"\r\n", b"\n")  # Git's explicit eol=crlf checkout conversion
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        checked += 1
        if actual != expected:
            mismatch.append(name)
    return {"revision": head, "checked_files": checked, "sparse_omitted": sparse,
            "missing": missing, "mismatch": mismatch, "status": "passed" if not missing and not mismatch else "failed"}


def main():
    lock = json.loads((ROOT / "dependencies.lock.json").read_text())
    result = {}
    for name, project in lock["projects"].items():
        try:
            result[name] = verify((ROOT / project["path"]).resolve(), project["revision"])
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            result[name] = {"status": "failed", "reason": str(exc)}
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(any(v["status"] != "passed" for v in result.values()))


if __name__ == "__main__":
    sys.exit(main())
