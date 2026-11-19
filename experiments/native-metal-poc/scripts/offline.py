#!/usr/bin/env python3
"""Host-only authored-fixture lab. Never imports a GPU runtime or submits work."""
# SPDX-License-Identifier: MIT
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TARGET = "gfx1150"
MAX_INPUT = 64 * 1024 * 1024
FIXTURE_MANIFEST = ROOT / "fixtures/manifest.json"
FIXTURE_SUITES = {"default": FIXTURE_MANIFEST, "cross-wave": ROOT / "fixtures/cross-wave.json"}
ROUTE_A_SCHEMA = 2


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        pending = Path(temp) / path.name
        pending.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
        pending.replace(path)


def normalize_output(value, scratch):
    """Keep per-attempt scratch names out of structured reports."""
    if isinstance(value, str):
        return value.replace(str(scratch), "<scratch>").replace(str(ROOT), "<lab>")
    if isinstance(value, dict):
        return {k: normalize_output(v, scratch) for k, v in value.items()}
    return value


def command(argv, timeout=20, memory_limit=False, cwd=None, stdin_data=None):
    """Bounded child process group; build/translation output is not a result oracle."""
    env = dict(os.environ)
    env["TMPDIR"] = str(ROOT / "build" / "tmp")
    env["METAL2VULKAN_REPRO_DIR"] = str(ROOT / "build" / "repros")
    Path(env["TMPDIR"]).mkdir(parents=True, exist_ok=True)
    def limit():
        # Conservative virtual-address-space bound; not a portable RSS monitor.
        resource.setrlimit(resource.RLIMIT_AS, (500 * 1024 * 1024, 500 * 1024 * 1024))
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as input_file:
        if stdin_data is not None:
            input_file.write(stdin_data)
            input_file.seek(0)
        try:
            proc = subprocess.Popen([str(x) for x in argv], stdout=output,
                                    stderr=subprocess.STDOUT, env=env, start_new_session=True,
                                    preexec_fn=limit if memory_limit else None, cwd=cwd,
                                    stdin=input_file if stdin_data is not None else None)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"exit": None, "error": str(exc)}
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return {"exit": None, "error": "timeout"}
        output.seek(0)
        data = output.read(65537)
        result = {"exit": proc.returncode, "output": data[:65536].decode("utf-8", "replace")}
        if len(data) > 65536:
            result["truncated"] = True
        return result


def fixtures(manifest=FIXTURE_MANIFEST):
    data = json.loads(manifest.read_text())
    if data.get("schema") != 1:
        raise ValueError("unsupported fixture schema")
    names = set()
    for row in data["fixtures"]:
        if not row["name"].replace("_", "").isalnum() or row["name"] in names:
            raise ValueError("unsafe or duplicate fixture name")
        names.add(row["name"])
        source = ROOT / "fixtures" / row["source"]
        if source.resolve().parent != (ROOT / "fixtures").resolve() or not source.is_file():
            raise ValueError("fixture source must be local")
    return data["fixtures"]


def doctor():
    found = {}
    for name in ("python3", "cargo", "rustc", "meson", "ninja", "cc", "c++", "spirv-val", "spirv-as", "xcrun"):
        path = shutil.which(name)
        found[name] = {"path": path, "version": command([path, "--version"]) if path and name != "xcrun" else None}
    return {"schema": 1, "target": TARGET, "host": platform.system(), "tools": found,
            "hardware_execution": "not_attempted", "pins": json.loads((ROOT / "dependencies.lock.json").read_text())}


