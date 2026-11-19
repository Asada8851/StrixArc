# SPDX-License-Identifier: MIT
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from package_compiler_artifact import KIND, expected_resources, sha, validate


class CompilerArtifactTests(unittest.TestCase):
    def setUp(self):
        self.code, self.listing = bytes.fromhex("0000b0bf"), b"s_endpgm\n"
        self.manifest = dict(kind=KIND, schema=1, fixture="vector_add", target="gfx1150",
                             hardware_execution="not_attempted", native_abi="not_attempted",
                             resources=expected_resources())
        self.manifest["code"] = dict(bytes=4, exec_bytes=4, sha256=sha(self.code), exec_sha256=sha(self.code),
                                     listing_sha256=sha(self.listing))
        self.manifest["arguments"] = dict(entry_point="main", wave_size=32, workgroup_size=[32, 1, 1],
                                          user_sgprs=5, input_sgprs=6, input_vgprs=1, inline_push_mask=0xf00, set0_sgpr=0)
        self.manifest["compiler"] = dict(raw_rsrc=[0, 0, 0], radv_rsrc=[1, 2, 3], disassembler="test",
                                         instruction_prefetch_distance=0,
                                         allocation=dict(sgprs=108, vgprs=16, lds_bytes=0, scratch_bytes_per_wave=0,
                                                         wgp_mode=True, float_mode=192, mem_ordered=0, shared_vgprs=0))
        self.manifest["provenance"] = dict.fromkeys(
            "nir_report_sha256 specialized_spirv_sha256 compiler_report_sha256 resource_report_sha256 "
            "fixture_manifest_sha256 register_table_sha256".split(), "a" * 64)
        self.manifest["provenance"]["mesa_revision"] = "b" * 40

    def test_reject_unknown_top_and_nested_fields(self):
        for key in (None, "arguments", "resources"):
            bad = deepcopy(self.manifest)
            (bad if key is None else bad[key])["gpu_va"] = 0
            with self.assertRaisesRegex(ValueError, "unsupported artifact fields"):
                validate(bad, self.code, self.listing, {})

    def test_reject_changed_binary(self):
        with self.assertRaisesRegex(ValueError, "bytes do not match"):
            validate(self.manifest, b"xxxx", self.listing, {})

    def test_threadgroup_fixture_cannot_claim_zero_lds(self):
        self.manifest.update(fixture="threadgroup_exchange", resources=expected_resources("threadgroup_exchange"))
        self.manifest["arguments"].update(user_sgprs=3, input_sgprs=4, inline_push_mask=0x300)
        with self.assertRaisesRegex(ValueError, "LDS or WGP policy"):
            validate(self.manifest, self.code, self.listing, {})

    def test_reject_wrong_abi_variant(self):
        self.manifest["arguments"]["set0_sgpr"] = -1
        with self.assertRaisesRegex(ValueError, "argument layout"):
            validate(self.manifest, self.code, self.listing, {})

    def test_reject_relabeling_vector_add_as_buffer_fill(self):
        self.manifest["fixture"] = "buffer_fill"
        with self.assertRaisesRegex(ValueError, "argument layout"):
            validate(self.manifest, self.code, self.listing, {})
        self.manifest["arguments"].update(user_sgprs=4, input_sgprs=5, inline_push_mask=0x700)
        with self.assertRaisesRegex(ValueError, "resource layout"):
            validate(self.manifest, self.code, self.listing, {})
