# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mock_queue_lifetime import MockLifetime, Work


class MockLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.work = Work("client-a", "compute", 1, 7)
        self.state = MockLifetime(self.work)

    def test_close_after_timeout_does_not_allow_release(self):
        retained = self.state.observe(self.work, independent=True, busy=False, timed_out=True)
        self.assertEqual(retained.disposition(), "mock_retain_required")
        self.assertEqual(retained.close_client().disposition(), "mock_quarantine_required")

    def test_same_sequence_on_another_epoch_client_or_queue_is_not_completion(self):
        for other in (replace(self.work, epoch=2), replace(self.work, client="client-b"),
                      replace(self.work, queue="gfx"), replace(self.work, sequence=8)):
            observed = self.state.observe(other, independent=True, busy=False, timed_out=False)
            self.assertEqual(observed.close_client().disposition(), "mock_quarantine_required")

    def test_synthetic_retirement_rejected_even_after_close(self):
        observed = self.state.close_client().observe(self.work, independent=False, busy=False, timed_out=False)
        self.assertEqual(observed.disposition(), "mock_quarantine_required")

    def test_only_matching_independent_evidence_allows_release_in_model(self):
        observed = self.state.close_client().observe(self.work, independent=True, busy=False, timed_out=False)
        self.assertEqual(observed.disposition(), "mock_completion_allows_release")