def generate(output, manifest=FIXTURE_MANIFEST):
    rows = fixtures(manifest)
    if platform.system() != "Darwin" or not shutil.which("xcrun"):
        return {"schema": 1, "status": "skipped", "reason": "macOS with Xcode Metal tools (xcrun metal/metallib) is required", "target": TARGET, "fixtures": []}
    output.mkdir(parents=True, exist_ok=True)
    tools = {tool: command(["xcrun", "--find", tool]) for tool in ("metal", "metallib")}
    if any(v["exit"] != 0 for v in tools.values()):
        return {"schema": 1, "status": "skipped", "reason": "Xcode Metal compiler tools unavailable", "tools": tools, "fixtures": []}
    result = {"schema": 1, "status": "passed", "target": TARGET, "host": platform.platform(),
              "tools": tools, "compiler_version": command(["xcrun", "-sdk", "macosx", "metal", "--version"]), "fixtures": []}
    for row in rows:
        source = ROOT / "fixtures" / row["source"]
        # An individual temporary directory means failed compilation cannot reuse stale output.
        with tempfile.TemporaryDirectory(dir=output) as temp:
            air = Path(temp) / (row["name"] + ".air")
            lib = Path(temp) / (row["name"] + ".metallib")
            args = [["xcrun", "-sdk", "macosx", "metal", "-std=macos-metal2.4", "-mmacosx-version-min=15.0", "-c", source, "-o", air],
                    ["xcrun", "-sdk", "macosx", "metallib", air, "-o", lib]]
            record = {"name": row["name"], "source_sha256": digest(source), "commands": []}
            for argv in args:
                step = command(argv, timeout=60)
                record["commands"].append(normalize_output(step, temp))
                if step["exit"] != 0:
                    record["status"] = "failed"
                    result["status"] = "failed"
                    break
            else:
                record["status"] = "passed"
                for artifact in (air, lib):
                    shutil.copyfile(artifact, output / artifact.name)
                    record[artifact.suffix[1:] + "_sha256"] = digest(artifact)
            result["fixtures"].append(record)
    return result


def check_spirv(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or len(data) % 4:
        raise ValueError("truncated or misaligned SPIR-V")
    magic, version, _, bound, reserved = struct.unpack_from("<5I", data)
    if magic != 0x07230203 or reserved or not bound or not 0x10000 <= version <= 0x10600:
        raise ValueError("invalid SPIR-V header")
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "version": version}


def check_metadata(meta):
    if not isinstance(meta, dict):
        raise ValueError("metadata must be a JSON object")
    if meta.get("kind") != "compute" or len(meta.get("stages", [])) != 1:
        raise ValueError("expected exactly one compute stage")
    stage = meta["stages"][0]
    if not isinstance(stage, dict) or stage.get("stage") != "comp" or not stage.get("entry_point"):
        raise ValueError("missing compute entry point")
    for key in ("layout", "interface", "dependencies", "metal_info", "profile"):
        if key not in meta:
            raise ValueError("missing metadata: " + key)
    if not isinstance(meta["dependencies"], list):
        raise ValueError("dependencies must be a JSON array")
    # These remain translator-specific facts, not an AMD shader ABI.
    return {"dependencies": meta["dependencies"], "precision_notes": stage.get("precision_notes", []),
            "required_subgroup_size": stage.get("required_subgroup_size"),
            "native_abi": "unimplemented"}


def profile_feature(profile, name):
    """Find an explicitly true feature in a Khronos profile without guessing defaults."""
    if isinstance(profile, dict):
        if profile.get(name) is True:
            return True
        return any(profile_feature(value, name) for value in profile.values())
    if isinstance(profile, list):
        return any(profile_feature(value, name) for value in profile)
    return False


