# SPDX-License-Identifier: MIT
"""Enumerate abstract event schedules, not OS thread schedules."""
from itertools import permutations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mock_transport_contract import MockTransport


def exercise(test, events):
    model = MockTransport(1)
    ticket = model.admit("client", model.epoch, ("backing",), ready=True, mapped_after_ready=True)
    early = model.capture_quiescence(ticket.epoch)
    test.assertFalse(early.admission_closed)
    test.assertTrue(early.publishers_drained)
    history = []
    for event in events:
        history.append(event)
        first_boundary = next((e for e in history if e in ("publish", "close", "stop", "lose_epoch")), None)
        published = first_boundary == "publish"
        completed = (published and "complete" in history and history.index("publish") < history.index("complete") and
                     ("lose_epoch" not in history or history.index("complete") < history.index("lose_epoch")))
        if event == "publish":
            if published:
                model.begin_publication(ticket)
                test.assertTrue(model.leave_publication(ticket))
            else:
                with test.assertRaises((KeyError, ValueError)):
                    model.begin_publication(ticket)
        elif event == "close":
            model.detach("client")
        elif event == "stop":
            test.assertEqual(model.request_stop(), not published or completed)
        elif event == "lose_epoch":
            model.lose_epoch()
        elif event == "complete":
            test.assertEqual(model.observe_completion(ticket, independent=True), completed)

        reserved = first_boundary is None
        retained = reserved or (published and not completed)
        test.assertEqual(len(model.pending), int(retained))
        test.assertEqual(model.backing_releasable("backing"), not retained)
        if retained:
            # Rejected admission must leave the entry and accounting untouched.
            before = model.pending.copy()
            with test.assertRaises(ValueError):
                model.admit("other", model.epoch, ("another-backing",), ready=True, mapped_after_ready=True)
            test.assertEqual(model.pending, before)
    if retained:
        before = model.pending.copy()
        test.assertFalse(model.request_stop())
        test.assertEqual(model.accept_quiescence(early), ())
        test.assertFalse(model.backing_releasable("backing"))
        fresh = model.capture_quiescence(ticket.epoch)
        test.assertEqual(model.pending, before)
        test.assertEqual(model.accept_quiescence(fresh), (ticket,))
        test.assertEqual(model.accept_quiescence(fresh), ())
        test.assertTrue(model.backing_releasable("backing"))
        test.assertTrue(model.request_stop())


class TransportInterleavingTests(unittest.TestCase):
    def test_all_close_stop_completion_orders(self):
        for order in permutations(("publish", "close", "stop", "complete")):
            with self.subTest(order=order):
                exercise(self, order)

    def test_all_orders_with_queue_identity_loss(self):
        for order in permutations(("publish", "close", "stop", "complete", "lose_epoch")):
            with self.subTest(order=order):
                exercise(self, order)
