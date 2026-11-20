# SPDX-License-Identifier: MIT
"""Host-only CPU model of audited build58 completion semantics (PhxBringup.cpp,
dirty tree 3567988). No hardware, no GPU, no IOKit: a fake ring + fake queue
fence reproduce the cited defects so the fail-closed provenance classifier can
be exercised. Results of this model are NOT hardware evidence; G3 stays NO-GO.
See docs/COMPLETION_PROVENANCE_HARNESS.md."""

import unittest

HISTORY_SLOTS = 64  # PhxBringup.cpp:1912,1935-1937 index wrap (`i & 63`)

# Outcomes. COMPLETED is emitted only by the positive control; every cited
# defect path must land on UNKNOWN or INCOMPLETE (fail-closed).
COMPLETED, INCOMPLETE, UNKNOWN = "COMPLETED", "INCOMPLETE", "UNKNOWN"


class FakeQueue:
    """Mirrors one GpuQueue: 64-entry fseq history + one 64-bit fence slot.

    Optional `fence_ref=[lo, hi]` aliases the fence onto shared storage so two
    queues observe one fence word; without it the queue owns a private word
    (default behaviour, unchanged).
    """

    def __init__(self, is_gfx, fence_ref=None):
        self.ready = False
        self.is_gfx = is_gfx
        self.fseq = [0] * HISTORY_SLOTS
        self.head = self.tail = 0
        self._fence = fence_ref if fence_ref is not None else [0, 0]  # two separate 32-bit words (1899-1902)
        self.cpu_seeded = False

    @property
    def fence_lo(self):
        return self._fence[0]

    @fence_lo.setter
    def fence_lo(self, value):
        self._fence[0] = value

    @property
    def fence_hi(self):
        return self._fence[1]

    @fence_hi.setter
    def fence_hi(self, value):
        self._fence[1] = value


