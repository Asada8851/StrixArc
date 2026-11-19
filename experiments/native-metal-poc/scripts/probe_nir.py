#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Convert validated authored Route A fixtures to generic compute NIR, not ACO input."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

from offline import FIXTURE_SUITES, MAX_INPUT, ROOT, ROUTE_A_SCHEMA, check_metadata, check_spirv, command, digest, fixtures, write_json

MESA_BUILD = ROOT / "build/aco-mesa"
PROFILE = ROOT / "third_party/metal2vulkan/crates/metal2vulkan-validation/profiles/amd-780m-hawkpoint-radv.json"
NIR_SCHEMA = 2


def exact_fixture_rows(rows, expected):
    indexed = {row["name"]: row for row in rows}
    if len(indexed) != len(rows) or not expected or indexed.keys() != expected:
        raise ValueError("Route A fixture names must match manifest without duplicates")
    return indexed


def local_size_overrides(stage, size):
    ids = {}
    seen = set()
    for spec in stage["specialization"]["constants"]:
        spec_id = spec["id"]
        if type(spec_id) is not int or not 0 <= spec_id <= 0xffffffff or spec_id in seen:
            raise ValueError("invalid or duplicate SpecId")
        seen.add(spec_id)
        key = spec["key"]
        if isinstance(key, dict) and "LocalSize" in key:
            axis = key["LocalSize"]
            if axis not in ("X", "Y", "Z") or axis in ids or spec["size"] != 4 or spec["unread_bits"] != 0:
                raise ValueError("unsupported LocalSize specialization metadata")
            ids[axis] = spec_id
    if len(ids) != 3 or len(size) != 3 or any(type(v) is not int or not 0 < v <= 1024 for v in size):
        raise ValueError("expected three LocalSize specialization axes and positive dimensions")
    return " ".join(f"{ids[axis]}:{value}" for axis, value in zip("XYZ", size))


def check_dump(text, entry, size):
    if not re.search(r"(?m)^shader: MESA_SHADER_COMPUTE$", text):
        raise ValueError("no compute NIR dump (spirv2nir exit 0 alone is insufficient)")
    match = re.search(r"(?m)^workgroup_size: (\d+), (\d+), (\d+)$", text)
    if not match or [int(v) for v in match.groups()] != size:
        raise ValueError("NIR workgroup dimensions differ from fixture manifest")
    if not re.search(rf"(?m)^decl_function {re.escape(entry)} \(\) \(entrypoint\)$", text):
        raise ValueError("expected NIR entry point is missing")


def run_step(argv, *, memory_limit=True):
    result = command(argv, memory_limit=memory_limit)
    if result.get("truncated"):
        raise ValueError(f"{Path(argv[0]).name} output truncated")
    if result["exit"] != 0:
        raise ValueError(f"{Path(argv[0]).name} exit {result['exit']}: "
                         + result.get("error", result.get("output", "")).strip())
    return result["output"]


