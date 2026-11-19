# SPDX-License-Identifier: MIT
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from probe_radv_args import verify_cases
from probe_radv_import import verify_shader_info


class ShaderArgsReportTests(unittest.TestCase):
    def test_real_fixture_report_rejects_wrong_mask_or_descriptor_path(self):
        direct = dict(set_mask=1, candidate_push_mask=3840, actual_inline_mask=3840,
                      push_constant_size=48, wave_size=32, workgroup_size=32, num_user_sgprs=5,
                      push_upload_sgpr=-1, inline_push_sgpr=1, inline_push_count=4,
                      dynamic_offsets=0, dynamic_offset_address=0, loads_push=1, can_inline_all=1,
                      forced_indirect=0, direct_set_sgpr=0, indirect_table_sgpr=-1)
        indirect = dict(direct, forced_indirect=1, direct_set_sgpr=-1, indirect_table_sgpr=0)
        verify_shader_info([direct, indirect])
        with self.assertRaises(ValueError):
            verify_shader_info([direct, dict(indirect, candidate_push_mask=0xf01)])
        with self.assertRaises(ValueError):
            verify_shader_info([direct, dict(indirect, direct_set_sgpr=0)])

    def cases(self):
        direct = dict(descriptor_sets_enabled=1, num_user_sgprs=5, inline_push_mask=3840,
                      direct_set_0=[0, 1], indirect_table=[-1, 0], push_upload=[-1, 0],
                      inline_push=[1, 4], dynamic_descriptors=[-1, 0], dynamic_offset_address=[-1, 0],
                      ac_arg_types_match=True)
        return {"direct": direct,
                "forced_indirect": dict(direct, descriptor_sets_enabled=0, direct_set_0=[-1, 0], indirect_table=[0, 1]),
                "requires_push_upload": dict(direct, num_user_sgprs=6, push_upload=[1, 1], inline_push=[2, 4])}

    def test_report_accepts_three_distinct_contracts(self):
        verify_cases(self.cases())

    def test_same_count_does_not_hide_wrong_descriptor_path(self):
        cases = self.cases()
        cases["forced_indirect"] = deepcopy(cases["direct"])
        with self.assertRaises(ValueError):
            verify_cases(cases)

    def test_indirect_and_direct_cannot_both_be_active(self):
        cases = self.cases()
        cases["forced_indirect"]["direct_set_0"] = [0, 1]
        with self.assertRaises(ValueError):
            verify_cases(cases)
