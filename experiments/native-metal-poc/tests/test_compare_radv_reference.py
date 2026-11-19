# SPDX-License-Identifier: MIT
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_radv_reference import SHARED_INPUTS, SHARED_METADATA, compare


class ReferenceComparisonTests(unittest.TestCase):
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
