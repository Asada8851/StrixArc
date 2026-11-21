"""Host model of the KIQ SET_RESOURCES publication verdict (host-only, deterministic).

Models build 58u sources (audit tree /home/asada/git/StrixArc, HEAD 3567988):
  - tools/phxctl/mesboot.c kiq_setres L646-663: packet written to the KIQ ring, scratch
    register polled for up to 500 ms, then rptr read (L656-663); the comment at L642-644
    says the rptr, not the scratch write, is what proves the packet went through; the
    whole path is off by default (MESBOOT_SETRES), so the absence of the
    "kiq: SET_RESOURCES" log line means the switch was off, not that it failed.
  - src/phxbringup/PhxBringup.cpp L1332: the exact-mode tally reads the latched GLOBAL
    fault status after completion; L1312-1315: faultPoll() clears that latch, so a
    tally read after a clearing faultPoll is UNKNOWN, not "zero faults".

No GPU, IOKit, network or file access. Proof boundary: this models verdict
interpretation only; it does not qualify G3-06 on hardware.
"""

import unittest
from enum import Enum


class Outcome(Enum):
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    UNCERTAIN = "UNCERTAIN"
    ACCEPTED = "ACCEPTED"
    UNKNOWN = "UNKNOWN"


def setres_verdict(line_present, packet_written, ring_dw, rptr, scratch_seen, poll_ms):
    """Classify one kiq_setres attempt (mesboot.c L646-663).

    line_present: the "kiq: SET_RESOURCES ..." line was emitted (switch on).
    packet_written / ring_dw: packet dwords written to the ring / ring total written.
    rptr: KIQ read pointer reported after the poll (L661-663).
    scratch_seen: scratch register matched during the poll (L659-660).
    poll_ms: elapsed poll time, capped at the 500 ms first-poll budget (L659).
    """
    if not line_present or not packet_written:
        # Absence of the line means the switch was off, not a failed attempt.
        return Outcome.NOT_ATTEMPTED
    if rptr >= ring_dw:
        # Full rptr = KIQ read the whole packet; scratch and timeout wording do not
        # change the verdict ("NOT DONE ... rptr 11 of 11" is read/accepted, L642-644).
        return Outcome.ACCEPTED
    # Partial rptr: publication cannot be established either way.
    return Outcome.UNCERTAIN


def fault_tally(status_latched, latch_cleared_by_fault_poll):
    """Read the exact-mode fault tally (PhxBringup.cpp L1332 after L1312-1315)."""
    if latch_cleared_by_fault_poll:
        # faultPoll cleared the latched global status; a later zero is not evidence.
        return Outcome.UNKNOWN
    return status_latched


class BringupPublicationModel(unittest.TestCase):
    def test_absent_line_is_off_not_failure(self):
        """No "kiq: SET_RESOURCES" line => switch off => NOT_ATTEMPTED (mesboot.c L645, L662-663)."""
        v = setres_verdict(line_present=False, packet_written=False,
                           ring_dw=11, rptr=0, scratch_seen=False, poll_ms=0)
        self.assertIs(v, Outcome.NOT_ATTEMPTED)
        self.assertNotIn(v, (Outcome.UNCERTAIN,))  # absence is not a failure signal

    def test_full_rptr_without_scratch_is_accepted(self):
        """rptr 11 of 11 with scratch absent: packet accepted; scratch is NOT the
        completion criterion (mesboot.c L642-644, L659-663)."""
        v = setres_verdict(line_present=True, packet_written=True,
                           ring_dw=11, rptr=11, scratch_seen=False, poll_ms=500)
        self.assertIs(v, Outcome.ACCEPTED)

    def test_partial_rptr_is_uncertain(self):
        """Partial rptr: publication not established either way (mesboot.c L661-663)."""
        v = setres_verdict(line_present=True, packet_written=True,
                           ring_dw=11, rptr=5, scratch_seen=False, poll_ms=200)
        self.assertIs(v, Outcome.UNCERTAIN)

    def test_500ms_poll_timeout_with_full_rptr_is_accepted(self):
        """First poll hit the 500 ms budget but rptr is full: ACCEPTED, never a
        failure/uncertain verdict (mesboot.c L659-663; "NOT DONE in 500 ms,
        rptr 11 of 11" wording is not an operation timeout)."""
        v = setres_verdict(line_present=True, packet_written=True,
                           ring_dw=11, rptr=11, scratch_seen=False, poll_ms=500)
        self.assertIs(v, Outcome.ACCEPTED)
        self.assertNotIn(v, (Outcome.NOT_ATTEMPTED, Outcome.UNCERTAIN))

    def test_scratch_present_same_verdict_as_absent(self):
        """Scratch matched and scratch absent with full rptr give one verdict
        (mesboot.c L659-663): ACCEPTED, identical to the no-scratch case."""
        with_scratch = setres_verdict(line_present=True, packet_written=True,
                                      ring_dw=11, rptr=11, scratch_seen=True, poll_ms=15)
        without = setres_verdict(line_present=True, packet_written=True,
                                 ring_dw=11, rptr=11, scratch_seen=False, poll_ms=500)
        self.assertIs(with_scratch, without)
        self.assertIs(with_scratch, Outcome.ACCEPTED)

    def test_tally_read_after_latch_clear_is_unknown(self):
        """Tally read after faultPoll cleared the latch is UNKNOWN, not "zero
        faults" (PhxBringup.cpp L1312-1315 clear; L1332 latched global read)."""
        self.assertIs(fault_tally(status_latched=0, latch_cleared_by_fault_poll=True),
                      Outcome.UNKNOWN)
        # Without the clearing poll the latched value is reported as observed.
        self.assertEqual(fault_tally(status_latched=0, latch_cleared_by_fault_poll=False), 0)
        self.assertEqual(fault_tally(status_latched=75, latch_cleared_by_fault_poll=False), 75)


if __name__ == "__main__":
    unittest.main()
