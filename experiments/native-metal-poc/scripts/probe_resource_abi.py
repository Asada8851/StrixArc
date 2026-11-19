#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare vector_add translator resources with explicit NIR, before AMD ABI lowering."""
import argparse
import json
from pathlib import Path
import re
import sys
from compiler_fixtures import LDS_BYTES, LAYOUTS, suite_for

from offline import FIXTURE_SUITES, ROOT, ROUTE_A_SCHEMA, check_metadata, digest, fixtures, write_json
from probe_nir import NIR_SCHEMA, check_dump
from probe_radv_import import RADV_IMPORT_SCHEMA


def require(condition, message):
    if not condition:
        raise ValueError(message)


def slot_index(slot):
    require(slot["class"] == "Buffer" and slot["stage"] == "Kernel", "expected compute buffer slot")
    return slot["index"]


def compare_resources(meta, nir, fixture):
    check_metadata(meta)
    check_dump(nir, meta["stages"][0]["entry_point"], fixture["local_size"])
    layout, interface = meta["layout"], meta["interface"]
    expected = {row["index"]: row["access"] for row in fixture["buffers"]}
    slots = {}
    for slot, payload in interface["slots"]:
        index = slot_index(slot)
        require(index in expected and index not in slots, "unexpected or duplicate Metal slot")
        buf = payload["Buffer"]
        access = expected[index]
        require(buf["access"] == {"read": access == "read", "write": access == "write"},
                "Metal slot access does not match fixture")
        slots[index] = buf["form"]["Descriptor"]
    require(slots.keys() == expected.keys(), "missing Metal slot")

    descriptor_set, = layout["sets"]
    require(descriptor_set["set"] == 0 and descriptor_set["flags"] == 0, "unsupported descriptor set")
    bindings, used_slots = {}, set()
    for b in descriptor_set["bindings"]:
        index = slot_index(b["source"]["Buffer"])
        binding = b["binding"]
        require(index not in used_slots and binding not in bindings, "duplicate slot or binding")
        require((b["count"], b["variables"], b["flags"], b["stages"]) == (1, 1, 0, 32),
                "unsupported descriptor layout")
        require(b["immutable_sampler"] is None and b["immutable_samplers"] == [], "unexpected immutable sampler")
        if slots[index] == "UniformWords" and b["ty"] == 6 and expected[index] == "read":
            descriptor, resource = "UBO", "UBO"
        elif slots[index] == "Storage" and b["ty"] == 7:
            descriptor, resource = "SSBO", "RO-SSBO" if expected[index] == "read" else "RW-SSBO"
        else:
            raise ValueError("unsupported descriptor form/type/access")
        bindings[binding] = {"set": 0, "binding": binding, "metal_slot": index,
                             "descriptor": descriptor, "nir_resource": resource, "access": expected[index]}
        used_slots.add(index)
    require(used_slots == set(expected), "missing descriptor binding")
    indexed = re.findall(r"@vulkan_resource_index \([^\n]*\) \(desc_set=(\d+), binding=(\d+), "
                         r"desc_type=([\w-]+), resource_type=([\w-]+)\)", nir)
    observed = sorted((int(s), int(b), d, r) for s, b, d, r in indexed)
    wanted = sorted((b["set"], b["binding"], b["descriptor"], b["nir_resource"]) for b in bindings.values())
    require(observed == wanted and nir.count("@vulkan_resource_index") == len(wanted),
            "NIR descriptor indices/types differ from metadata")

    push, = layout["push_constants"]
    push_interface, = interface["push"]
    require(push["offset"] == 0 and push["stages"] == 32 and push["size"] > 0 and
            push_interface["push_range"] == [0, push["size"]] and push_interface["stage"] == "Kernel",
            "unsupported push layout")
    fields, bind_offsets, end = [], set(), 0
    dispatch_region = False
    for field in sorted(push_interface["fields"], key=lambda f: f["loc"]["Push"]["offset"]):
        offset, size = field["loc"]["Push"]["offset"], field["size"]
        require(offset == end and size > 0 and size % 4 == 0, "noncontiguous or unaligned push layout")
        key = field["field"]
        if key == "DispatchRegion":
            require(offset == 0 and size == 32, "unexpected dispatch region layout")
            dispatch_region = True
        else:
            index = slot_index(key["SlotBindOffset"])
            require(index in expected and index not in bind_offsets and size == 4, "invalid slot bind offset")
            bind_offsets.add(index)
        end = offset + size
        fields.append({"offset": offset, "size": size, "field": key})
    require(dispatch_region and end == push["size"] and bind_offsets == set(expected), "incomplete push layout")
    # Alignment residues identify offsets only within this bounded range, not general SSA values.
    loads = re.findall(r"(?m)^\s*32(?:x(\d+))?\s+%\d+ = @load_push_constant \([^\n]*\) "
                       r"\(base=(\d+), access=none, range=(\d+), align_mul=(\d+), align_offset=(\d+)\)", nir)
    accesses = []
    for lanes, base, span, align, offset in loads:
        base, span, align, offset = map(int, (base, span, align, offset))
        size = int(lanes or 1) * 4
        require(base == 0 and span == end and align >= end and offset + size <= end and
                any(f["offset"] <= offset and offset + size <= f["offset"] + f["size"] for f in fields),
                "NIR push load cannot be mapped inside one field")
        accesses.append({"offset": offset, "size": size})
    require(len(accesses) == nir.count("@load_push_constant") and
            sorted(a["offset"] for a in accesses) == [f["offset"] for f in fields],
            "NIR push load starts differ from metadata fields")
    return {"bindings": sorted(bindings.values(), key=lambda b: b["binding"]),
            "nir_push_offset_evidence": "alignment residue within declared range",
            "push_bytes": end, "push_fields": fields, "nir_push_loads": sorted(accesses, key=lambda a: a["offset"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("route-a", "nir-run", "radv-run", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--fixture", choices=LAYOUTS, default="vector_add")
    args = parser.parse_args()
    manifest = FIXTURE_SUITES[suite_for(args.fixture)]
    try:
        args.output.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    report = {"schema": 1, "fixture": args.fixture, "scope": "logical resources, pre-RADV descriptor ABI",
              "status": "failed", "descriptor_offsets": None, "user_sgprs": None,
              "gfx1150_codegen": "not_attempted", "hardware_execution": "not_attempted"}
    try:
        route, preflight, radv = [json.loads((p / "report.json").read_text())
                                  for p in (args.route_a, args.nir_run, args.radv_run)]
        require(all(r["schema"] == schema and r["status"] == "passed" for r, schema in
                    zip((route, preflight, radv), (ROUTE_A_SCHEMA, NIR_SCHEMA, RADV_IMPORT_SCHEMA))),
                "expected three successful input reports")
        fixture, = [row for row in fixtures(manifest) if row["name"] == args.fixture]
        source, = [row for row in route["fixtures"] if row["name"] == fixture["name"]]
        generic, = [row for row in preflight["fixtures"] if row["name"] == fixture["name"]]
        meta_path = args.route_a / f"{args.fixture}.metadata.json"
        nir_path = args.radv_run / f"{args.fixture}.radv-import.nir.txt"
        meta_sha, nir_sha = digest(meta_path), digest(nir_path)
        mesa_pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]["revision"]
        require(all(source[k] == "passed" for k in ("translation", "metadata", "spirv_validation")) and
                generic["status"] == "passed" and source["source_sha256"] == digest(ROOT / "fixtures" / fixture["source"]) and
                preflight["route_a_report_sha256"] == digest(args.route_a / "report.json") and
                route["fixture_manifest_sha256"] == preflight["fixture_manifest_sha256"] == digest(manifest) and
                generic["input_sha256"] == source["spirv"]["sha256"] and
                meta_sha == generic["metadata_sha256"] == source["metadata_sha256"] and
                radv["fixture"] == fixture["name"] and
                radv["nir_report_sha256"] == digest(args.nir_run / "report.json") and
                radv["helper_sha256"] == digest(args.radv_run / "radv_import") and
                preflight["mesa_revision"] == radv["mesa_revision"] == mesa_pin and
                generic["specialized_spirv_sha256"] == radv["specialized_spirv_sha256"] and
                generic["entry_point"] == radv["entry_point"] and
                generic["workgroup_size"] == radv["workgroup_size"] == fixture["local_size"] and nir_sha == radv["nir_sha256"],
                "artifact chain does not match")
        meta = json.loads(meta_path.read_text())
        require(meta["stages"][0]["entry_point"] == radv["entry_point"], "metadata entry point mismatch")
        lds_bytes = meta["metal_info"]["static_threadgroup_memory_length"]
        require(lds_bytes == LDS_BYTES.get(args.fixture, 0),
                "unexpected static threadgroup memory length")
        report.update(compare_resources(meta, nir_path.read_text(), fixture),
                      status="passed", schema=2, metadata_sha256=meta_sha, nir_sha256=nir_sha,
                      static_threadgroup_bytes=lds_bytes,
                      mesa_revision=radv["mesa_revision"], fixture_manifest_sha256=digest(manifest),
                      nir_report_sha256=radv["nir_report_sha256"],
                      specialized_spirv_sha256=radv["specialized_spirv_sha256"])
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        report["reason"] = str(exc)
    write_json(args.output / "report.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