class CompletionProvenanceModel:
    def __init__(self):
        self.g_seq = 0  # tests may jump this to model long uptime
        self.queues = [FakeQueue(False), FakeQueue(True)]  # 0=compute, 1=gfx
        self.gpu_ready = False
        self.intent = {}    # seq -> queue index requested by caller
        self.landed = {}    # seq -> queue index that stored the entry
        self.emitted = set()    # seqs whose label was allocated
        self.executed = set()   # ground truth: fake GPU actually finished
        self.last_observed = None
        self.last_observation_atomic = True

    # -- driver-shaped operations -------------------------------------------

    def adopt_queue(self, qi):  # PhxBringup.cpp:1810, 1819-1820
        q = self.queues[qi]
        q.fseq = [0] * HISTORY_SLOTS  # bzero(&q,...): history wiped
        q.head = q.tail = 0
        q.fence_lo = self.g_seq & 0xFFFFFFFF  # fence seeded from CPU, not GPU
        q.fence_hi = self.g_seq >> 32
        q.cpu_seeded = True
        q.ready = True
        self.gpu_ready = True

    def stop_queue(self, qi):
        self.queues[qi].ready = False
        self.gpu_ready = any(q.ready for q in self.queues)

    def gpu_submit(self, gfx, post=True):
        # PhxBringup.cpp:1944: with one queue missing, the other runs both.
        if gfx:
            qp = self.queues[1] if self.queues[1].ready else self.queues[0]
        else:
            qp = self.queues[0] if self.queues[0].ready else self.queues[1]
        if not qp.ready:
            return None
        qi = self.queues.index(qp)
        self.g_seq += 1  # label allocated
        seq = self.g_seq
        self.emitted.add(seq)
        self.intent[seq] = 1 if gfx else 0  # queue the caller asked for
        if not post:  # ring write aborted after label allocation
            self.landed[seq] = None
            return seq
        qp.fseq[qp.tail & 63] = seq
        qp.tail += 1
        self.landed[seq] = qi
        return seq

    def gpu_complete(self, seq):  # fake GPU retires work; in-order per queue
        qi = self.landed.get(seq)
        if qi is None:
            raise AssertionError("cannot complete unposted seq")
        self.write_fence(qi, seq)
        self.executed.add(seq)

    def fault_rewind(self, qi, seq):  # faultPoll recovery: IB never finished
        self.landed[seq] = None
        self.executed.discard(seq)

    def write_fence(self, qi, value):
        q = self.queues[qi]
        q.fence_lo, q.fence_hi = value & 0xFFFFFFFF, value >> 32
        q.cpu_seeded = False

    def observe_fence(self, qi, mid=None):  # PhxBringup.cpp:1899-1902
        q = self.queues[qi]
        lo = q.fence_lo  # two separate 32-bit reads; `mid` = concurrent writer
        if mid:
            mid()
        hi = q.fence_hi
        value = lo | (hi << 32)
        self.last_observed = value
        self.last_observation_atomic = (q.fence_lo == lo and q.fence_hi == hi)
        return value

    def queue_fence(self, qi):
        return self.observe_fence(qi)

    def gpu_retired(self):  # PhxBringup.cpp:1905-1921
        r = self.g_seq
        for q in self.queues:
            if not q.ready:
                continue
            done = self.queue_fence(self.queues.index(q))
            for i in range(q.head, q.tail):
                if q.fseq[i & 63] > done:
                    if q.fseq[i & 63] - 1 < r:
                        r = q.fseq[i & 63] - 1
                    break
        return r

    def gpu_seq_done(self, seq):  # PhxBringup.cpp:1926-1940 (driver verdict)
        if seq <= self.gpu_retired():
            return True
        for qi, q in enumerate(self.queues):
            if not q.ready:
                continue
            for i in range(q.head, q.tail):
                if q.fseq[i & 63] == seq:  # single slot; any >= satisfies
                    return self.queue_fence(qi) >= seq
        return seq <= self.g_seq  # empty-history fallback (1939)

    def waitseq(self):  # PhxBringup.cpp:4200-4203
        if not self.gpu_ready:
            return {"busy": False, "retired": self.g_seq, "emitted": self.g_seq}
        retired = self.gpu_retired()
        return {"busy": retired < self.g_seq, "retired": retired, "emitted": self.g_seq}

    # -- fail-closed provenance classifier (harness policy) ------------------

    def classify(self, seq, mid=None):  # no incarnation token exists anywhere
        if not self.gpu_seq_done(seq):
            return INCOMPLETE if seq in self.emitted else UNKNOWN
        for qi, q in enumerate(self.queues):
            if not q.ready:
                continue
            if not any(q.fseq[i & 63] == seq for i in range(q.head, q.tail)):
                continue
            fence = self.observe_fence(qi, mid)
            if not self.last_observation_atomic:  # torn 64-bit observation
                return UNKNOWN
            if fence != seq:  # 1936-1937: later label M satisfied N
                return UNKNOWN
            if self.intent.get(seq) != qi:  # 1944: queue fallback
                return UNKNOWN
            return COMPLETED
        return UNKNOWN  # 1939 fallback or 4200-4203 synthetic retirement


