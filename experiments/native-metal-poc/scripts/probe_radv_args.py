#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure RADV shader-argument allocation on synthetic compute inputs, without an ICD."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from offline import ROOT, digest, write_json
from probe_nir import MESA_BUILD, run_step
from probe_radv_import import TARGET, compile_recipe, emit

RADV = "src/amd/vulkan/libvulkan_radeon.so.p/radv_shader_args.c.o"
AC = "src/amd/common/libamd_common.a.p/ac_shader_args.c.o"


def verify_cases(cases):
    absent = [-1, 0]
    expected = {}
    for name, indirect, upload in (("direct", False, False), ("forced_indirect", True, False),
                                    ("requires_push_upload", False, True)):
        expected[name] = {
            "descriptor_sets_enabled": 0 if indirect else 1,
            "num_user_sgprs": 6 if upload else 5,
            "inline_push_mask": 0xf00,
            "direct_set_0": absent if indirect else [0, 1],
            "indirect_table": [0, 1] if indirect else absent,
            "push_upload": [1, 1] if upload else absent,
            "inline_push": [2 if upload else 1, 4],
            "dynamic_descriptors": absent,
            "dynamic_offset_address": absent,
            "ac_arg_types_match": True,
        }
    if cases != expected:
        raise ValueError("RADV argument allocation differs from the expected synthetic contracts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    out = parser.parse_args().output.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    report = {"schema": 1, "scope": "RADV argument allocator, synthetic shader info", "status": "failed",
              "vector_add_shader_info": "not_measured", "gfx1150_codegen": "not_attempted",
              "hardware_execution": "not_attempted"}
    try:
        pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]
        git = ["git", "-C", ROOT / pin["path"]]
        if (run_step([*git, "rev-parse", "HEAD"]).strip() != pin["revision"] or
                run_step([*git, "status", "--porcelain", "-uno"], memory_limit=False).strip()):
            raise ValueError("expected a clean pinned Mesa tree")
        emit(["ninja", "-j2", TARGET, RADV, AC])
        source = ROOT / "aco_probe/radv_args.c"
        exe = out / "radv_args"
        # Link the actual Mesa translation units and the selected host utility archive only.
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            obj = Path(tmp) / "args.o"
            emit([*compile_recipe("radv_shader_args.c", RADV), "-o", obj, "-c", source])
            emit(["c++", "-Wl,--gc-sections", "-o", exe, obj, RADV, AC, "src/util/libmesa_util.a"])
        cases = json.loads(run_step([exe]))
        report.update(cases=cases, mesa_revision=pin["revision"], helper_sha256=digest(exe),
                      source_sha256=digest(source),
                      mesa_object_sha256={p: digest(MESA_BUILD / p) for p in (RADV, AC)})
        verify_cases(cases)
        report["status"] = "passed"
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report["reason"] = str(exc)
    write_json(out / "report.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
