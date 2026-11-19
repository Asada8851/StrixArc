#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Package or verify authored offline compiler artifacts; never submit them."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from offline import FIXTURE_MANIFEST, ROOT, digest, write_json
from probe_radv_import import check_matched_postprocess, check_reference_registers

KIND = "strixarc.offline-compute-compiler"
FIXTURES = {"vector_add": (("SSBO", "read"), ("SSBO", "read"), ("SSBO", "write"), ("UBO", "read")),
            "buffer_fill": (("SSBO", "write"), ("UBO", "read"), ("UBO", "read")),
            "threadgroup_exchange": (("SSBO", "read"), ("SSBO", "write"))}
MANIFEST = "artifact.json"
CHAIN_KEYS = ("mesa_revision", "nir_report_sha256", "specialized_spirv_sha256")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_bounded(path, limit):
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(0 < len(data) <= limit, f"invalid size: {path.name}")
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def shape(data, fields):
    require(isinstance(data, dict) and data.keys() == set(fields.split()), "unsupported artifact fields")


def filenames(fixture):
    require(fixture in FIXTURES, "unsupported fixture")
    return f"{fixture}.gfx1150.bin", f"{fixture}.gfx1150.s"


def validate(manifest, code, listing, register_types):
    shape(manifest, "kind schema fixture target hardware_execution native_abi code compiler arguments resources provenance")
    fixture = manifest["fixture"]
    require((manifest["kind"], manifest["schema"], manifest["target"],
             manifest["hardware_execution"]) == (KIND, 1, "gfx1150", "not_attempted") and fixture in FIXTURES,
            "unsupported artifact version, fixture or scope")
    require(manifest["native_abi"] == "not_attempted", "unsupported native ABI status")
    p, c, a, r, source = (manifest[k] for k in ("code", "compiler", "arguments", "resources", "provenance"))
    shape(p, "bytes exec_bytes sha256 exec_sha256 listing_sha256")
    shape(c, "raw_rsrc radv_rsrc allocation disassembler instruction_prefetch_distance")
    shape(c["allocation"], "sgprs vgprs lds_bytes scratch_bytes_per_wave wgp_mode float_mode mem_ordered shared_vgprs")
    shape(a, "entry_point wave_size workgroup_size user_sgprs input_sgprs input_vgprs inline_push_mask set0_sgpr")
    shape(r, "push_bytes bindings inline_push_byte_offsets")
    shape(source, "mesa_revision nir_report_sha256 specialized_spirv_sha256 compiler_report_sha256 resource_report_sha256 "
                  "fixture_manifest_sha256 register_table_sha256")
    require(all(isinstance(v, str) and len(v) == (40 if k == "mesa_revision" else 64) and
                all(ch in "0123456789abcdef" for ch in v) for k, v in source.items()), "invalid provenance hash")
    count = len(FIXTURES[fixture])
    require(a == dict(entry_point="main", wave_size=32, workgroup_size=[32, 1, 1], user_sgprs=count + 1,
                      input_sgprs=count + 2, input_vgprs=1, inline_push_mask=((1 << count) - 1) << 8,
                      set0_sgpr=0), "unexpected argument layout")
    require(r == expected_resources(fixture), "unexpected resource layout")
    lds = 128 if fixture == "threadgroup_exchange" else 0
    require(c["allocation"]["lds_bytes"] == lds and c["allocation"]["wgp_mode"] is (lds == 0),
            "unexpected LDS or WGP policy for fixture")
    require(c["raw_rsrc"] == [0, 0, 0] and isinstance(c["radv_rsrc"], list) and len(c["radv_rsrc"]) == 3 and
            all(type(v) is int and 0 <= v <= 0xffffffff for v in c["radv_rsrc"]), "invalid register words")
    require(type(p["exec_bytes"]) is int and 0 < p["exec_bytes"] <= len(code) == p["bytes"] <= 16384 and
            not (p["exec_bytes"] % 4 or len(code) % 4), "invalid code lengths")
    require((p["sha256"], p["exec_sha256"], p["listing_sha256"]) ==
            (sha(code), sha(code[:p["exec_bytes"]]), sha(listing)), "artifact bytes do not match the manifest")
    check_reference_registers({**c["allocation"], "user_sgprs": a["user_sgprs"], "exec_bytes": p["exec_bytes"],
                               "instruction_prefetch_distance": c["instruction_prefetch_distance"],
                               **{f"rsrc{i}": v for i, v in enumerate(c["radv_rsrc"], 1)}}, register_types)


def register_table():
    pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]
    regs = ROOT / pin["path"] / "src/amd/registers/gfx115.json"
    data = read_bounded(regs, 4 * 1024 * 1024)
    return pin["revision"], sha(data), json.loads(data)["register_types"]


def expected_resources(fixture="vector_add"):
    layout = FIXTURES[fixture]
    end = 32 + 4 * len(layout)
    return {"push_bytes": end, "inline_push_byte_offsets": list(range(32, end, 4)),
            "bindings": [{"set": 0, "binding": i, "metal_slot": i,
                          "descriptor": descriptor, "access": access}
                         for i, (descriptor, access) in enumerate(layout)]}