def run_lab(generated, output, translator, profile, validator, manifest=FIXTURE_MANIFEST):
    rows = fixtures(manifest)
    provenance_file = generated / "generation.json"
    provenance = json.loads(provenance_file.read_text()) if provenance_file.is_file() else {}
    records = {r["name"]: r for r in provenance.get("fixtures", [])}
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": ROUTE_A_SCHEMA, "fixture_manifest_sha256": digest(manifest),
              "target": TARGET, "fixtures": [], "gfx1150_codegen": "not_implemented", "hardware_execution": "not_attempted"}
    metrics = []
    for row in rows:
        item = {"name": row["name"], "source_sha256": digest(ROOT / "fixtures" / row["source"]),
                "translation": "not_attempted", "spirv_validation": "not_attempted", "metadata": "not_attempted"}
        report["fixtures"].append(item)
        artifact = generated / (row["name"] + ".metallib")
        proof = records.get(row["name"], {})
        if not artifact.is_file():
            item.update(status="skipped", reason="self-authored metallib not generated; run generate on macOS")
            continue
        if (provenance.get("schema") != 1 or proof.get("status") != "passed" or
                proof.get("source_sha256") != item["source_sha256"] or
                artifact.stat().st_size > MAX_INPUT or proof.get("metallib_sha256") != digest(artifact)):
            item.update(status="failed", reason="missing/stale authored fixture provenance or input too large")
            continue
        if manifest == FIXTURE_SUITES["cross-wave"]:
            air = generated / (row["name"] + ".air")
            if not air.is_file() or not 0 < air.stat().st_size <= MAX_INPUT or proof.get("air_sha256") != digest(air):
                item.update(status="failed", reason="missing or mismatched cross-wave AIR")
                continue
        if not translator or not Path(translator).is_file():
            item.update(status="skipped", reason="metal2vulkan CLI unavailable; see doctor/build log")
            continue
        if not profile or not Path(profile).is_file():
            item.update(status="failed", reason="explicit offline profile JSON required; do not assume 780M = 880M")
            continue
        try:
            profile_data = json.loads(Path(profile).read_text())
        except (OSError, json.JSONDecodeError) as exc:
            item.update(status="failed", reason=f"profile JSON unreadable: {exc}")
            continue
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=output) as temp:
            spv, meta_path = Path(temp) / "module.spv", Path(temp) / "metadata.json"
            step = command([translator, artifact, spv, "--profile", profile, "--function", row["entry"],
                            "--emit-meta", meta_path, "--no-spirv-val", "--timeout-ms", "19000"], memory_limit=True)
            item["translator_exit"] = step["exit"]
            if step["exit"] != 0:
                item.update(status="failed", translation="failed", reason=normalize_output(step.get("error", step.get("output", "translation failed")), temp))
                continue
            try:
                item["spirv"] = check_spirv(spv)
                meta = json.loads(meta_path.read_text())
                item["metadata_summary"] = check_metadata(meta)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                item.update(status="failed", reason=normalize_output(str(exc), temp), metadata="failed")
                continue
            item.update(translation="passed", metadata="passed", profile_sha256=digest(profile), translator_sha256=digest(translator))
            if validator:
                remaining = 20 - (time.monotonic() - started)
                validator_args = [validator, "--target-env", "vulkan1.2"]
                # metal2vulkan's profile records this Vulkan 1.2 feature. Without the
                # matching validator switch, valid std430 UBO views are falsely rejected.
                if profile_feature(profile_data, "uniformBufferStandardLayout"):
                    validator_args.append("--uniform-buffer-standard-layout")
                validator_args.append(spv)
                validation = command(validator_args,
                                     timeout=max(0.001, remaining), memory_limit=True)
                item["spirv_validation"] = "passed" if validation["exit"] == 0 else "failed"
                item["validator_args"] = validator_args[1:-1]
                item["validator"] = normalize_output(validation, temp)
                item["status"] = item["spirv_validation"]
            else:
                item.update(status="skipped", spirv_validation="skipped", reason="spirv-val unavailable; translation is not validated")
            # Preserve exact upstream metadata (including paths) separately from canonical report.
            shutil.copyfile(spv, output / (row["name"] + ".spv"))
            published_meta = output / (row["name"] + ".metadata.json")
            write_json(published_meta, meta)
            item["metadata_sha256"] = digest(published_meta)
        metrics.append({"name": row["name"], "elapsed_seconds": round(time.monotonic() - started, 6)})
    write_json(output / "metrics.json", metrics)
    report["status"] = "failed" if any(r["status"] == "failed" for r in report["fixtures"]) else (
        "passed" if all(r["status"] == "passed" for r in report["fixtures"]) else "skipped")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("doctor", "generate", "run"))
    parser.add_argument("--generated", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--translator", default=str(ROOT / "third_party/metal2vulkan/target/release/metal2vulkan"))
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--validator", default=shutil.which("spirv-val"))
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--suite", choices=FIXTURE_SUITES, default="default")
    args = parser.parse_args()
    manifest = FIXTURE_SUITES[args.suite]
    args.generated = args.generated or ROOT / ("generated" if args.suite == "default" else "generated-cross-wave")
    args.output = args.output or ROOT / "build" / ("lab" if args.suite == "default" else "cross-wave-lab")
    if args.suite == "cross-wave" and (args.generated.resolve() == (ROOT / "generated").resolve() or
                                      args.output.resolve() == (ROOT / "build/lab").resolve()):
        parser.error("cross-wave requires separate generated and report directories")
    try:
        if args.action == "doctor":
            result = doctor()
        elif args.action == "generate":
            result = generate(args.generated, manifest)
            write_json(args.generated / "generation.json", result)
        else:
            result = run_lab(args.generated, args.output, args.translator, args.profile, args.validator, manifest)
            write_json(args.output / "report.json", result)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"status": "failed", "reason": str(exc)}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 2 if result.get("status") == "failed" else (3 if args.require_complete and result.get("status") == "skipped" else 0)


if __name__ == "__main__":
    sys.exit(main())