class CompletionProvenanceTests(unittest.TestCase):
    def test_fault_then_later_label(self):
        """Models 1936-1937: N faulted, later M>=N satisfies N's single slot."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        n = m.gpu_submit(gfx=False)
        later = m.gpu_submit(gfx=False)
        m.fault_rewind(0, n)
        m.gpu_complete(later)
        self.assertTrue(m.gpu_seq_done(n))  # driver claims done
        self.assertNotEqual(m.classify(n), COMPLETED)
        self.assertIn(m.classify(n), (UNKNOWN, INCOMPLETE))

    def test_adoption_after_observe(self):
        """Models 1810, 1819-1820 + 1939: adoption mid-flight fabricates done."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        seq = m.gpu_submit(gfx=False)
        self.assertEqual(m.classify(seq), INCOMPLETE)  # pending, fence < seq
        m.adopt_queue(0)  # wipes history, CPU-seeds fence at g_seq >= seq
        self.assertTrue(m.gpu_seq_done(seq))
        self.assertNotEqual(m.classify(seq), COMPLETED)
        self.assertIn(m.classify(seq), (UNKNOWN, INCOMPLETE))

    def test_adoption_wipe_history(self):
        """Models 1810 + 1939: truly completed N becomes unverifiable after re-adoption."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        seq = m.gpu_submit(gfx=False)
        m.gpu_complete(seq)
        self.assertEqual(m.classify(seq), COMPLETED)  # same incarnation, contiguous
        m.adopt_queue(0)  # bzero(&q): evidence erased, fence reseeded
        self.assertTrue(m.gpu_seq_done(seq))  # driver still says done
        self.assertNotEqual(m.classify(seq), COMPLETED)
        self.assertIn(m.classify(seq), (UNKNOWN, INCOMPLETE))

    def test_history_wrap(self):
        """Models 1905-1921: eviction by index wrap; fallback returns gSeq (1939)."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        first = m.gpu_submit(gfx=False)
        for _ in range(HISTORY_SLOTS):
            m.gpu_submit(gfx=False)  # first slot overwritten, head frozen
        self.assertEqual(m.queues[0].fseq[(first - 1) & 63], first + HISTORY_SLOTS)
        self.assertTrue(m.gpu_seq_done(first))
        self.assertNotEqual(m.classify(first), COMPLETED)
        self.assertIn(m.classify(first), (UNKNOWN, INCOMPLETE))

    def test_fence_reuse(self):
        """Models 1936-1937: one 64-bit slot; completed M leaves N inexact."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        n = m.gpu_submit(gfx=False)
        mid = m.gpu_submit(gfx=False)
        m.gpu_complete(n)
        self.assertEqual(m.classify(n), COMPLETED)
        m.gpu_complete(mid)  # slot now describes mid, not n
        self.assertTrue(m.gpu_seq_done(n))
        self.assertNotEqual(m.classify(n), COMPLETED)
        self.assertIn(m.classify(n), (UNKNOWN, INCOMPLETE))

    def test_skipped_work_advanced_label(self):
        """Models 1939: label allocated but ring post aborted; fallback says done."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        skipped = m.gpu_submit(gfx=False, post=False)
        self.assertTrue(m.gpu_seq_done(skipped))  # seq <= g_seq, no history entry
        self.assertNotEqual(m.classify(skipped), COMPLETED)
        self.assertIn(m.classify(skipped), (UNKNOWN, INCOMPLETE))

    def test_queue_missing(self):
        """Models 4200-4203: WAITSEQ !gpuReady path returns retired=emitted."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        seq = m.gpu_submit(gfx=False)  # never completed
        m.stop_queue(0)
        w = m.waitseq()
        self.assertFalse(w["busy"])
        self.assertEqual(w["retired"], w["emitted"])  # synthetic retirement
        self.assertTrue(m.gpu_seq_done(seq))
        self.assertNotEqual(m.classify(seq), COMPLETED)
        self.assertIn(m.classify(seq), (UNKNOWN, INCOMPLETE))

    def test_torn_read(self):
        """Models 1899-1902: two separate 32-bit reads mix halves of two values."""
        m = CompletionProvenanceModel()
        m.g_seq = 0x1_FFFFFFFE  # lo half near the 32-bit carry boundary
        m.adopt_queue(0)
        n = m.gpu_submit(gfx=False)  # 0x1_FFFFFFFF
        later = m.gpu_submit(gfx=False)  # 0x2_00000000
        m.gpu_complete(n)
        self.assertTrue(m.gpu_seq_done(n))
        outcome = m.classify(n, mid=lambda: m.gpu_complete(later))
        self.assertNotEqual(outcome, COMPLETED)
        self.assertIn(outcome, (UNKNOWN, INCOMPLETE))
        self.assertFalse(m.last_observation_atomic)
        self.assertNotEqual(m.last_observed, n)  # observed word matches no state
        self.assertNotEqual(m.last_observed, later)

    def test_queue_fallback(self):
        """Models 1944: compute submit lands on gfx; completion is misattributed."""
        m = CompletionProvenanceModel()
        m.adopt_queue(1)  # only gfx adopted
        seq = m.gpu_submit(gfx=False)  # fallback: compute intent -> gfx queue
        self.assertEqual(m.landed[seq], 1)
        m.gpu_complete(seq)
        self.assertTrue(m.gpu_seq_done(seq))
        self.assertNotEqual(m.classify(seq), COMPLETED)
        self.assertIn(m.classify(seq), (UNKNOWN, INCOMPLETE))

    def test_positive_control_same_incarnation(self):
        """Control: contiguous success in one adoption proves the gate is not stuck."""
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        seq = m.gpu_submit(gfx=False)
        m.gpu_complete(seq)
        self.assertTrue(m.gpu_seq_done(seq))
        self.assertEqual(m.classify(seq), COMPLETED)

    def test_classifier_is_observational(self):
        """Hidden ground truth must never change the verdict."""
        m1 = CompletionProvenanceModel()
        m1.adopt_queue(0)
        seq = m1.gpu_submit(gfx=False)
        m1.gpu_complete(seq)
        m2 = CompletionProvenanceModel()
        m2.adopt_queue(0)
        seq2 = m2.gpu_submit(gfx=False)
        m2.gpu_complete(seq2)
        m2.executed.discard(seq2)  # work skipped while the label advanced
        self.assertEqual(seq, seq2)  # identical ring/fence/intent observables
        self.assertNotEqual(m1.executed, m2.executed)  # hidden truth differs
        self.assertEqual(m1.classify(seq), m2.classify(seq))
        self.assertEqual(m1.classify(seq), COMPLETED)

    def _aliased_model(self):
        """Model with both queues aliasing one fence word (shared fence_ref)."""
        m = CompletionProvenanceModel()
        shared = [0, 0]
        m.queues = [FakeQueue(False, shared), FakeQueue(True, shared)]
        return m

    def test_exact_mode_done_cpu_seed_alias(self):
        """CPU seed (PhxBringup.cpp:1818-1820) via adoptQueue of a second queue
        sharing one fence word fabricates done for queue 0's pending seq: the
        driver only range-checks the label (1804-1806) and the exact-mode poll
        (2019-2021) reads the fence pair (1898-1901) that the adoption just
        reseeded at gSeq > s, so queue 0 never saw its own work retire."""
        m = self._aliased_model()
        m.adopt_queue(0)
        s = m.gpu_submit(gfx=False)  # lands in queue 0 history, never completed
        m.gpu_submit(gfx=False)      # advances gSeq past s
        m.adopt_queue(1)  # later adoption CPU-seeds the shared word at gSeq > s
        self.assertTrue(m.gpu_seq_done(s))  # driver claims done
        self.assertNotEqual(m.classify(s), COMPLETED)
        self.assertEqual(m.classify(s), UNKNOWN)  # fence(s) != s: seeded, not earned

    def test_exact_mode_done_fence_alias(self):
        """RELEASE_MEM writes the seq into the one fence slot (PhxBringup.cpp:
        1992-1998); when compute and gfx queues alias that word, gfx completing
        M > s satisfies s's exact-mode poll (range check 1804-1806, fence read
        1898-1901, poll 2019-2021) though queue 0's work never ran."""
        m = self._aliased_model()
        m.adopt_queue(0)
        m.adopt_queue(1)
        s = m.gpu_submit(gfx=False)  # queue 0, never executed
        self.assertEqual(m.classify(s), INCOMPLETE)  # pending before alias bites
        later = m.gpu_submit(gfx=True)  # queue 1 label M > s
        m.gpu_complete(later)  # gfx RELEASE_MEM writes M into the shared word
        self.assertTrue(m.gpu_seq_done(s))
        self.assertNotEqual(m.classify(s), COMPLETED)
        self.assertEqual(m.classify(s), UNKNOWN)  # fence == M != s: not its own


if __name__ == "__main__":
    unittest.main()
