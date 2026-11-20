# Transport ownership contract — offline model only

Build 58 does not meet this contract. See [FIRST_READBACK_GATE](FIRST_READBACK_GATE.md)
for the source audit. This is not a driver patch, API specification, or hardware test plan.

| State or event | Required behavior |
|---|---|
| Admission | Refuse if the queue identity is stale or unknown, mapping predates readiness, or capacity is exhausted. Reserve capacity and retain all backing before crossing the publication boundary. The model uses symbolic backing identities, not addresses. |
| Publication not yet attempted | Release the reservation if cancelled or the client closes, but only when it is proven no GPU-side effect could have occurred. |
| Publication uncertain or confirmed | Keep the work and all pins in an owner whose lifetime is independent of the client. Timeout, error, or client death does not imply cancellation. |
| Completion | Accept only affirmative evidence tied to the exact accepted work and queue incarnation. A sequence alone, software retirement or a timeout does not qualify. Replaying a completion cannot release anything twice. CPU visibility/readback is a separate gate. |
| Lost queue identity | Refuse new work even with capacity available. Retain possibly in-flight backing. Neither a new epoch nor an old fence value establishes quiescence. |

`mock_transport_contract.py` exercises these transitions on one abstract compute queue.
It separately budgets work items, retained bytes and mapping entries; quarantine consumes all
three. A stop request closes admission and cancels only reservations that never began
publication. Mock destruction is permitted only after the ledger empties. A fabricated
whole-incarnation quiescence observation can end retention if it certifies *no future access*
by that incarnation after admission closes. It cannot imply successful work, visibility,
or recovery; repeated or mismatched evidence cannot release a different incarnation's work.
There is no real evidence producer here. The model is sequential and does not prove concurrent
safety, actual pinning, alias detection, or trustworthy attribution in a driver.

## Candidate ownership boundary from build 58

The object owning the queue and GPUVM (`PhxBringup`, distinct from each user client) is the
logical lifetime boundary for an in-flight ledger. This is a recommendation, not an existing
retention capability. The ledger must own the backing resources *and* usable mappings/context,
not merely a numeric handle or the user client's notification token. Restrict the first design
to driver-allocated memory: `doBoCreate` constructs a kernel-task memory descriptor, but
the existing BO reference belongs to the native client, not its PhxAccel proxy. Host imports have a different contract:
`doBoImportHost` prepares task pages and `boRelease` calls `complete()` before `release()`.
An extra descriptor reference alone does not defer `complete()` or prove pages survive task
death. Imports are excluded from the first design pending a separate audit.

The service boundary must survive client close **and** prevent destruction while work may
still access resources. Current `PhxBringup::stop` releases queue-related storage and VM table
chunks; `clientClose` and `vmidFree` have the independent gaps described in the source audit.
The finalizer `free()` uses the opposite order from `clientClose()`, but that is not a fix:
its context wait can still fall through. The reviewed source does not establish IOKit stop
ordering or adopted-queue quiescence. This is why a user-client-owned list, or even a new
service-owned list without a stop/unload guard, would not meet the contract. References from the dirty build 58 source:
`PhxBringup.cpp:733–820,3199–3222,3398–3460,3578–3585,3640–3681`.

Quarantine ends only on trusted exact-work completion while identity is still valid, or on
trusted proof that the old execution incarnation cannot access its retained mappings or
backing again, including outstanding memory activity. No producer for the second proof was
established in build 58. Overflow and lack of proof must block admission/teardown rather than
evicting entries or recycling mappings. This is an acceptance criterion, not a reset recipe.

Before touching production, review where the transport will linearize admission, publication,
completion and client detach; who owns retained backing; and what trusted evidence could end
quarantine. Review client-close and reset/unload races on paper and in host tests first. No
live ABI entry points, packet construction, queue adoption, or hardware recovery procedures
are defined here. GPU testing remains blocked on build 58.

## Close, stop, and publication ordering

In the reviewed build 58 source, `externalMethod` holds the client lock around normal
selectors including submit, which can acquire the service's `gpuLock`. `WAITSEQ` is routed
outside that wrapper: it snapshots `emitted`, polls without the client lock, and reacquires
it for cache/fence bookkeeping on the current BO table and single pending-fence slot. That slot
is not tied to the submission being waited on and does not pin the BO. `clientClose` holds the
client lock for `freeAll`, but drops
it before context retirement and termination. `vmidFree` polls global retirement before
taking `gpuLock`; that lock serializes clearing, not proof that clearing is safe. Service stop
releases the framebuffer aperture before clearing queue-ready flags, without a visible matching
drain of adopted compute work. Any future design must account separately for active host callers
that can still read service resources, even after GPU retention ends. These
are code-observed synchronization boundaries, not proof that a specific IOKit callback race
can occur. References: `PhxBringup.cpp:733–835,1774–1795,3199–3236,3265–3318,4157–4203`.

For review, the future ownership contract has three distinct transitions: admit and retain
before possible publication; close the admission gate before detaching a client or stopping
the service; consume completion before releasing backing. Operations that already crossed
the publication boundary are never rolled back as reservations. A stop in progress cannot
be treated as completed while a possibly published record remains. Do not hold a lock
needed by the completion path while waiting for it. This does not select a concrete IOKit
hook or claim that `stop()` itself can reject teardown.

`test_transport_interleavings.py` checks all 24 orderings of publication, close, stop, and
completion, plus 120 orderings with loss of queue identity. It checks retained backing and
capacity after each event; no trusted quiescence is inferred from the order alone. These
are permutations of atomic mock transitions for one admitted work item, not a concurrent
model of XNU, callback lifetimes, or hardware memory ordering.

`test_mock_wait_stop.py` adds a distinct host-call lifetime. Stop closes admission to new waits;
detach does not drop existing wait tokens. Destruction requires both an empty in-flight ledger
and the exit of every admitted host wait. Tests cover 24 orderings after a wait is admitted,
plus epoch loss with two waits and synthetic GPU quiescence. This only protects the abstract
service lifetime: it does not establish that an active call can safely read individual BOs,
or that the real IOKit lifecycle provides a hook with these guarantees.
