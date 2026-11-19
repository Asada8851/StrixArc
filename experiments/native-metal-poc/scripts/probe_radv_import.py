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

from compiler_fixtures import LDS_BYTES, LAYOUTS, group_for, suite_for
from offline import FIXTURE_SUITES, ROOT, command, digest, write_json
from probe_nir import MESA_BUILD, NIR_SCHEMA, check_dump, run_step

TARGET = "src/compiler/spirv/spirv2nir"
OBJECT = TARGET + ".p/spirv2nir.c.o"
FLAGS = ["--target-env", "vulkan1.2", "--uniform-buffer-standard-layout"]
RADV_IMPORT_SCHEMA = 2
RADV_DIR = "src/amd/vulkan/libvulkan_radeon.so.p/"
INFO_OBJECTS = [RADV_DIR + f + ".c.o" for f in ("radv_shader_info", "radv_shader_args", "radv_pipeline",
                                                "radv_shader", "nir_radv_nir_lower_io")]
AMD_COMMON = "src/amd/common/libamd_common.a"
ABI_OBJECTS = [RADV_DIR + f + ".c.o" for f in ("nir_radv_nir_lower_descriptors", "nir_radv_nir_lower_abi")]
ACO = "src/amd/compiler/libaco.a"
REFERENCE_OBJECTS = [RADV_DIR + f + ".c.o" for f in (
    "radv_pipeline_compute", "radv_pipeline_cache", "tools_radv_debug", "nir_radv_nir_opt_tid_function",
    "nir_radv_nir_lower_fs_intrinsics", "nir_radv_nir_lower_cooperative_matrix", "nir_radv_nir_lower_printf",
    "nir_radv_nir_lower_vs_inputs", "nir_radv_nir_rt_stage_functions", "nir_radv_nir_lower_immediate_samplers",
    "nir_radv_nir_lower_intrinsics_early", "nir_radv_nir_lower_ray_queries", "nir_radv_nir_lower_primitive_shading_rate",
    "tools_radv_debug_nir", "radv_sampler", "nir_radv_nir_rt_common", "nir_radv_nir_rt_traversal_shader",
)]
REFERENCE_LIBS = ["src/vulkan/runtime/libvulkan_runtime.a", "src/vulkan/runtime/libvulkan_lite_runtime.a",
                  "src/vulkan/util/libvulkan_util.a"]


def check_lds_disassembly(text, fixture):
    exchange = (r"(?ms)^\s*buffer_load_\w+.*?^\s*ds_(?:write|store)_b32\b.*?"
                r"^\s*ds_(?:read|load)_b32\b.*?^\s*s_waitcnt[^\n]*lgkmcnt\(0\).*?"
                r"^\s*buffer_store_\w+")
    if not re.search(exchange, text):
        raise ValueError("expected ordered LDS exchange and wait before the output store")
    ops = [line.split("//", 1)[0].strip() for line in text.splitlines()]
    barriers = [i for i, op in enumerate(ops) if re.match(r"s_barrier\b", op)]
    if fixture == "threadgroup_cross_wave":
        stores = [i for i, op in enumerate(ops) if re.match(r"ds_(?:write|store)_b32\b", op)]
        loads = [i for i, op in enumerate(ops) if re.match(r"ds_(?:read|load)_b32\b", op)]
        if (len(stores) != 1 or len(loads) != 1 or len(barriers) != 1 or
                not stores[0] < barriers[0] < loads[0] or any(
                    re.match(r"s_barrier_(?:signal|wait)\b", op) for op in ops)):
            raise ValueError("expected inter-wave barrier between LDS store and load")
        def release_wait(op):
            if re.match(r"s_waitcnt\s+.*\blgkmcnt\(0\)", op):
                return True
            match = re.fullmatch(r"s_waitcnt_depctr\s+(.*)", op)
            if not match:
                return False
            operand = match[1]
            if re.fullmatch(r"0x[0-9a-fA-F]{1,4}", operand):
                return (int(operand, 16) & 0x1c) == 0  # gfx11 vm_vsrc: bits [4:2]
            return bool(re.search(r"\bvm_vsrc\(0\)", operand))
        if not any(release_wait(op) for op in ops[stores[0] + 1:barriers[0]]):
            raise ValueError("expected LDS release wait before inter-wave barrier")
    elif barriers:
        raise ValueError("unexpected hardware workgroup barrier for single wave")