def package(compiler_dir, resource_report, output):
    comp_bytes = read_bounded(compiler_dir / "report.json", 65536)
    res_bytes = read_bounded(resource_report, 65536)
    comp, res = json.loads(comp_bytes), json.loads(res_bytes)
    fixture = comp["fixture"]
    code_name, listing_name = filenames(fixture)
    require(comp["schema"] == 1 and res["schema"] == 2 and comp["same_code"] is True and
            comp["scope"] == "same-NIR raw ACO and RADV postprocess comparison" and
            res["scope"] == "logical resources, pre-RADV descriptor ABI" and
            comp["gfx1150_codegen"] == "passed" and comp["selected_descriptor_abi_lowering"] == "passed" and
            comp["native_abi"] == "not_attempted" and
            comp["address32_hi"] == 0 and all(r["status"] == "passed" and r["fixture"] == fixture and
            r["hardware_execution"] == "not_attempted" for r in (comp, res)), "requires matched offline compiler and resource evidence")
    require(all(comp[k] == res[k] for k in CHAIN_KEYS), "resource report is from a different compiler input")
    revision, register_sha, types = register_table()
    require(comp["mesa_revision"] == revision and register_sha == comp["register_table_sha256"] and
            res["fixture_manifest_sha256"] == digest(FIXTURE_MANIFEST), "Mesa pin, register table or fixture manifest differs")
    require(check_matched_postprocess(comp, types) == comp["register_fields"],
            "decoded register fields differ from evidence")
    raw, post = comp["aco"], comp["radv_postprocessed"]
    require(res.get("static_threadgroup_bytes", 0) == post["lds_bytes"],
            "translator threadgroup memory differs from compiler LDS allocation")
    code, listing = read_bounded(compiler_dir / code_name, 16384), read_bounded(compiler_dir / listing_name, 65536)
    require(raw["code_dw"] * 4 == len(code) and raw["symbols"] == raw["constant_bytes"] == 0, "unsupported ACO buffer")
    fields = expected_resources(fixture)
    bindings = [{k: b[k] for k in ("set", "binding", "metal_slot", "descriptor", "access")} for b in res["bindings"]]
    push = [{"field": "DispatchRegion", "offset": 0, "size": 32}]
    push += [{"field": {"SlotBindOffset": {"class": "Buffer", "stage": "Kernel", "index": i}},
              "offset": offset, "size": 4} for i, offset in enumerate(fields["inline_push_byte_offsets"])]
    require(bindings == fields["bindings"] and res["push_bytes"] == fields["push_bytes"] and res["push_fields"] == push,
            "resource evidence differs")
    manifest = {
        "kind": KIND, "schema": 1, "fixture": comp["fixture"], "target": raw["target"], "hardware_execution": "not_attempted",
        "native_abi": "not_attempted",
        "code": {"bytes": len(code), "exec_bytes": raw["exec_bytes"], "sha256": raw["code_sha256"],
                 "exec_sha256": raw["exec_sha256"], "listing_sha256": raw["disassembly_sha256"]},
        "compiler": {"raw_rsrc": comp["raw_rsrc"], "radv_rsrc": [post[f"rsrc{i}"] for i in (1, 2, 3)],
                     "instruction_prefetch_distance": post["instruction_prefetch_distance"],
                     "allocation": {k: post[k] for k in ("sgprs", "vgprs", "lds_bytes", "scratch_bytes_per_wave",
                                                         "wgp_mode", "float_mode", "mem_ordered", "shared_vgprs")},
                     "disassembler": raw["disassembler"]},
        "arguments": {**{k: comp[k] for k in ("entry_point", "workgroup_size", "input_sgprs", "input_vgprs")},
                      **{k: raw[k] for k in ("wave_size", "user_sgprs", "inline_push_mask", "set0_sgpr")}},
        "resources": fields,
        "provenance": {**{k: comp[k] for k in CHAIN_KEYS}, "compiler_report_sha256": sha(comp_bytes),
                       "resource_report_sha256": sha(res_bytes), "fixture_manifest_sha256": res["fixture_manifest_sha256"],
                       "register_table_sha256": comp["register_table_sha256"]},
    }
    validate(manifest, code, listing, types)
    output.mkdir(parents=True, exist_ok=False)
    (output / code_name).write_bytes(code)
    (output / listing_name).write_bytes(listing)
    write_json(output / MANIFEST, manifest)  # Publication marker; always last.


def verify(path):
    manifest = json.loads(read_bounded(path / MANIFEST, 65536))
    code_name, listing_name = filenames(manifest["fixture"])
    require({p.name for p in path.iterdir()} == {code_name, listing_name, MANIFEST}, "missing or unexpected artifact file")
    revision, register_sha, types = register_table()
    validate(manifest, read_bounded(path / code_name, 16384), read_bounded(path / listing_name, 65536), types)
    require(manifest["provenance"]["mesa_revision"] == revision and
            manifest["provenance"]["register_table_sha256"] == register_sha and
            manifest["provenance"]["fixture_manifest_sha256"] == digest(FIXTURE_MANIFEST),
            "artifact does not match local Mesa pin, register table or fixture manifest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    create = modes.add_parser("package")
    for name in ("compiler", "resources", "output"):
        create.add_argument("--" + name, required=True, type=Path)
    modes.add_parser("verify").add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "package":
            package(args.compiler, args.resources, args.output)
            verify(args.output)
        else:
            verify(args.path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print("offline artifact verified (no execution)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
