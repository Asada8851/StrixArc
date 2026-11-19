# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mock_vector_add import LEFT, MASK, UNWRITTEN, Observations, Readiness, evaluate, make_case
from mock_vector_add import check_accesses, simulate_lanes


class MockVectorAddTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.expected = make_case(33)
        self.ready = Readiness(True, True, True, True, True, "mock-owner", "compute", 1)
        self.obs = Observations(7, 7, False, False, True, True, self.a, self.b, self.expected,
                                "mock-owner", "compute", 1)

    def test_count_boundaries_and_unsigned_overflow(self):
        for n in (1, 31, 32, 33, 65):
            a, b, expected = make_case(n)
            self.assertEqual(expected[len(LEFT)], 16)
            self.assertEqual(expected[len(LEFT) + n:len(LEFT) + len(a)], (UNWRITTEN,) * (len(a) - n))
            self.assertEqual(evaluate(n, self.ready, replace(self.obs, input_a=a, input_b=b, output=expected))["status"],
                             "mock_passed")
        for n in (0, -1, 66, True):
            with self.assertRaises(ValueError):
                make_case(n)

    def test_each_prerequisite_is_required(self):
        for key, value in vars(self.ready).items():
            if type(value) is not bool:
                continue
            self.assertEqual(evaluate(33, replace(self.ready, **{key: False}), self.obs)["reason"], key)

    def test_full_grid_model_and_forced_zero_group(self):
        for n in (1, 31, 32, 33, 65):
            a, b, expected = make_case(n)
            output, trace = simulate_lanes(n, a, b, len(a) // 32)
            check_accesses(n, trace)
            self.assertEqual(output, expected)
        output, trace = simulate_lanes(0, self.a, self.b, 1)
        check_accesses(0, trace)
        self.assertEqual(output[len(LEFT):len(LEFT) + len(self.a)], (UNWRITTEN,) * len(self.a))

    def test_model_mutations_do_not_pass_oracles(self):
        for groups, options in ((2, {"predicate": lambda i, n: i <= n}),
                                (2, {"predicate": lambda i, n: True}), (1, {}),
                                (2, {"index": lambda group, lane: lane})):
            _, trace = simulate_lanes(33, self.a, self.b, groups, **options)
            with self.assertRaisesRegex(ValueError, "access trace"):
                check_accesses(33, trace)
        output, trace = simulate_lanes(33, self.a, self.b, 2, add=lambda a, b: a + b)
        check_accesses(33, trace)
        self.assertEqual(evaluate(33, self.ready, replace(self.obs, output=output))["status"], "failed")

    def test_busy_timeout_wrong_sequence_and_synthetic_retirement(self):
        for fields in ({"wait_busy": True}, {"wait_timed_out": True}, {"completed_sequence": 8},
                       {"sequence": 0, "completed_sequence": 0}, {"sequence": True, "completed_sequence": True},
                       {"completion_independent": False}, {"cpu_visibility_confirmed": False}):
            verdict = evaluate(33, self.ready, replace(self.obs, **fields))
            self.assertEqual(verdict["status"], "refused")
            self.assertEqual(verdict["lifetime"], "retain_and_quarantine")

    def test_owner_generation_fallback_and_timeout_teardown(self):
        for fields in ({"owner": "other"}, {"queue": "gfx"}, {"generation": 2}):
            verdict = evaluate(33, self.ready, replace(self.obs, **fields))
            self.assertEqual(verdict["reason"], "queue_identity_changed")
            self.assertEqual(verdict["lifetime"], "retain_and_quarantine")
        verdict = evaluate(33, self.ready, replace(self.obs, wait_timed_out=True, teardown_attempted=True))
        self.assertEqual(verdict["reason"], "unsafe_teardown_without_completion")
        self.assertEqual(verdict["lifetime"], "retain_and_quarantine")

    def test_payload_padding_both_guards_and_input_integrity(self):
        for index in (0, len(LEFT), len(LEFT) + 33, len(self.expected) - 1):
            data = list(self.expected)
            data[index] ^= MASK
            self.assertEqual(evaluate(33, self.ready, replace(self.obs, output=tuple(data)))["status"], "failed")
        self.assertEqual(evaluate(33, self.ready, replace(self.obs, input_a=self.a[1:]))["reason"], "input_modified")
        for output in (self.expected[:-1], self.expected + (0,)):
            self.assertEqual(evaluate(33, self.ready, replace(self.obs, output=output))["status"], "failed")