def verify_code(record, out, *, reference=False, fixture="vector_add"):
    bindings = len(LAYOUTS[fixture])
    code = bytes.fromhex(record.pop("machine_code_hex"))
    length = record["exec_bytes"]
    if not (0 < length <= len(code) == record["code_dw"] * 4 <= 16384 and length % 4 == 0 and
            (record["wave_size"], record["symbols"], record["constant_bytes"]) == (32, 0, None if reference else 0) and
            (record["user_sgprs"], record["set0_sgpr"], record["inline_push_mask"]) ==
            (bindings + 1, 0, ((1 << bindings) - 1) << 8)):
        raise ValueError("unexpected ACO output or shader argument metadata")
    # Wrap the raw bytes without assembling instructions: llvm-mc --show-encoding
    # re-encodes the mnemonic and can canonicalize bits from the original input.
    with tempfile.TemporaryDirectory(dir=out) as temp:
        obj = Path(temp) / "decode.o"
        lines = [".text"] + [".byte " + ",".join(map(str, code[i:i + 4])) for i in range(0, length, 4)]
        wrapped = command(["llvm-mc", "--filetype=obj", "--triple=amdgcn-amd-amdhsa", "--mcpu=gfx1150",
                           "-o", obj], stdin_data=("\n".join(lines) + "\n").encode())
        if wrapped["exit"] != 0 or wrapped.get("output"):
            raise ValueError(f"LLVM byte wrapper failed: {wrapped}")
        result = command(["llvm-objdump", "-d", "--mcpu=gfx1150", "--mattr=+wavefrontsize32,-wavefrontsize64", obj])
        text = result.get("output", "").replace(str(obj), f"{fixture}.gfx1150 (temporary ELF wrapper)").strip() + "\n"
    decoded = bytearray()
    for address, words in re.findall(r"(?m)//[ \t]+([0-9A-Fa-f]+):[ \t]+"
                                     r"([0-9A-Fa-f]{8}(?:[ \t]+[0-9A-Fa-f]{8})*)"
                                     r"(?:[ \t]+<[^>]+>)?[ \t]*$", text):
        if int(address, 16) != len(decoded):
            raise ValueError("non-contiguous gfx1150 disassembly")
        for word in words.split():
            decoded.extend(int(word, 16).to_bytes(4, "little"))
    if (result["exit"] != 0 or result.get("truncated") or re.search(r"(?im)\b(?:warning|error):", text) or
            decoded != code[:length] or "<unknown>" in text or not re.search(r"(?m)^\s*s_endpgm\b", text) or
            len(re.findall(r"(?m)^\s*(?:s_)?buffer_load_\w+", text)) != bindings - 1 or
            len(re.findall(r"(?m)^\s*buffer_store_\w+", text)) != 1):
        raise ValueError(f"gfx1150 disassembly did not validate: {text}")
    if record["lds_bytes"] != LDS_BYTES.get(fixture, 0) or record["wgp_mode"] is not (fixture not in LDS_BYTES):
        raise ValueError("unexpected LDS or WGP policy")
    if fixture in LDS_BYTES:
        check_lds_disassembly(text, fixture)
    decoder = run_step(["llvm-objdump", "--version"]).splitlines()[1].strip()
    binary = out / f"{fixture}.gfx1150.bin"
    listing = out / f"{fixture}.gfx1150.s"
    binary.write_bytes(code)
    listing.write_text(text)
    return {**record, "target": "gfx1150", "code_sha256": digest(binary),
            "exec_sha256": hashlib.sha256(code[:length]).hexdigest(), "disassembly_sha256": digest(listing),
            "disassembler": decoder}


