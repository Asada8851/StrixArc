#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Test a subset of RADV ingestion on the authored vector_add, not a pipeline compiler."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import sys
import tempfile

from offline import ROOT, command, digest, write_json
from probe_nir import MESA_BUILD, NIR_SCHEMA, check_dump, run_step

TARGET = "src/compiler/spirv/spirv2nir"
OBJECT = TARGET + ".p/spirv2nir.c.o"
FLAGS = ["--target-env", "vulkan1.2", "--uniform-buffer-standard-layout"]
RADV_IMPORT_SCHEMA = 2
RADV_DIR = "src/amd/vulkan/libvulkan_radeon.so.p/"
INFO_OBJECTS = [RADV_DIR + f + ".c.o" for f in ("radv_shader_info", "radv_shader_args", "radv_pipeline",
                                                "radv_shader", "nir_radv_nir_lower_io")]
AMD_COMMON = "src/amd/common/libamd_common.a"


def verify_shader_info(cases):
    common = dict(set_mask=1, candidate_push_mask=0xf00, actual_inline_mask=0xf00,
                  push_constant_size=48, wave_size=32, workgroup_size=32, num_user_sgprs=5,
                  push_upload_sgpr=-1, inline_push_sgpr=1, inline_push_count=4,
                  dynamic_offsets=0, dynamic_offset_address=0, loads_push=1, can_inline_all=1)
    expected = [dict(common, forced_indirect=i, direct_set_sgpr=-1 if i else 0,
                     indirect_table_sgpr=0 if i else -1) for i in range(2)]
    if cases != expected:
        raise ValueError("fixture shader-info or argument allocation differs from audited expectation")


def check_assembly(assembly, entry):
    if (re.findall(r"(?m)^\s*OpCapability (.+)$", assembly) != ["Shader"] or
            re.findall(r"(?m)^\s*OpMemoryModel (.+)$", assembly) != ["Logical GLSL450"] or
            re.search(r"(?m)^\s*OpExtension\b", assembly)):
        raise ValueError("unsupported SPIR-V capability, extension or memory model")
    entries = re.findall(r'(?m)^\s*OpEntryPoint\s+(\w+)\s+%\S+\s+"([^"]+)"', assembly)
    if entries != [("GLCompute", entry)]:
        raise ValueError("expected exactly one matching compute entry point")


def compile_recipe(filename, object_path):
    rows = json.loads((MESA_BUILD / "compile_commands.json").read_text())
    unit, = [r for r in rows if r["file"].endswith("/" + filename)]
    args = shlex.split(unit["command"])
    # Match the exact pinned Meson command tail before replacing the translation unit.
    if (Path(unit["directory"]).resolve() != MESA_BUILD or
            args[-9:] != ["-MD", "-MQ", object_path, "-MF", object_path + ".d", "-o", object_path,
                          "-c", unit["file"]]):
        raise ValueError("unexpected Mesa compile recipe")
    return args[:-9]


def mesa_recipe():
    commands = run_step(["ninja", "-C", MESA_BUILD, "-t", "commands", "-s", TARGET], memory_limit=False)
    link, = [cmd for line in commands.splitlines() if (cmd := shlex.split(line)) and
             cmd[1:4] == ["-o", TARGET, OBJECT]]
    if any(s in link for s in ("&&", ";", "|")):
        raise ValueError("unexpected compound link recipe")
    return compile_recipe("spirv2nir.c", OBJECT), link


