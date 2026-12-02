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
        self.fseq_gen = [0] * HISTORY_SLOTS  # adopt epoch each entry was submitted under (WAITSEQ token)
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
        self.adopt_gen = 0  # PhxBringup.cpp:462,1825,2083: bumps on every queue (re-)adopt

    # -- driver-shaped operations -------------------------------------------

    def adopt_queue(self, qi):  # PhxBringup.cpp:1810, 1819-1820
        q = self.queues[qi]
        q.fseq = [0] * HISTORY_SLOTS  # bzero(&q,...): history wiped
        q.fseq_gen = [0] * HISTORY_SLOTS
        q.head = q.tail = 0
        self.adopt_gen += 1  # PhxBringup.cpp:1825/2083: new incarnation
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
        qp.fseq_gen[qp.tail & 63] = self.adopt_gen  # PhxBringup.cpp:2021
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

    def observe_fence_stable(self, qi, mid=None, retries=4):  # PhxBringup.cpp:1914-1932 (guard 3)
        """hi -> lo -> hi, accept only if hi is unchanged; after retries return 0 (fail-closed)."""
        q = self.queues[qi]
        for _ in range(retries):
            hi1 = q.fence_hi
            if mid:
                mid()
            lo = q.fence_lo
            if mid:
                mid()
            hi2 = q.fence_hi
            if hi1 == hi2:
                value = lo | (hi1 << 32)
                self.last_observed = value
                self.last_observation_atomic = True
                return value
        self.last_observed = 0
        self.last_observation_atomic = False
        return 0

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

    def gpu_seq_done_token(self, seq, gen):  # PhxBringup.cpp:1941-1957 (opt-in incarnation token)
        """gen == 0 keeps the legacy answer; nonzero is fail-closed."""
        if gen != 0 and gen != self.adopt_gen:  # PhxBringup.cpp:1942-1943
            return False
        if gen == 0 and seq <= self.gpu_retired():
            return True
        for qi, q in enumerate(self.queues):
            if not q.ready:
                continue
            for i in range(q.head, q.tail):
                if q.fseq[i & 63] == seq:
                    return (gen == 0 or q.fseq_gen[i & 63] == gen) and self.queue_fence(qi) >= seq
        return gen == 0 and seq <= self.g_seq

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


# --- fence identity: the uniqueness gap (PhxBringup.cpp:1804-1806) ---------
#
# adoptQueue validates each field on its own (range/alignment) and never compares
# the two queues' fenceOff. The model below keeps that shape: a per-field check
# with no cross-queue state, plus the smallest guard that would reject an alias.
# This is a host model only; the kext change is NOT approved and not made.

def current_fence_field_ok(fence_off, fence_end):
    """Exact shape of 1804-1806 for the fence field: alignment + inside aperture."""
    return (fence_off & 7) == 0 and fence_off + 8 <= fence_end


def current_fence_pair_ok(fence_off, fence_end, other):
    """Today: two queues may name the same word; only the field itself is checked."""
    return current_fence_field_ok(fence_off, fence_end) and current_fence_field_ok(other, fence_end)


def proposed_fence_pair_ok(fence_off, fence_end, other):
    """Minimal guard for the COMPLETION_CONTRACT: reserve the 8-byte word per queue."""
    if not (current_fence_field_ok(fence_off, fence_end) and current_fence_field_ok(other, fence_end)):
        return False
    return fence_off + 8 <= other or other + 8 <= fence_off


class FenceUniquenessTests(unittest.TestCase):
    def test_equal_fence_off_is_accepted_today(self):
        """1804-1806: same word for both queues passes; the alias scenarios above
        are therefore reachable through the debug adopt path (R1: not a client)."""
        self.assertTrue(current_fence_pair_ok(0x2550000, 0x40000000, 0x2550000))

    def test_proposed_guard_rejects_the_alias(self):
        """The contract's minimal fix: reject overlapping fence words, allow neighbours."""
        self.assertFalse(proposed_fence_pair_ok(0x2550000, 0x40000000, 0x2550000))
        self.assertFalse(proposed_fence_pair_ok(0x2550000, 0x40000000, 0x2550004))
        self.assertTrue(proposed_fence_pair_ok(0x2550000, 0x40000000, 0x2550008))


# --- incarnation token (PhxBringup.cpp:462,1825,2021,2083,3371,4184-4203) ----
# Opt-in: WAITSEQ in[2] == 0 keeps the legacy answer; nonzero must equal the
# epoch QUERYINFO reserved[3] had at submit time and the seq must still be in a
# live queue's history with its fence past it. These tests pin the new
# fail-closed branch only; they are a host model, not hardware evidence.

