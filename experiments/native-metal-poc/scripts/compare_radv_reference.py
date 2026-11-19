#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the two offline vector_add codegen paths, not execution results."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from offline import digest

SHARED_INPUTS = ("fixture", "entry_point", "workgroup_size", "mesa_revision", "nir_report_sha256",
                 "specialized_spirv_sha256", "address32_hi")
SHARED_METADATA = ("target", "wave_size", "user_sgprs", "inline_push_mask", "set0_sgpr",
                   "sgprs", "vgprs", "lds_bytes", "scratch_bytes_per_wave", "wgp_mode")


def compare(raw, reference):
    for report, mode in ((raw, "not_attempted"), (reference, "passed")):
        if (report["status"] != "passed" or report["gfx1150_codegen"] != "passed" or
                report["full_radv_lowering"] != mode or report["hardware_execution"] != "not_attempted"):
            raise ValueError("expected successful restricted and stock offline compiler reports")
    a, b = raw["aco"], reference["aco"]
    for lhs, rhs, fields in ((raw, reference, SHARED_INPUTS), (a, b, SHARED_METADATA)):
        differences = [k for k in fields if lhs[k] != rhs[k]]
        if differences:
            raise ValueError(f"compiler inputs or ABI metadata differ: {differences}")
    if not reference["register_fields"] or "rsrc1" in a:
        raise ValueError("expected postprocessed registers in reference only")
    return {"status": "passed", "matching_metadata": {k: a[k] for k in SHARED_METADATA},
            "raw_exec_bytes": a["exec_bytes"], "reference_exec_bytes": b["exec_bytes"],
            "isa_bytes_equal": a["exec_sha256"] == b["exec_sha256"],
            "reference_registers": {k: f"0x{b[k]:08x}" for k in ("rsrc1", "rsrc2", "rsrc3")},
            "hardware_execution": "not_attempted"}


def load(directory):
    report = json.loads((directory / "report.json").read_text())
    for name, key in (("vector_add.gfx1150.bin", "code_sha256"), ("vector_add.gfx1150.s", "disassembly_sha256")):
        if digest(directory / name) != report["aco"][key]:
            raise ValueError(f"{name} does not match its compiler report")
    code = (directory / "vector_add.gfx1150.bin").read_bytes()
    size = report["aco"]["exec_bytes"]
    if (len(code) != report["aco"]["code_dw"] * 4 or not 0 < size <= len(code) or size % 4 or
            hashlib.sha256(code[:size]).hexdigest() != report["aco"]["exec_sha256"]):
        raise ValueError("invalid executable prefix length or hash")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restricted", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = compare(load(args.restricted), load(args.reference))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report = {"status": "failed", "reason": str(exc)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
