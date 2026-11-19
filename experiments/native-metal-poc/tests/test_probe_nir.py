# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_nir
from probe_radv_import import check_assembly


class NirProbeTests(unittest.TestCase):
    def test_exact_fixture_rows_rejects_duplicate_missing_and_extra(self):
        rows = [{"name": "a"}, {"name": "b"}]
        self.assertEqual(set(probe_nir.exact_fixture_rows(rows, {"a", "b"})), {"a", "b"})
        for bad in (rows + rows[:1], rows[:1], rows + [{"name": "c"}]):
            with self.assertRaisesRegex(ValueError, "without duplicates"):
                probe_nir.exact_fixture_rows(bad, {"a", "b"})

    def test_radv_import_refuses_wrong_entry_and_extra_capability(self):
        text = 'OpCapability Shader\nOpMemoryModel Logical GLSL450\nOpEntryPoint GLCompute %4 "main"\n'
        check_assembly(text, "main")
        with self.assertRaisesRegex(ValueError, "compute entry point"):
            check_assembly(text, "other")
        with self.assertRaisesRegex(ValueError, "unsupported SPIR-V"):
            check_assembly("OpCapability Int64\n" + text, "main")

    def stage(self):
        return {"specialization": {"constants": [
            {"id": spec_id, "key": {"LocalSize": axis}, "size": 4, "unread_bits": 0}
            for axis, spec_id in (("Z", 8), ("X", 6), ("Y", 4))
        ]}}

    def test_workgroup_specialization_uses_metadata_not_fixed_ids(self):
        self.assertEqual(probe_nir.local_size_overrides(self.stage(), [32, 1, 1]), "6:32 4:1 8:1")

    def test_duplicate_ids_and_missing_axes_refused(self):
        stage = self.stage()
        constants = stage["specialization"]["constants"]
        constants[0]["id"] = constants[1]["id"]
        with self.assertRaisesRegex(ValueError, "duplicate SpecId"):
            probe_nir.local_size_overrides(stage, [32, 1, 1])
        constants.pop(0)
        with self.assertRaisesRegex(ValueError, "three LocalSize"):
            probe_nir.local_size_overrides(stage, [32, 1, 1])

    def test_dump_must_confirm_stage_entry_and_dimensions(self):
        dump = "shader: MESA_SHADER_COMPUTE\nworkgroup_size: 32, 1, 1\ndecl_function main () (entrypoint)\n"
        probe_nir.check_dump(dump, "main", [32, 1, 1])
        for invalid in ("SPIRV to NIR compilation failed", dump.replace("32,", "1,"),
                        dump.replace("main", "other"), dump.replace("COMPUTE", "FRAGMENT")):
            with self.assertRaises(ValueError):
                probe_nir.check_dump(invalid, "main", [32, 1, 1])