class IncarnationTokenTests(unittest.TestCase):
    def _ready(self):
        m = CompletionProvenanceModel()
        m.adopt_queue(0)  # compute only
        return m, m.adopt_gen

    def test_token_zero_keeps_legacy_answer(self):
        """No token means the old behaviour, including the CPU-seeded fence."""
        m, _ = self._ready()
        s = m.gpu_submit(gfx=False)  # not executed
        # token 0 must be indistinguishable from the pre-patch answer, defects included
        self.assertEqual(m.gpu_seq_done_token(s, 0), m.gpu_seq_done(s))
        self.assertFalse(m.gpu_seq_done_token(s, 0))  # seed was 0 here: not done

    def test_current_epoch_and_fence_past_seq(self):
        m, gen = self._ready()
        s = m.gpu_submit(gfx=False)
        m.gpu_complete(s)
        self.assertTrue(m.gpu_seq_done_token(s, gen))

    def test_current_epoch_but_fence_below_seq(self):
        m, gen = self._ready()
        s = m.gpu_submit(gfx=False)
        self.assertFalse(m.gpu_seq_done_token(s, gen))

    def test_old_epoch_after_readopt_is_not_certified(self):
        """The guarantee-2 gap the token closes: reseed (1819-1820) makes the
        legacy path say done, but the old token must not."""
        m, gen = self._ready()
        s = m.gpu_submit(gfx=False)
        m.gpu_complete(s)
        m.adopt_queue(0)  # history wiped, fence reseeded to g_seq >= s
        self.assertTrue(m.gpu_seq_done_token(s, 0))       # legacy still fail-open
        self.assertFalse(m.gpu_seq_done_token(s, gen))    # token is not fooled

    def test_old_epoch_while_other_queue_history_survives(self):
        """An adopt of another queue bumps the epoch but leaves queue 0's
        history intact; the old token must still be rejected (the check is
        against the current epoch, not just the entry stamp)."""
        m, gen = self._ready()
        s = m.gpu_submit(gfx=False)
        m.gpu_complete(s)
        m.adopt_queue(1)  # bumps adopt_gen; queue 0 history untouched
        self.assertTrue(m.gpu_seq_done_token(s, 0))
        self.assertFalse(m.gpu_seq_done_token(s, gen))

    def test_evicted_seq_with_token_is_not_certified(self):
        m, gen = self._ready()
        s = m.gpu_submit(gfx=False)
        m.gpu_complete(s)
        for _ in range(HISTORY_SLOTS):
            m.gpu_submit(gfx=False)
            m.gpu_complete(m.g_seq)
        self.assertNotIn(s, [m.queues[0].fseq[i & 63] for i in range(m.queues[0].head, m.queues[0].tail)])
        self.assertFalse(m.gpu_seq_done_token(s, gen))


# --- stable fence observation (PhxBringup.cpp:1914-1932, guarantee 3) -------
# Approach A: hi -> lo -> hi, accept only when hi did not change, bounded
# retries, otherwise 0 (which fails every fence >= seq check). Detection, not
# a proof of BAR0 atomicity: hardware remains UNKNOWN.

class StableObservationTests(unittest.TestCase):
    def _model(self, hi, lo):
        m = CompletionProvenanceModel()
        m.adopt_queue(0)
        m.queues[0].fence_hi, m.queues[0].fence_lo = hi, lo
        return m

    def test_stable_word_is_returned(self):
        m = self._model(0x11223344, 0x55667788)
        self.assertEqual(m.observe_fence_stable(0), 0x1122334455667788)
        self.assertTrue(m.last_observation_atomic)

    def test_one_shot_change_yields_the_new_value(self):
        m = self._model(1, 0xFFFFFFFF)
        state = {"done": False}

        def mid():
            if not state["done"]:
                state["done"] = True
                m.write_fence(0, 0x200000000)

        self.assertEqual(m.observe_fence_stable(0, mid), 0x200000000)  # never old_hi|new_lo
        self.assertTrue(m.last_observation_atomic)

    def test_continuously_changing_hi_is_fail_closed(self):
        m = self._model(1, 0)

        def mid():
            m.queues[0].fence_hi += 1

        self.assertEqual(m.observe_fence_stable(0, mid), 0)
        self.assertFalse(m.last_observation_atomic)


if __name__ == "__main__":
    unittest.main()
