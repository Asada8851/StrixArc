#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded offline Mesa compiler build probe; never creates a Vulkan device.

Exit 0: requested compiler archives built. Exit 2: blocked/incomplete (see JSON).
This is NOT a SPIR-V compiler implementation or a GPU execution test.
"""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
PIN = "4fac8318e4a533ea8be4782ba3e0ddb8742b14e6"
SOURCE = ROOT / "third_party/mesa"
BUILD = ROOT / "build/aco-mesa"
EVIDENCE = ROOT / "evidence/aco"
TAIL_BYTES = 12000
TARGETS = [
    "src/amd/compiler/libaco.a",
    "src/compiler/spirv/libvtn.a",
    "src/compiler/nir/libnir.a",
    "src/amd/common/libamd_common.a",
]
OPTIONS = [
    "--wrap-mode=nofallback", "--buildtype=debugoptimized",
    "-Dplatforms=[]", "-Dgallium-drivers=[]", "-Dvulkan-drivers=amd",
    "-Damd-options=[]", "-Dllvm=disabled", "-Dbuild-aco-tests=false",
    "-Dbuild-tests=false", "-Dglx=disabled", "-Degl=disabled",
    "-Dgbm=disabled", "-Dopengl=false", "-Dgles1=disabled",
    "-Dgles2=disabled", "-Dvideo-codecs=[]", "-Dxmlconfig=disabled",
    "-Dvalgrind=disabled", "-Dlibunwind=disabled", "-Dshader-cache=disabled",
]


def run(argv, timeout, log_path=None):
    """Capture actual exit/timeout and bounded output; keep full build log ignored."""
    start = time.monotonic()
    result = {"argv": [str(x) for x in argv], "cwd": str(ROOT)}
    try:
        if log_path:
            with log_path.open("wb") as log:
                proc = subprocess.Popen(argv, cwd=ROOT, stdout=log,
                                        stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    proc.wait(timeout=timeout)
                    result["returncode"] = proc.returncode
                except subprocess.TimeoutExpired:
                    # Terminate the complete Meson/Ninja/compiler process group.
                    import signal
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    result.update(returncode=proc.returncode, timed_out=True)
            with log_path.open("rb") as log:
                size = log.seek(0, 2)
                log.seek(max(0, size - TAIL_BYTES))
                result["output"] = log.read().decode("utf-8", errors="replace")
            result["output_truncated"] = size > TAIL_BYTES
            result["full_log"] = str(log_path.relative_to(ROOT))
        else:
            proc = subprocess.run(argv, cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=timeout, check=False)
            result.update(returncode=proc.returncode,
                          output=proc.stdout[-TAIL_BYTES:].decode("utf-8", errors="replace"))
    except (OSError, subprocess.TimeoutExpired) as error:
        result.update(returncode=None, error=str(error))
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-seconds", type=int, default=180,
                        help="total configuration/build budget (default: 180)")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.budget_seconds < 1 or args.jobs < 1:
        parser.error("budget and jobs must be positive")

    start = time.monotonic()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    BUILD.parent.mkdir(parents=True, exist_ok=True)
    status = {
        "schema_version": 1, "target": "gfx1150", "mesa_expected_revision": PIN,
        "host_only": True, "network_downloads_allowed": False,
        "gates": {"compiler_archives_built": False, "spirv_to_nir_tested": False,
                  "aco_shader_codegen_tested": False, "hardware_execution_tested": False},
        "scope": "Build existing Mesa compiler archives only; no shader input or device API",
        "tools": {}, "python_modules": {}, "pkg_config": {}, "commands": [],
        "build_targets": TARGETS,
        "prerequisites": {
            "python": ["mako>=0.8", "PyYAML", "packaging (or distutils)"],
            "build": ["Meson>=1.7.0", "Ninja", "C11/C++17 compiler", "pkg-config", "Python>=3.10"],
            "radv_configuration": ["glslangValidator>=12.2", "libdrm/libdrm_amdgpu>=2.4.133 development files",
                                   "libelf (used when found; required by some other driver configurations)"],
            "upstream_aco_tests_extra": ["LLVM development files/llvm-config", "tools=drm-shim",
                                         "build-aco-tests=true (requires RADV and LLVM)"],
        },
    }
    for tool in ["meson", "ninja", "gcc", "g++", "pkg-config", "glslangValidator",
                 "spirv-val", "llvm-config", "bison", "flex"]:
        path = shutil.which(tool)
        status["tools"][tool] = {"path": path}
        if path:
            status["tools"][tool]["version_probe"] = run([path, "--version"], 5)
    for name in ["mako", "yaml", "packaging"]:
        status["python_modules"][name] = importlib.util.find_spec(name) is not None
    status["python"] = {"executable": sys.executable, "version": sys.version}
    if shutil.which("pkg-config"):
        for name in ["libdrm", "libdrm_amdgpu", "libelf", "zlib", "libzstd", "expat"]:
            status["pkg_config"][name] = run(["pkg-config", "--modversion", name], 5)

    revision = run(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], 5)
    status["revision_probe"] = revision
    status["mesa_actual_revision"] = revision.get("output", "").strip()
    source_status = run(["git", "-C", str(SOURCE), "status", "--porcelain", "--untracked-files=no"], 5)
    status["source_status_probe"] = source_status
    if revision.get("returncode") != 0 or status["mesa_actual_revision"] != PIN:
        status.update(status="blocked_revision", reason="Mesa checkout missing or revision differs from pin")
    elif source_status.get("returncode") != 0 or source_status.get("output", "").strip():
        status.update(status="blocked_source_dirty", reason="Refuse unverified modified Mesa source")
    elif not all(shutil.which(t) for t in ["meson", "ninja", "gcc", "g++"]):
        status.update(status="blocked_missing_tool", reason="Missing Meson/Ninja/GCC/G++")
    else:
        argv = ["meson", "setup", str(BUILD), str(SOURCE), *OPTIONS]
        if (BUILD / "meson-private/coredata.dat").exists():
            argv.append("--reconfigure")
        remaining = max(0.1, args.budget_seconds - (time.monotonic() - start))
        configured = run(argv, remaining, BUILD.parent / "aco-configure.full.log")
        status["commands"].append(configured)
        if configured.get("returncode") != 0:
            status.update(status="blocked_configure", reason="Real Meson setup failed; see command output")
        elif time.monotonic() - start >= args.budget_seconds:
            status.update(status="blocked_budget", reason="Configuration consumed time budget")
        else:
            remaining = args.budget_seconds - (time.monotonic() - start)
            built = run(["ninja", "-C", str(BUILD), "-j", str(args.jobs), *TARGETS],
                        remaining, BUILD.parent / "aco-build.full.log")
            status["commands"].append(built)
            success = built.get("returncode") == 0 and all((BUILD / p).is_file() for p in TARGETS)
            status["gates"]["compiler_archives_built"] = success
            status.update(status="archives_built" if success else "blocked_build",
                          reason="No shader codegen or hardware validation performed")
    status["elapsed_seconds"] = round(time.monotonic() - start, 3)
    status["decision"] = (
        "Keep a revision-pinned external host helper boundary. First unblock the Mesa build; "
        "then link idep_vtn, idep_nir, idep_aco, AMD common and Mesa util, port/audit the "
        "compute-only RADV lowering and ABI contract. Do not use Vulkan device creation."
    )
    (EVIDENCE / "status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    lines = ["Host-only Mesa compiler build feasibility", f"status: {status['status']}",
             f"elapsed_seconds: {status['elapsed_seconds']}", ""]
    for command in status["commands"]:
        import shlex
        lines += ["$ " + shlex.join(command["argv"]),
                  f"returncode={command.get('returncode')} elapsed_seconds={command['elapsed_seconds']}",
                  command.get("output", command.get("error", ""))]
    (EVIDENCE / "build.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"status": status["status"], "elapsed_seconds": status["elapsed_seconds"],
                      "evidence": "evidence/aco/status.json", "gates": status["gates"]}, indent=2))
    return 0 if status["gates"]["compiler_archives_built"] else 2


if __name__ == "__main__":
    sys.exit(main())