def check_reference_registers(record, register_types):
    fields = {}
    for i in (1, 2, 3):
        value = record[f"rsrc{i}"]
        desc = register_types[f"COMPUTE_PGM_RSRC{i}"]["fields"]
        fields.update((f["name"], (value >> f["bits"][0]) & ((1 << (f["bits"][1] - f["bits"][0] + 1)) - 1))
                      for f in desc)
    expected = {"VGPRS": (record["vgprs"] - 1) // 8, "SGPRS": 0, "USER_SGPR": record["user_sgprs"],
                "WGP_MODE": int(record["wgp_mode"]), "SCRATCH_EN": int(record["scratch_bytes_per_wave"] > 0),
                "LDS_SIZE": ((record["lds_bytes"] + 1023) // 1024) * 2,
                "TRAP_PRESENT": 0, "TGID_X_EN": 1, "TGID_Y_EN": 0, "TGID_Z_EN": 0,
                "TIDIG_COMP_CNT": 0, "TG_SIZE_EN": 0, "FLOAT_MODE": record["float_mode"],
                "MEM_ORDERED": record["mem_ordered"], "SHARED_VGPR_CNT": record["shared_vgprs"] // 8,
                "INST_PREF_SIZE": (record["exec_bytes"] + 127) // 128}
    if record["instruction_prefetch_distance"] != 0 or record["lds_bytes"] not in (0, *LDS_BYTES.values()) or any(fields[k] != v for k, v in expected.items()):
        raise ValueError(f"unexpected gfx1150 reference configuration: {fields}")
    return fields


def check_matched_postprocess(result, register_types):
    raw, post = result["aco"], result["radv_postprocessed"]
    if result["same_code"] is not True:
        raise ValueError("postprocess comparison requires identical code and executable size")
    if (post["sgprs"] != max(raw["sgprs"], result["input_sgprs"] + 5) or
            post["vgprs"] != max(raw["vgprs"], result["input_vgprs"])):
        raise ValueError("postprocess register counts disagree with RADV argument floors")
    for key in ("lds_bytes", "scratch_bytes_per_wave", "wgp_mode", "float_mode", "mem_ordered", "shared_vgprs"):
        if raw[key] != post[key]:
            raise ValueError(f"unexpected postprocess change: {key}")
    return check_reference_registers({**raw, **post}, register_types)


def verify_shader_info(cases):
    common = dict(set_mask=1, candidate_push_mask=0xf00, actual_inline_mask=0xf00,
                  push_constant_size=48, wave_size=32, workgroup_size=32, num_user_sgprs=5,
                  push_upload_sgpr=-1, inline_push_sgpr=1, inline_push_count=4,
                  dynamic_offsets=0, dynamic_offset_address=0, loads_push=1, can_inline_all=1)
    expected = [dict(common, forced_indirect=i, direct_set_sgpr=-1 if i else 0,
                     indirect_table_sgpr=0 if i else -1) for i in range(2)]
    if cases != expected:
        raise ValueError("fixture shader-info or argument allocation differs from audited expectation")


def check_assembly(assembly, entry, fixture="vector_add"):
    extensions = ['"SPV_KHR_maximal_reconvergence"'] if fixture in LDS_BYTES else []
    if (re.findall(r"(?m)^\s*OpCapability (.+)$", assembly) != ["Shader"] or
            re.findall(r"(?m)^\s*OpMemoryModel (.+)$", assembly) != ["Logical GLSL450"] or
            re.findall(r"(?m)^\s*OpExtension (.+)$", assembly) != extensions):
        raise ValueError("unsupported SPIR-V capability, extension or memory model")
    entries = re.findall(r'(?m)^\s*OpEntryPoint\s+(\w+)\s+%\S+\s+"([^"]+)"', assembly)
    if entries != [("GLCompute", entry)]:
        raise ValueError("expected exactly one matching compute entry point")
    if fixture in LDS_BYTES and not re.search(
            r"(?m)^\s*OpExecutionMode %\S+ MaximallyReconvergesKHR\s*$", assembly):
        raise ValueError("expected maximal reconvergence execution mode")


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
    parser.add_argument("--fixture", choices=LAYOUTS, default="vector_add")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--shader-info", action="store_true", help="measure actual fixture shader info and argument allocation")
    mode.add_argument("--lower-abi", action="store_true", help="test selected descriptor and ABI lowering passes")
    mode.add_argument("--aco", action="store_true", help="compile restricted direct vector_add offline")
    mode.add_argument("--postprocess", action="store_true", help="compare raw ACO and RADV on cloned NIR")
    mode.add_argument("--radv-reference", action="store_true", help="call pinned radv_compile_cs offline")
    args = parser.parse_args()
    fixture = args.fixture
    if fixture != "vector_add" and (args.shader_info or args.radv_reference):
        parser.error(f"{fixture} is not supported by --shader-info or --radv-reference yet")
    out = args.output.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    report = {"schema": RADV_IMPORT_SCHEMA, "scope": "RADV address formats and selected explicit IO only",
              "status": "failed", "full_radv_lowering": "not_attempted", "native_abi": "not_attempted",
              "gfx1150_codegen": "not_attempted", "hardware_execution": "not_attempted"}
    codegen = args.aco or args.postprocess or args.radv_reference
    lower = args.lower_abi or args.aco or args.postprocess
    extended = args.shader_info or lower or args.radv_reference
    objects = INFO_OBJECTS + (ABI_OBJECTS if lower or args.radv_reference else [])
    archives = [ACO, AMD_COMMON] if codegen else [AMD_COMMON]
    if args.radv_reference:
        objects += REFERENCE_OBJECTS
        archives += REFERENCE_LIBS
    if args.shader_info:
        report.update(scope="restricted vector_add shader info and argument allocation", schema=1)
    if args.lower_abi:
        report.update(scope=f"restricted {fixture} descriptor and ABI lowering", schema=1)
    if args.aco:
        report.update(scope=f"restricted {fixture} direct offline ACO code generation", schema=1,
                      gfx1150_codegen="failed")
    if args.radv_reference:
        report.update(scope="stock radv_compile_cs with offline target model", schema=1, gfx1150_codegen="failed")
    if args.postprocess:
            report.update(scope="same-NIR raw ACO and RADV postprocess comparison", schema=1, gfx1150_codegen="failed")
    try:
        pin = json.loads((ROOT / "dependencies.lock.json").read_text())["projects"]["mesa"]
        git = ["git", "-C", ROOT / pin["path"]]
        if (run_step([*git, "rev-parse", "HEAD"]).strip() != pin["revision"] or
                run_step([*git, "status", "--porcelain", "-uno"], memory_limit=False).strip()):
            raise ValueError("expected a clean pinned Mesa tree")
        prior_bytes = (args.nir_run / "report.json").read_bytes()
        prior = json.loads(prior_bytes)
        vector, = [row for row in prior["fixtures"] if row["name"] == fixture]
        if (prior["schema"] != NIR_SCHEMA or prior["status"] != "passed" or prior["mesa_revision"] != pin["revision"] or
                prior["validator_args"] != FLAGS or vector["status"] != "passed" or vector["workgroup_size"] != group_for(fixture) or
                prior["fixture_manifest_sha256"] != digest(FIXTURE_SUITES[suite_for(fixture)])):
            raise ValueError(f"expected successful pinned {fixture} preflight")
        source = args.nir_run / f"{fixture}.specialized.spv"
        if not 20 <= source.stat().st_size < 16384 or digest(source) != vector["specialized_spirv_sha256"]:
            raise ValueError("specialized input differs from preflight or exceeds probe bounds")
        compile_args, link = mesa_recipe()
        with tempfile.TemporaryDirectory(dir=out) as temp:
            local = Path(temp) / source.name
            local.write_bytes(source.read_bytes())
            if digest(local) != vector["specialized_spirv_sha256"]:
                raise ValueError("input changed during copy")
            run_step(["spirv-val", *FLAGS, local])
            # Shader capability and Logical GLSL450 only; fixture-specific extension allowlist.
            assembly = run_step(["spirv-dis", local])
            check_assembly(assembly, vector["entry_point"], fixture)
            obj, exe = Path(temp) / "probe.o", out / "radv_import"
            helper = ROOT / "aco_probe/radv_import.c"
            defines = ["-DSTRIX_PROBE_SHADER_INFO"] if extended else []
            if args.radv_reference:
                defines = ["-DSTRIX_PROBE_RADV_REFERENCE"]
            emit([*compile_args, *defines, "-o", obj, "-c", helper])
            if extended:
                emit(["ninja", "-j2", TARGET, *objects, *archives])
                info_obj = Path(temp) / "info.o"
                info_source = ROOT / ("aco_probe/radv_reference.c" if args.radv_reference else "aco_probe/radv_shader_info.c")
                abi_define = ["-DSTRIX_PROBE_LOWER_ABI"] if lower else []
                if fixture == "buffer_fill":
                    abi_define += ["-DSTRIX_PROBE_BUFFER_FILL"]
                if fixture in LDS_BYTES:
                    abi_define += ["-DSTRIX_PROBE_THREADGROUP"]
                if fixture == "threadgroup_cross_wave":
                    abi_define += ["-DSTRIX_PROBE_CROSS_WAVE"]
                if args.aco or args.postprocess:
                    abi_define += ["-DSTRIX_PROBE_ACO"]
                if args.postprocess:
                    abi_define += ["-DSTRIX_PROBE_POSTPROCESS"]
                emit([*compile_recipe("radv_shader_info.c", INFO_OBJECTS[0]), *abi_define, "-o", info_obj, "-c", info_source])
                report.update(info_source_sha256=digest(info_source),
                              mesa_object_sha256={p: digest(MESA_BUILD / p) for p in [*objects, *archives]})
                start = link.index("-Wl,--start-group")
                extras = ["-lelf"] if args.radv_reference or args.postprocess else []
                emit([link[0], "-Wl,--gc-sections", "-o", exe, obj, info_obj, *objects,
                      *link[4:start + 1], *archives, *extras, *link[start + 1:]])
            else:
                emit([link[0], "-o", exe, obj, *link[4:]])
            exe_sha = digest(exe)
            dump = run_step([exe, local, vector["entry_point"]])
        if codegen:
            record = json.loads(dump)
            if args.radv_reference or args.postprocess:
                regs = ROOT / pin["path"] / "src/amd/registers/gfx115.json"
                types = json.loads(regs.read_text())["register_types"]
                report["register_table_sha256"] = digest(regs)
                if args.postprocess:
                    report["register_fields"] = check_matched_postprocess(record, types)
                    report.update({k: v for k, v in record.items() if k != "aco"})
                    record = record["aco"]
                else:
                    report["register_fields"] = check_reference_registers(record, types)
            report.update(aco=verify_code(record, out, reference=args.radv_reference, fixture=fixture), gfx1150_codegen="passed",
                          selected_descriptor_abi_lowering="passed", address32_hi=0,
                          address32_hi_policy="synthetic, no GPU VA assigned",
                          wave_size_policy="explicit wave32, not RADV selection")
            if args.radv_reference:
                report.update(full_radv_lowering="passed", configuration="RADV postprocessed, no device or launch",
                              selected_descriptor_abi_lowering="not_separately_checked",
                              wave_size_policy="RADV required wave32 stage key")
        elif args.lower_abi:
            names = re.findall(r"(?m)^=== (\w+) ===$", dump)
            if names != ["direct", "forced_indirect"]:
                raise ValueError("missing direct or forced-indirect lowered NIR")
            path = out / f"{fixture}.lowered.nir.txt"
            path.write_text(dump)
            report.update(nir_sha256=digest(path), wave_size_policy="explicit wave32, not RADV selection",
                          checked_variants=names, selected_descriptor_abi_lowering="passed",
                          address32_hi=0, address32_hi_policy="synthetic, no GPU VA assigned")
        elif args.shader_info:
            report["cases"] = json.loads(dump)
            verify_shader_info(report["cases"])
            report["wave_size_policy"] = "explicit wave32, not RADV selection"
        else:
            check_dump(dump, vector["entry_point"], vector["workgroup_size"])
            ops = ["load_ubo", "load_ssbo", "store_ssbo", "load_push_constant"]
            counts = {op: len(re.findall(rf"@{op}\b", dump)) for op in ops}
            expected = {"vector_add": (1, 2, 1, 5), "buffer_fill": (2, 0, 1, 4),
                        **dict.fromkeys(LDS_BYTES, (0, 1, 1, 3))}[fixture]
            if tuple(counts.values()) != expected:
                raise ValueError(f"expected explicit buffer/push operations: {counts}")
            path = out / f"{fixture}.radv-import.nir.txt"
            path.write_text(dump)
            report.update(nir_sha256=digest(path), explicit_io=counts)
        report.update(status="passed", mesa_revision=pin["revision"],
                      helper_source_sha256=digest(helper), validator_args=FLAGS,
                      fixture=fixture, helper_sha256=exe_sha,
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
