# SPDX-License-Identifier: MIT
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_radv_reference import SHARED_INPUTS, SHARED_METADATA, compare
from probe_radv_import import check_matched_postprocess


class ReferenceComparisonTests(unittest.TestCase):
    def test_postprocess_requires_identical_code_and_respects_argument_floors(self):
        raw = dict(sgprs=6, vgprs=16, lds_bytes=0, scratch_bytes_per_wave=0, wgp_mode=True,
                   float_mode=192, mem_ordered=0, shared_vgprs=0, exec_bytes=152, user_sgprs=5)
        post = dict(raw, sgprs=11, rsrc1=0x202c0001, rsrc2=0x8a, rsrc3=0x20,
                    instruction_prefetch_distance=0)
        result = dict(same_code=True, aco=raw, radv_postprocessed=post, input_sgprs=6, input_vgprs=1)
        tables = Path(__file__).resolve().parents[1] / "third_party/mesa/src/amd/registers/gfx115.json"
        if tables.is_file():
            types = json.loads(tables.read_text())["register_types"]
            self.assertEqual(check_matched_postprocess(result, types)["USER_SGPR"], 5)
            with self.assertRaisesRegex(ValueError, "reference configuration"):
                check_matched_postprocess(dict(result, radv_postprocessed=dict(post, rsrc2=0x88)), types)
        with self.assertRaisesRegex(ValueError, "identical code"):
            check_matched_postprocess(dict(result, same_code=False), {})
        with self.assertRaisesRegex(ValueError, "argument floors"):
            check_matched_postprocess(dict(result, radv_postprocessed=dict(post, sgprs=10)), {})

    def test_different_isa_is_recorded_but_abi_mismatch_is_rejected(self):
        raw = dict.fromkeys(SHARED_INPUTS, 0)
        raw.update(status="passed", gfx1150_codegen="passed", full_radv_lowering="not_attempted",
                   hardware_execution="not_attempted", aco=dict.fromkeys(SHARED_METADATA, 0))
        raw["aco"].update(exec_bytes=152, exec_sha256="raw")
        ref = deepcopy(raw)
        ref.update(full_radv_lowering="passed", register_fields={"USER_SGPR": 5})
        ref["aco"].update(exec_bytes=144, exec_sha256="ref", rsrc1=1, rsrc2=2, rsrc3=3)
        self.assertFalse(compare(raw, ref)["isa_bytes_equal"])
        ref["aco"]["user_sgprs"] += 1
        with self.assertRaisesRegex(ValueError, "user_sgprs"):
            compare(raw, ref)