def emit(argv):
    result = command(argv, cwd=MESA_BUILD, timeout=60)
    if result["exit"] != 0:
        raise ValueError(str(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nir-run", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--shader-info", action="store_true", help="measure actual fixture shader info and argument allocation")
    args = parser.parse_args()
    out = args.output.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    report = {"schema": RADV_IMPORT_SCHEMA, "scope": "RADV address formats and selected explicit IO only",
              "status": "failed", "full_radv_lowering": "not_attempted", "native_abi": "not_attempted",
              "gfx1150_codegen": "not_attempted", "hardware_execution": "not_attempted"}
    if args.shader_info:
        report.update(scope="restricted vector_add shader info and argument allocation", schema=1)
    try:
        pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]
        git = ["git", "-C", ROOT / pin["path"]]
        if (run_step([*git, "rev-parse", "HEAD"]).strip() != pin["revision"] or
                run_step([*git, "status", "--porcelain", "-uno"], memory_limit=False).strip()):
            raise ValueError("expected a clean pinned Mesa tree")
        prior_bytes = (args.nir_run / "report.json").read_bytes()
        prior = json.loads(prior_bytes)
        vector, = [row for row in prior["fixtures"] if row["name"] == "vector_add"]
        if (prior["schema"] != NIR_SCHEMA or prior["status"] != "passed" or prior["mesa_revision"] != pin["revision"] or
                prior["validator_args"] != FLAGS or vector["status"] != "passed" or vector["workgroup_size"] != [32, 1, 1]):
            raise ValueError("expected successful pinned vector_add preflight")
        source = args.nir_run / "vector_add.specialized.spv"
        if not 20 <= source.stat().st_size < 16384 or digest(source) != vector["specialized_spirv_sha256"]:
            raise ValueError("specialized input differs from preflight or exceeds probe bounds")
        compile_args, link = mesa_recipe()
        with tempfile.TemporaryDirectory(dir=out) as temp:
            local = Path(temp) / source.name
            local.write_bytes(source.read_bytes())
            if digest(local) != vector["specialized_spirv_sha256"]:
                raise ValueError("input changed during copy")
            run_step(["spirv-val", *FLAGS, local])
            # Shader capability and Logical GLSL450 only; extensions are out of scope.
            assembly = run_step(["spirv-dis", local])
            check_assembly(assembly, vector["entry_point"])
            obj, exe = Path(temp) / "probe.o", out / "radv_import"
            helper = ROOT / "aco_probe/radv_import.c"
            defines = ["-DSTRIX_PROBE_SHADER_INFO"] if args.shader_info else []
            emit([*compile_args, *defines, "-o", obj, "-c", helper])
            if args.shader_info:
                emit(["ninja", "-j2", TARGET, *INFO_OBJECTS, AMD_COMMON])
                info_obj = Path(temp) / "info.o"
                info_source = ROOT / "aco_probe/radv_shader_info.c"
                emit([*compile_recipe("radv_shader_info.c", INFO_OBJECTS[0]), "-o", info_obj, "-c", info_source])
                report.update(info_source_sha256=digest(info_source),
                              mesa_object_sha256={p: digest(MESA_BUILD / p) for p in [*INFO_OBJECTS, AMD_COMMON]})
                start = link.index("-Wl,--start-group")
                emit([link[0], "-Wl,--gc-sections", "-o", exe, obj, info_obj, *INFO_OBJECTS,
                      *link[4:start + 1], AMD_COMMON, *link[start + 1:]])
            else:
                emit([link[0], "-o", exe, obj, *link[4:]])
            exe_sha = digest(exe)
            dump = run_step([exe, local, vector["entry_point"]])
        if args.shader_info:
            report["cases"] = json.loads(dump)
            verify_shader_info(report["cases"])
            report["wave_size_policy"] = "explicit wave32, not RADV selection"
        else:
            check_dump(dump, vector["entry_point"], vector["workgroup_size"])
            ops = ["load_ubo", "load_ssbo", "store_ssbo", "load_push_constant"]
            counts = {op: len(re.findall(rf"@{op}\b", dump)) for op in ops}
            if not all(counts.values()):
                raise ValueError(f"expected explicit buffer/push operations: {counts}")
            path = out / "vector_add.radv-import.nir.txt"
            path.write_text(dump)
            report.update(nir_sha256=digest(path), explicit_io=counts)
        report.update(status="passed", mesa_revision=pin["revision"],
                      helper_source_sha256=digest(helper), validator_args=FLAGS,
                      fixture="vector_add", helper_sha256=exe_sha,
                      nir_report_sha256=hashlib.sha256(prior_bytes).hexdigest(),
                      specialized_spirv_sha256=vector["specialized_spirv_sha256"],
                      entry_point=vector["entry_point"], workgroup_size=vector["workgroup_size"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report["reason"] = str(exc)
    write_json(out / "report.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
