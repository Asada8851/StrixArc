# SPDX-License-Identifier: MIT
"""Mocks exercise orchestration, never stand in for actual shader translation."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("offline", ROOT / "scripts/offline.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


def synthetic_meta():
    return {"kind": "compute", "stages": [{"stage": "comp", "entry_point": "main"}],
            "layout": {}, "interface": {}, "dependencies": [], "metal_info": {}, "profile": "test-only"}


class LabTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_fixture_manifest(self):
        rows = lab.fixtures()
        self.assertEqual(len(rows), 5)
        for row in rows:
            self.assertIn("kernel void " + row["entry"], (ROOT / "fixtures" / row["source"]).read_text())
            self.assertEqual(row["local_size"], [32, 1, 1])
            self.assertEqual(len({x["index"] for x in row["buffers"]}), len(row["buffers"]))

    def test_non_macos_skip_without_running_tools(self):
        with patch.object(lab.platform, "system", return_value="Linux"), patch.object(lab, "command") as run:
            result = lab.generate(self.root)
        self.assertEqual(result["status"], "skipped")
        run.assert_not_called()

    def test_missing_fixtures_skip_is_deterministic(self):
        a = lab.run_lab(self.root / "missing", self.root / "a", None, None, None)
        b = lab.run_lab(self.root / "missing", self.root / "b", None, None, None)
        self.assertEqual(a, b)
        self.assertEqual(a["status"], "skipped")
        self.assertEqual(a["hardware_execution"], "not_attempted")
        self.assertTrue(all(r["translation"] == "not_attempted" for r in a["fixtures"]))

    def test_unproven_metallib_is_rejected(self):
        (self.root / "vector_add.metallib").write_bytes(b"not a fixture")
        result = lab.run_lab(self.root, self.root / "out", None, None, None)
        self.assertEqual(result["status"], "failed")
        self.assertIn("provenance", result["fixtures"][0]["reason"])

    def test_bad_spirv_headers(self):
        path = self.root / "bad.spv"
        for data in (b"", b"\0" * 20, struct.pack("<5I", 0x07230203, 0x10500, 0, 0, 0), b"x" * 21):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                lab.check_spirv(path)

    def test_metadata_is_not_native_abi(self):
        meta = synthetic_meta()
        self.assertEqual(lab.check_metadata(meta)["native_abi"], "unimplemented")
        for key in ("layout", "interface", "dependencies", "metal_info", "profile"):
            invalid = dict(meta)
            del invalid[key]
            with self.assertRaises(ValueError):
                lab.check_metadata(invalid)

    def test_profile_feature_requires_explicit_true(self):
        self.assertTrue(lab.profile_feature({"features": {"uniformBufferStandardLayout": True}},
                                             "uniformBufferStandardLayout"))
        self.assertFalse(lab.profile_feature({"features": {"uniformBufferStandardLayout": False}},
                                              "uniformBufferStandardLayout"))
        self.assertFalse(lab.profile_feature({}, "uniformBufferStandardLayout"))

    def test_non_compute_metadata_refused(self):
        for meta in ([], {}, {"kind": "render", "stages": []}, {"kind": "compute", "stages": []},
                     {"kind": "compute", "stages": ["invalid"]}):
            with self.assertRaises(ValueError):
                lab.check_metadata(meta)

    def test_stale_source_provenance_is_rejected(self):
        self.prepare_provenance()
        provenance = json.loads((self.root / "generation.json").read_text())
        provenance["fixtures"][0]["source_sha256"] = "stale"
        lab.write_json(self.root / "generation.json", provenance)
        with patch.object(lab, "command") as run:
            result = lab.run_lab(self.root, self.root / "out", __file__, __file__, None)
        self.assertEqual(result["fixtures"][0]["status"], "failed")
        run.assert_not_called()

    def test_altered_metallib_provenance_is_rejected(self):
        self.prepare_provenance()
        (self.root / "vector_add.metallib").write_bytes(b"different bytes")
        with patch.object(lab, "command") as run:
            result = lab.run_lab(self.root, self.root / "out", __file__, __file__, None)
        self.assertEqual(result["fixtures"][0]["status"], "failed")
        run.assert_not_called()

    def test_translation_timeout_is_failure(self):
        self.prepare_provenance()
        profile = self.root / "profile.json"
        lab.write_json(profile, {"features": {}})
        with patch.object(lab, "command", return_value={"exit": None, "error": "timeout"}):
            result = lab.run_lab(self.root, self.root / "out", __file__, profile, None)
        self.assertEqual(result["fixtures"][0]["translation"], "failed")
        self.assertEqual(result["status"], "failed")

    def prepare_provenance(self):
        artifact = self.root / "vector_add.metallib"
        artifact.write_bytes(b"synthetic orchestrator input, NOT metallib")
        lab.write_json(self.root / "generation.json", {"schema": 1, "fixtures": [{
            "name": "vector_add", "status": "passed", "metallib_sha256": lab.digest(artifact),
            "source_sha256": lab.digest(ROOT / "fixtures/vector_add.metal")}]})

    def test_missing_validator_never_passes_validation(self):
        self.prepare_provenance()
        profile = self.root / "profile.json"
        lab.write_json(profile, {"features": {}})
        def fake_translate(argv, **kwargs):
            Path(argv[2]).write_bytes(struct.pack("<5I", 0x07230203, 0x10500, 0, 1, 0))
            Path(argv[argv.index("--emit-meta") + 1]).write_text(json.dumps(synthetic_meta()))
            return {"exit": 0, "output": "test mock only"}
        with patch.object(lab, "command", side_effect=fake_translate):
            result = lab.run_lab(self.root, self.root / "out", __file__, profile, None)
        item = result["fixtures"][0]
        self.assertEqual(item["spirv_validation"], "skipped")
        self.assertEqual(item["status"], "skipped")

    def test_validator_failure_cannot_be_hidden(self):
        self.prepare_provenance()
        profile = self.root / "profile.json"
        lab.write_json(profile, {"features": {}})
        def fake(argv, **kwargs):
            if "--emit-meta" not in argv:
                return {"exit": 1, "output": "synthetic rejection"}
            Path(argv[2]).write_bytes(struct.pack("<5I", 0x07230203, 0x10500, 0, 1, 0))
            lab.write_json(argv[argv.index("--emit-meta") + 1], synthetic_meta())
            return {"exit": 0}
        with patch.object(lab, "command", side_effect=fake):
            result = lab.run_lab(self.root, self.root / "out", __file__, profile, "mock-spirv-val")
        self.assertEqual(result["fixtures"][0]["spirv_validation"], "failed")
        self.assertEqual(result["status"], "failed")

    def test_timeout_process(self):
        result = lab.command(["python3", "-c", "while True: pass"], timeout=0.05)
        self.assertEqual(result["error"], "timeout")

    @unittest.skipUnless(shutil.which("spirv-as") and shutil.which("spirv-val"), "SPIRV-Tools unavailable")
    def test_real_spirv_tools_on_self_authored_noop(self):
        # This only tests validator wiring. It is NOT AIR translation or gfx1150 codegen.
        assembly = self.root / "noop.spvasm"
        assembly.write_text('''OpCapability Shader
OpMemoryModel Logical GLSL450
OpEntryPoint GLCompute %main "main"
OpExecutionMode %main LocalSize 1 1 1
%void = OpTypeVoid
%fun = OpTypeFunction %void
%main = OpFunction %void None %fun
%entry = OpLabel
OpReturn
OpFunctionEnd
''')
        output = self.root / "noop.spv"
        result = lab.command(["spirv-as", "--target-env", "vulkan1.2", assembly, "-o", output])
        self.assertEqual(result["exit"], 0, result)
        self.assertGreater(lab.check_spirv(output)["bytes"], 20)
        result = lab.command(["spirv-val", "--target-env", "vulkan1.2", output])
        self.assertEqual(result["exit"], 0, result)
        output.write_bytes(output.read_bytes()[:-4])
        self.assertNotEqual(lab.command(["spirv-val", "--target-env", "vulkan1.2", output])["exit"], 0)


if __name__ == "__main__":
    unittest.main()
