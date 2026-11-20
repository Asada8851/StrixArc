# SPDX-License-Identifier: MIT
from itertools import permutations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mock_transport_contract import HostWait, MockTransport


class WaitStopTests(unittest.TestCase):
    def test_active_wait_and_gpu_retention_are_independent_stop_gates(self):
        for events in permutations(("stop", "detach", "complete", "leave")):
            with self.subTest(events=events):
                model = MockTransport()
                ticket = model.admit("a", model.epoch, ("backing",), ready=True, mapped_after_ready=True)
                model.begin_publication(ticket)
                self.assertTrue(model.leave_publication(ticket))
                wait = model.enter_wait("a")
                seen = set()
                for event in events:
                    seen.add(event)
                    if event == "stop":
                        self.assertEqual(model.request_stop(), {"complete", "leave"} <= seen)
                    elif event == "detach":
                        model.detach("a")
                    elif event == "complete":
                        self.assertTrue(model.observe_completion(ticket, independent=True))
                    elif event == "leave":
                        self.assertTrue(model.leave_wait(wait))
                    self.assertEqual(model.can_destroy(), {"stop", "complete", "leave"} <= seen)
                    self.assertEqual(wait in model.active_waits, "leave" not in seen)
                    self.assertEqual(model.backing_releasable("backing"), "complete" in seen)
                    if "stop" in seen or "detach" in seen:
                        with self.assertRaises(ValueError):
                            model.enter_wait("a")

    def test_quiescence_does_not_release_an_active_cpu_call(self):
        model = MockTransport()
        ticket = model.admit("a", model.epoch, ("backing",), ready=True, mapped_after_ready=True)
        model.begin_publication(ticket)
        self.assertTrue(model.leave_publication(ticket))
        first, second = model.enter_wait("a"), model.enter_wait("a")
        model.lose_epoch()
        with self.assertRaises(ValueError):
            model.enter_wait("a")
        self.assertFalse(model.request_stop())
        observation = model.capture_quiescence(ticket.epoch)
        self.assertEqual(model.accept_quiescence(observation), (ticket,))
        self.assertFalse(model.can_destroy())
        self.assertFalse(model.leave_wait(HostWait("a")))
        self.assertTrue(model.leave_wait(first))
        self.assertFalse(model.leave_wait(first))
        self.assertFalse(model.can_destroy())
        self.assertTrue(model.leave_wait(second))
        self.assertTrue(model.can_destroy())

    def test_ambiguous_publication_survives_close_stop_and_epoch_loss(self):
        model = MockTransport(capacity=2, byte_limit=4096, mapping_limit=3)
        pins = ("a-backing", "a-mapping")
        ticket = model.admit("a", model.epoch, pins, ready=True, mapped_after_ready=True,
                             retained_bytes=2048, mapping_count=2)
        wait = model.enter_wait("a")
        model.begin_publication(ticket)
        self.assertTrue(model.leave_publication(ticket))
        before_timeout = model.pending.copy()
        self.assertEqual(before_timeout[ticket].phase, "publication_unknown")
        self.assertFalse(model.observe_completion(ticket, independent=True, timed_out=True))
        self.assertEqual(model.pending, before_timeout)
        self.assertEqual(model.active_waits, {wait})

        model.detach("a")
        self.assertFalse(model.request_stop())
        model.lose_epoch()
        self.assertNotEqual(model.epoch, ticket.epoch)
        work = model.pending[ticket]
        self.assertEqual(work.phase, "publication_unknown")
        self.assertTrue(work.detached)
        self.assertEqual(work.pins, pins)
        self.assertEqual((work.retained_bytes, work.mapping_count), (2048, 2))
        for pin in pins:
            self.assertFalse(model.backing_releasable(pin))
        self.assertFalse(model.can_destroy())

        # A second client fits the remaining work, byte and mapping budgets.
        other_pins = ("b-backing", "b-mapping")
        with self.assertRaisesRegex(ValueError, "admission refused"):
            model.admit("b", model.epoch, other_pins, ready=True, mapped_after_ready=True,
                        retained_bytes=2048, mapping_count=1)
        with self.assertRaisesRegex(ValueError, "host wait refused"):
            model.enter_wait("b")
        self.assertEqual(model.pending, {ticket: work})
        self.assertEqual(model.active_waits, {wait})

        self.assertFalse(model.observe_completion(ticket, independent=True))
        self.assertEqual(model.pending, {ticket: work})
        self.assertEqual(model.active_waits, {wait})
        wrong_epoch = model.capture_quiescence(model.epoch)
        self.assertEqual(model.accept_quiescence(wrong_epoch), ())
        self.assertEqual(model.pending, {ticket: work})
        self.assertEqual(model.active_waits, {wait})
        self.assertFalse(model.can_destroy())

        observation = model.capture_quiescence(ticket.epoch)
        self.assertEqual(model.pending, {ticket: work})
        self.assertEqual(model.active_waits, {wait})
        self.assertFalse(model.can_destroy())
        self.assertEqual(model.accept_quiescence(observation), (ticket,))
        self.assertEqual(model.pending, {})
        self.assertEqual(model.accept_quiescence(observation), ())
        self.assertEqual(model.pending, {})
        self.assertFalse(model.observe_completion(ticket, independent=True))
        self.assertEqual(model.active_waits, {wait})
        self.assertFalse(model.can_destroy())
        self.assertTrue(model.leave_wait(wait))
        self.assertTrue(model.can_destroy())
        with self.assertRaisesRegex(ValueError, "admission refused"):
            model.admit("b", model.epoch, other_pins, ready=True, mapped_after_ready=True,
                        retained_bytes=2048, mapping_count=1)

    def test_active_publisher_blocks_release_until_exit_and_new_observation(self):
        model = MockTransport()
        earlier = model.admit("a", model.epoch, ("earlier",), ready=True, mapped_after_ready=True)
        model.begin_publication(earlier)
        self.assertTrue(model.leave_publication(earlier))
        ticket = model.admit("a", model.epoch, ("backing",), ready=True, mapped_after_ready=True)
        model.begin_publication(ticket)
        model.mark_published(ticket)
        self.assertFalse(model.observe_completion(ticket, independent=True))
        open_admission = model.capture_quiescence(ticket.epoch)
        self.assertFalse(model.request_stop())
        model.detach("a")
        model.lose_epoch()
        before = model.pending.copy()
        self.assertEqual(model.active_publishers, {ticket})
        early = model.capture_quiescence(ticket.epoch)
        first_presented_after_drain = model.capture_quiescence(ticket.epoch)
        self.assertFalse(open_admission.admission_closed)
        self.assertTrue(early.admission_closed)
        self.assertFalse(early.publishers_drained)
        self.assertEqual(model.accept_quiescence(early), ())
        self.assertEqual(model.pending, before)
        self.assertFalse(model.backing_releasable("earlier"))
        self.assertFalse(model.backing_releasable("backing"))
        self.assertFalse(model.can_destroy())

        self.assertTrue(model.leave_publication(ticket))
        self.assertFalse(model.leave_publication(ticket))
        self.assertEqual(model.active_publishers, set())
        self.assertEqual(model.pending, before)
        self.assertFalse(model.backing_releasable("earlier"))
        self.assertFalse(model.backing_releasable("backing"))
        self.assertFalse(model.can_destroy())

        for stale in (early, first_presented_after_drain, open_admission):
            self.assertEqual(model.accept_quiescence(stale), ())
            self.assertEqual(model.pending, before)
            self.assertFalse(model.can_destroy())
        fresh = model.capture_quiescence(ticket.epoch)
        self.assertEqual(model.pending, before)
        self.assertEqual(model.accept_quiescence(fresh), (earlier, ticket))
        self.assertTrue(model.backing_releasable("earlier"))
        self.assertTrue(model.backing_releasable("backing"))
        self.assertTrue(model.can_destroy())
