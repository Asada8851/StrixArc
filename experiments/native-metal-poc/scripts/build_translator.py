#!/usr/bin/env python3
"""Build only the pinned CPU translator CLI; never install tools or open devices."""
# SPDX-License-Identifier: MIT
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from offline import ROOT, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-network", action="store_true", help="fetch Cargo dependencies, no toolchain installation")
    args = parser.parse_args()
    tree = ROOT / "third_party/metal2vulkan"
    # This lab owns the generated Cargo.lock; upstream deliberately ignores it.
    pinned_lock = ROOT / "cargo-dependencies.lock"
    if pinned_lock.is_file() and tree.is_dir():
        shutil.copyfile(pinned_lock, tree / "Cargo.lock")
    env = dict(os.environ, CARGO_HOME=str(ROOT / "build/cargo-home"),
               CARGO_TARGET_DIR=str(tree / "target"), RUSTC_WRAPPER="")
    argv = ["cargo", "build", "--release", "--manifest-path", str(tree / "Cargo.toml"),
            "-p", "metal2vulkan", "--features", "cli", "--bin", "metal2vulkan", "--locked"]
    if not args.allow_network:
        argv.append("--offline")
    output = ROOT / "build/translator"
    output.mkdir(parents=True, exist_ok=True)
    try:
        with (output / "build.log").open("w") as log:
            proc = subprocess.Popen(argv, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise
        report = {"status": "passed" if proc.returncode == 0 else "failed", "exit": proc.returncode,
                  "command": argv, "log": "build/translator/build.log"}
    except (OSError, subprocess.TimeoutExpired) as exc:
        report = {"status": "failed", "reason": str(exc)}
    write_json(output / "report.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
