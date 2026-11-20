# SPDX-License-Identifier: MIT
from copy import copy, deepcopy
from dataclasses import FrozenInstanceError, replace
import gc
from pathlib import Path
import sys
import unittest
from weakref import ref

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mock_transport_contract import MockTransport, Ticket


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.model = MockTransport(1)

    def admit(self, client="a", pins=("backing",), **budget):
        return self.model.admit(client, self.model.epoch, pins, ready=True, mapped_after_ready=True, **budget)

    def test_quarantine_charges_bytes_and_mappings_until_release(self):
        self.model = MockTransport(3, byte_limit=16, mapping_limit=2)
        t = self.admit(retained_bytes=12, mapping_count=1)
        self.model.begin_publication(t)
        self.assertTrue(self.model.leave_publication(t))
        self.model.detach("a")
        with self.assertRaises(ValueError):
            self.admit("b", ("other",), retained_bytes=5, mapping_count=1)
        with self.assertRaises(ValueError):
            self.admit("b", ("other",), retained_bytes=4, mapping_count=2)
        self.assertEqual(list(self.model.pending), [t])
        self.assertTrue(self.model.observe_completion(t, independent=True))
        self.admit("b", ("other",), retained_bytes=16, mapping_count=2)

    def test_stop_does_not_destroy_owner_before_quiescence(self):
        self.model = MockTransport(2)
        t = self.admit()
        self.model.begin_publication(t)
        self.assertTrue(self.model.leave_publication(t))
        reserved = self.admit("b", ("other",))
        self.model.detach("a")
        self.assertFalse(self.model.request_stop())
        self.assertNotIn(reserved, self.model.pending)
        self.assertFalse(self.model.backing_releasable("backing"))
        with self.assertRaises(ValueError):
            self.admit("c")
        before = self.model.pending.copy()
        for claims in ({"trusted": True, "no_further_access": False},
                       {"trusted": False, "no_further_access": True},
                       {"trusted": True, "no_further_access": True}, {"fresh": True, "owner": self.model}):
            with self.subTest(claims=claims), self.assertRaises(TypeError):
                self.model.capture_quiescence(t.epoch, **claims)
        observation = self.model.capture_quiescence(t.epoch)
        self.assertEqual(self.model.pending, before)
        self.assertEqual(self.model.accept_quiescence(observation), (t,))
        self.assertEqual(self.model.accept_quiescence(observation), ())
        self.assertEqual(len(self.model._quiescence), 0)
        self.assertTrue(self.model.request_stop())

    def test_quiescence_requires_original_evidence_from_this_model(self):
        t = self.admit()
        other = MockTransport(1)
        twin = other.admit("a", other.epoch, ("backing",), ready=True, mapped_after_ready=True)
        self.assertEqual((t.client, t.epoch, t.serial), (twin.client, twin.epoch, twin.serial))
        self.assertIsNot(t, twin)
        captured = []
        for model, ticket in ((self.model, t), (other, twin)):
            model.begin_publication(ticket)
            self.assertTrue(model.leave_publication(ticket))
            self.assertFalse(model.request_stop())
            captured.append(model.capture_quiescence(ticket.epoch))
        local, foreign = captured
        with self.assertRaises(FrozenInstanceError):
            local.epoch = local.epoch + 1
        before = self.model.pending.copy()
        for invalid in (foreign, copy(local), deepcopy(local), replace(local),
                        type(local)(local.epoch, True, True), t.epoch):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.model.accept_quiescence(invalid), ())
                self.assertEqual(self.model.pending, before)
                self.assertFalse(self.model.can_destroy())
        self.assertEqual(self.model.accept_quiescence(local), (t,))
        self.assertEqual(other.accept_quiescence(foreign), (twin,))

    def test_only_original_ticket_can_change_work_or_end_publisher(self):
        a, b = self.model, MockTransport(1)
        foreign = self.admit(retained_bytes=16, mapping_count=2)
        local = b.admit("a", b.epoch, ("backing",), ready=True, mapped_after_ready=True,
                        retained_bytes=16, mapping_count=2)
        fields = (local.client, local.epoch, local.serial)
        impostors = (foreign, copy(local), deepcopy(local), Ticket(*fields))
        a_before, reserved = a.pending.copy(), b.pending.copy()
        for impostor in impostors:
            with self.subTest(impostor=impostor, phase="reserved"):
                self.assertEqual((impostor.client, impostor.epoch, impostor.serial), fields)
                self.assertIsNot(impostor, local)
                self.assertFalse(b.cancel_reservation(impostor))
                with self.assertRaises((KeyError, ValueError)):
                    b.begin_publication(impostor)
                self.assertEqual(b.pending, reserved)
                self.assertFalse(b.active_publishers)

        b.begin_publication(local)
        self.assertFalse(b.request_stop())
        retained = b.pending.copy()
        early = []
        for impostor in impostors:
            with self.subTest(impostor=impostor, phase="publishing"):
                with self.assertRaises((KeyError, ValueError)):
                    b.mark_published(impostor)
                self.assertFalse(b.leave_publication(impostor))
                self.assertEqual(b.active_publishers, {local})
                observation = b.capture_quiescence(local.epoch)
                early.append(observation)
                self.assertFalse(observation.publishers_drained)
                self.assertEqual(b.accept_quiescence(observation), ())
                self.assertEqual(b.pending, retained)
                self.assertFalse(b.backing_releasable("backing"))
                self.assertFalse(b.can_destroy())

        self.assertTrue(b.leave_publication(local))
        for impostor, observation in zip(impostors, early):
            self.assertFalse(b.observe_completion(impostor, independent=True))
            self.assertEqual(b.accept_quiescence(observation), ())
            self.assertEqual(b.pending, retained)
        fresh = b.capture_quiescence(local.epoch)
        self.assertEqual(b.pending, retained)
        self.assertEqual(b.accept_quiescence(fresh), (local,))
        self.assertTrue(b.can_destroy())
        self.assertEqual(a.pending, a_before)
        self.assertFalse(a.active_publishers)

    def test_abandoned_quiescence_observation_is_not_retained(self):
        t = self.admit()
        self.model.begin_publication(t)
        self.assertTrue(self.model.leave_publication(t))
        self.assertFalse(self.model.request_stop())
        observation = self.model.capture_quiescence(t.epoch)
        weak = ref(observation)
        self.assertEqual(len(self.model._quiescence), 1)
        del observation
        gc.collect()
        self.assertIsNone(weak())
        self.assertEqual(len(self.model._quiescence), 0)
        self.assertIn(t, self.model.pending)

    def test_after_lost_epoch_only_proof_for_old_epoch_releases_backing(self):
        t = self.admit()
        self.model.begin_publication(t)
        self.assertTrue(self.model.leave_publication(t))
        self.model.lose_epoch()
        for bad in (True, self.model.epoch, self.model.epoch + 1):
            self.assertEqual(self.model.accept_quiescence(self.model.capture_quiescence(bad)), ())
        self.assertFalse(self.model.backing_releasable("backing"))
        self.assertEqual(self.model.accept_quiescence(self.model.capture_quiescence(t.epoch)), (t,))
        self.assertFalse(self.model.observe_completion(t, independent=True))
        with self.assertRaises(ValueError):
            self.admit("b")  # Release is not recovery.

    def test_failed_readiness_never_acquires_pins(self):
        with self.assertRaises(ValueError):
            self.model.admit("a", 1, ("backing",), ready=True, mapped_after_ready=False)
        self.assertFalse(self.model.pending)

    def test_detach_before_publication_releases_reservation(self):
        t = self.admit()
        self.assertFalse(self.model.observe_completion(t, independent=True))
        self.model.detach("a")
        self.assertFalse(self.model.pending)
        with self.assertRaises(ValueError):
            self.admit()
        self.assertNotEqual(t, self.admit("b"))

    def test_reservation_pins_backing_until_cancelled(self):
        t = self.admit(pins=("code", "buffers"))
        self.assertFalse(self.model.backing_releasable("code"))
        self.assertFalse(self.model.backing_releasable("buffers"))
        self.assertTrue(self.model.cancel_reservation(t))
        self.assertTrue(self.model.backing_releasable("code"))

    def test_unknown_publication_timeout_and_client_death_retain_pins(self):
        t = self.admit()
        self.model.begin_publication(t)
        self.assertTrue(self.model.leave_publication(t))
        self.assertFalse(self.model.cancel_reservation(t))
        self.assertFalse(self.model.observe_completion(t, independent=True, timed_out=True))
        self.model.detach("a")
        self.model.detach("a")
        self.assertTrue(self.model.pending[t].detached)
        self.assertEqual(self.model.pending[t].pins, ("backing",))
        with self.assertRaises(ValueError):
            self.admit("b", ("other",))
        self.assertFalse(self.model.observe_completion(replace(t, client="b"), independent=True))
        self.assertFalse(self.model.observe_completion(t, independent=False))
        self.assertFalse(self.model.observe_completion(t, independent=True, busy=True))
        self.assertFalse(self.model.observe_completion(replace(t, epoch=True), independent=True))
        self.assertFalse(self.model.backing_releasable("backing"))
        self.assertTrue(self.model.observe_completion(t, independent=True))
        self.assertTrue(self.model.backing_releasable("backing"))
        self.assertFalse(self.model.observe_completion(t, independent=True))
        self.admit("b", ("other",))

    def test_lost_epoch_cannot_complete_old_work_or_reclaim_capacity(self):
        t = self.admit()
        self.model.begin_publication(t)
        self.model.mark_published(t)
        self.assertTrue(self.model.leave_publication(t))
        self.model.lose_epoch()
        self.assertFalse(self.model.observe_completion(t, independent=True))
        self.assertFalse(self.model.observe_completion(replace(t, epoch=2), independent=True))
        with self.assertRaises(ValueError):
            self.admit()
        self.assertIn(t, self.model.pending)

    def test_busy_backing_cannot_be_reused_by_another_client(self):
        self.model = MockTransport(2)
        self.admit()
        with self.assertRaises(ValueError):
            self.admit("b")
        self.admit("b", ("other",))

    def test_loss_of_identity_blocks_admission_even_with_capacity(self):
        self.model = MockTransport(2)
        t = self.admit()
        self.model.lose_epoch()
        self.assertNotIn(t, self.model.pending)  # Publication never began.
        with self.assertRaises(ValueError):
            self.admit()