def run_fixture(row, evidence, source_dir, out, tool, flags):
    if any(evidence.get(k) != "passed" for k in ("translation", "metadata", "spirv_validation")):
        raise ValueError("fixture has not passed Route A")
    if evidence.get("source_sha256") != digest(ROOT / "fixtures" / row["source"]):
        raise ValueError("fixture source differs from Route A evidence")
    name = row["name"]
    spv = source_dir / f"{name}.spv"
    if spv.stat().st_size > MAX_INPUT or check_spirv(spv) != evidence.get("spirv"):
        raise ValueError("SPIR-V differs from Route A evidence or exceeds input bound")
    meta_path = source_dir / f"{name}.metadata.json"
    if meta_path.stat().st_size > MAX_INPUT:
        raise ValueError("metadata exceeds input bound")
    meta_bytes = meta_path.read_bytes()
    meta_hash = hashlib.sha256(meta_bytes).hexdigest()
    if meta_hash != evidence.get("metadata_sha256"):
        raise ValueError("metadata differs from Route A evidence")
    meta = json.loads(meta_bytes)
    check_metadata(meta)
    stage = meta["stages"][0]
    entry = stage["entry_point"]
    if not isinstance(entry, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", entry):
        raise ValueError("unsupported entry point name")
    size = row["local_size"]
    overrides = local_size_overrides(stage, size)
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        frozen = Path(scratch) / f"{name}.spv"
        # spirv-opt does not expose the UBO layout switch. Validate independently on both sides.
        run_step(["spirv-val", *flags, spv])
        run_step(["spirv-opt", "--target-env=vulkan1.2", "--skip-validation",
                  "--set-spec-const-default-value", overrides, "--freeze-spec-const",
                  "--fold-spec-const-op-composite", spv, "-o", frozen])
        run_step(["spirv-val", *flags, frozen])
        dump = run_step([tool, "--stage", "cs", "--entry", entry, frozen])
        check_dump(dump, entry, size)
        frozen_hash = digest(frozen)
        shutil.copyfile(frozen, out / f"{name}.specialized.spv")
    nir = out / f"{name}.nir.txt"
    nir.write_text(dump)
    return {"status": "passed", "entry_point": entry, "workgroup_size": size,
            "local_size_overrides": overrides, "other_specialization": "SPIR-V defaults",
            "input_sha256": evidence["spirv"]["sha256"], "metadata_sha256": meta_hash,
            "specialized_spirv_sha256": frozen_hash, "nir_sha256": digest(nir)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route-a", required=True, type=Path)
    parser.add_argument("--suite", choices=FIXTURE_SUITES, default="default")
    parser.add_argument("--output", required=True, type=Path, help="new directory; never reuse stale outputs")
    args = parser.parse_args()
    out = args.output.resolve()
    report = {"schema": NIR_SCHEMA, "scope": "generic compute NIR", "radv_lowering": "not_attempted",
              "native_abi": "not_attempted", "gfx1150_codegen": "not_attempted",
              "hardware_execution": "not_attempted", "fixtures": []}
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    try:
        pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]
        tree = ROOT / pin["path"]
        revision = run_step(["git", "-C", tree, "rev-parse", "HEAD"]).strip()
        if revision != pin["revision"] or run_step(["git", "-C", tree, "status", "--porcelain", "-uno"],
                                                    memory_limit=False).strip():
            raise ValueError("Mesa tree does not match the clean pinned revision")
        tool = MESA_BUILD / "src/compiler/spirv/spirv2nir"
        if not tool.is_file():
            raise ValueError("build spirv2nir first: ninja -C build/aco-mesa -j2 src/compiler/spirv/spirv2nir")
        source = args.route_a.resolve()
        upstream_bytes = (source / "report.json").read_bytes()
        upstream = json.loads(upstream_bytes)
        manifest = FIXTURE_SUITES[args.suite]
        manifest_hash = digest(manifest)
        if (upstream.get("schema") != ROUTE_A_SCHEMA or upstream.get("status") != "passed" or
                upstream.get("fixture_manifest_sha256") != manifest_hash):
            raise ValueError("a successful Route A schema 2 report for this manifest is required; rerun offline.py")
        fixture_rows = fixtures(manifest)
        rows = exact_fixture_rows(upstream["fixtures"], {r["name"] for r in fixture_rows})
        profile_hash = digest(PROFILE)
        profile = json.loads(PROFILE.read_text())
        device = profile["capabilities"]["device"]
        if (len(profile["profiles"]) != 1 or next(iter(profile["profiles"].values()))["capabilities"] != ["device"]
                or device["features"]["VkPhysicalDeviceVulkan12Features"]["uniformBufferStandardLayout"] is not True):
            raise ValueError("only the verified single-device 780M layout profile is supported")
        flags = ["--target-env", "vulkan1.2", "--uniform-buffer-standard-layout"]
        report.update(mesa_revision=revision, spirv2nir_sha256=digest(tool), profile_sha256=profile_hash,
                      validator_args=flags, route_a_report_sha256=hashlib.sha256(upstream_bytes).hexdigest(),
                      fixture_manifest_sha256=manifest_hash,
                      spirv_tools={t: run_step([t, "--version"]).splitlines()[0] for t in ("spirv-val", "spirv-opt")})
        for row in fixture_rows:
            name = row["name"]
            try:
                evidence = rows[name]
                if evidence["profile_sha256"] != profile_hash or evidence["validator_args"] != flags:
                    raise ValueError("Route A profile or validator options differ from supported configuration")
                result = run_fixture(row, evidence, source, out, tool, flags)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                result = {"status": "failed", "reason": str(exc)}
            report["fixtures"].append({"name": name, **result})
        report["status"] = "passed" if all(r["status"] == "passed" for r in report["fixtures"]) else "failed"
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report.update(status="failed", reason=str(exc))
    write_json(out / "report.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
