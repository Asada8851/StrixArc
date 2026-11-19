# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from offline import FIXTURE_SUITES, ROOT, digest, fixtures, run_lab, write_json
from probe_radv_import import check_lds_disassembly


class CrossWaveFixtureTests(unittest.TestCase):
    def test_isa_gate_requires_barrier_between_lds_store_and_load(self):
        prefix = "buffer_load_b32 v2\nds_store_b32 v3, v2\n"
        suffix = "ds_load_b32 v0, v0\ns_waitcnt lgkmcnt(0)\nbuffer_store_b32 v0\n"
        check_lds_disassembly(prefix + "s_waitcnt_depctr 0xffe3\ns_barrier\n" + suffix, "threadgroup_cross_wave")
        for listing in (prefix + suffix, prefix + suffix + "s_barrier\n"):
            with self.assertRaisesRegex(ValueError, "inter-wave barrier"):
                check_lds_disassembly(listing, "threadgroup_cross_wave")
        with self.assertRaisesRegex(ValueError, "single wave"):
            check_lds_disassembly(prefix + "s_barrier\n" + suffix, "threadgroup_exchange")
        for wait in ("s_waitcnt_depctr vm_vsrc(0)", "s_waitcnt lgkmcnt(0)"):
            check_lds_disassembly(prefix + wait + "\ns_barrier\n" + suffix, "threadgroup_cross_wave")
        for before, after in (("", ""), ("s_waitcnt_depctr 0xffe7\n", ""),
                              ("", "s_waitcnt_depctr 0xffe3\n")):
            with self.assertRaisesRegex(ValueError, "LDS release wait"):
                check_lds_disassembly(prefix + before + "s_barrier\n" + after + suffix, "threadgroup_cross_wave")

    def test_suite_is_isolated_and_missing_inputs_do_not_pass(self):
        manifest = FIXTURE_SUITES["cross-wave"]
        row, = fixtures(manifest)
        self.assertEqual(row["name"], "threadgroup_cross_wave")
        self.assertEqual(row["local_size"], [64, 1, 1])
        self.assertNotIn(row["name"], {r["name"] for r in fixtures()})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = run_lab(root / "generated", root / "out", None, None, None, manifest)
        self.assertEqual(report["status"], "skipped")
        self.assertEqual(report["fixture_manifest_sha256"], digest(manifest))
        self.assertEqual([r["name"] for r in report["fixtures"]], [row["name"]])

    def test_cpu_reference_exchanges_halves_within_each_full_group(self):
        row, = fixtures(FIXTURE_SUITES["cross-wave"])
        for n in row["cases"]:
            self.assertEqual(n % 64, 0)
            values = list(range(n))
            by_halves = [v for base in range(0, n, 64)
                         for v in values[base + 32:base + 64] + values[base:base + 32]]
            self.assertEqual([values[i ^ 32] for i in range(n)], by_halves)

    def test_cross_wave_requires_air_hash_before_translation(self):
        manifest = FIXTURE_SUITES["cross-wave"]
        row, = fixtures(manifest)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = root / (row["name"] + ".metallib")
            artifact.write_bytes(b"test only")
            write_json(root / "generation.json", {"schema": 1, "fixtures": [{
                "name": row["name"], "status": "passed", "metallib_sha256": digest(artifact),
                "source_sha256": digest(ROOT / "fixtures" / row["source"]), "air_sha256": "0" * 64,
            }]})
            for i in range(2):
                report = run_lab(root, root / f"out-{i}", None, None, None, manifest)
                self.assertEqual(report["fixtures"][0]["reason"], "missing or mismatched cross-wave AIR")
                (root / (row["name"] + ".air")).write_bytes(b"mismatched mock AIR")
