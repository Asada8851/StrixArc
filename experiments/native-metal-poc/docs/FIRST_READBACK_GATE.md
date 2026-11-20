# First readback: host-only acceptance gate

There is no live adapter. Neither the compiler package nor a successful mock can authorize GPU
submission. This document defines evidence required for a separately approved future test.

```sh
python3 scripts/mock_vector_add.py build/vector-add-offline-v1
python3 -m unittest discover -s tests -p test_mock_vector_add.py -v
```

The CLI verifies the offline artifact, then replays explicitly fabricated observations. For count
33 the CPU oracle allocates 64 payload positions, expects unsigned 32-bit wrapping addition for
the first 33, and requires the inactive 31 positions and both guard regions to remain unchanged.
It also checks both inputs for changes. A separate CPU model walks the entire padded grid
and compares its logical payload accesses against the oracle; UBO reads are not traced.
Unit tests cover counts 1/31/32/33/65 and a forced mock group at count zero (no payload access).
They reject `<=`, missing guard, a rounded-down grid, reset indices per group and loss of
32-bit wrapping. This model exercises acceptance and bounds expectations, not compiled GPU code.

## Evidence required before any physical run

| Gate | Required independent evidence |
|---|---|
| Compiler and live transport contract | Same validated shader and argument ABI, exact installed transport revision, compatible code placement, descriptor and user-SGPR layout. The compiler model uses synthetic address high bits; do not assume these match live GPUVM. |
| Queue ownership and readiness | Confirm existing owner and independently establish that the intended compute queue can really execute. Reject fallback to graphics or changes of owner/queue/generation. Do not adopt a second queue or trust synthetic retirement. |
| Mapping | A successful MAP before readiness may be only a software record; do not treat it as live after readiness changes. The mock requires mapping after independently verified readiness. |
| Object lifetime | Retain code, buffers, descriptor storage and indirect command storage until independently verified completion. Neither unmap nor free is a wait. |
| Completion | Tie the completion observation to the exact sequence and actual queue. A successful transport return or `WAITSEQ` alone is insufficient; busy, timeout and unproven synthetic completion are refusals. |
| CPU visibility | Establish producer/consumer cache visibility before interpreting readback. Compare every payload, inactive position, canary and input word. |

See [BASELINE_ABI](BASELINE_ABI.md) for the source audit, notably the `!gpuReady()` fallback
and teardown caveats. In the mock, `retain_and_quarantine` is a classification only: it does
not manage GPU resources. A future timeout policy must be reviewed against close/teardown
behavior before a live helper is authorized. No live commands, register programming, packet
construction or reset procedure are provided here.

The source audit did not find an established safe quarantine after a client closes or dies
with work outstanding. Mapping readiness, trusted queue identity and completion evidence,
and timeout teardown remain open blockers. The mock generation token is a test abstraction,
not an existing field of the StrixArc ABI.

## Installed build identification (read-only)

The experiment checkout and the separate development checkout are not proof of what is
loaded on macOS. The development checkout inspected locally had HEAD `3567988` plus
uncommitted `PhxBringup.cpp` changes. Its source still has the no-queue `WAITSEQ` fallback
and calls `freeAll()` before `vmidFree()` in `clientClose`. Do not assume the installed
driver is either of these checkouts. On the next normal macOS boot, collect:

```sh
sw_vers
kmutil showloaded | grep -F 'org.drip.PhxBringup'
ioreg -l -w 0 | grep -F '"phx-build"'
```

Also record the Git revision and whether the build tree was modified when the loaded kext
was built, if known. These are identification observations only: a build number does not
prove queue readiness or that a timed-out client's allocations are retained. No firmware,
BIOS dump, `mesboot` run, queue adoption or new submission is needed for identification.

## Build 58 source decision

Read-only audit of `/home/asada/git/StrixArc` at `3567988ee4153fd71f08f19addf6dc9a885155c5`
with local changes. This is not a hash of the loaded driver. At inspection, SHA-256 of
`src/phxbringup/PhxBringup.cpp` was `034f505ed54f07fbe09fc8d7638e997b1a9e993028bab00d93d7ea622a08c5a0`;
`PhxNativeABI.h` was `c2f25e823c8b6654b6842ae5a2e47b842f905a11c06ea7a2ab69796b53919e1e`.

- `gpuSeqDone` (around line 1928) consults internal queue fence/history, but returns true
  for sequences at or below global retirement or falls back to `seq <= gSeq` if no matching
  pending history entry remains. `doWaitSeq` (4157) does not expose which path proved completion.
  `adoptQueue` (1798) reinitializes the queue record; its log is not a per-work completion receipt.
- `doBoFree` (3492) drops mappings from client bookkeeping and releases backing without a
  completion wait; `doGemVa` (3683) does not make unmap a wait either. `clientClose` (3199)
  calls `freeAll` before `vmidFree`. The bounded wait in `vmidFree` (1774) then proceeds to
  clear tables and release the context even if retirement was not confirmed.
- **Decision:** no native dispatch on this source contract. A future transport would need
  trustworthy per-work identity and completion tied to the actual queue incarnation, plus
  ownership of all in-flight backing independent of client survival. Mock state in
  `scripts/mock_queue_lifetime.py` specifies refusals, not proposed ABI fields or driver code.
  The `independent` input is fabricated, not evidence that build 58 exposes such a signal.

### Existing telemetry is insufficient

The delegated read-only audit found two partial sources in the same build 58 tree:

| Source | Observed limitation |
|---|---|
| Submit event (`PhxBringup.cpp:1239–1249,1942–1946,1987–2016`) | Records the queue actually chosen, client/process context and sequence, but is written before notifying the GPU. This is attribution, not completion evidence. |
| Debug-gated raw VRAM reads (`PhxBringup.cpp:3971–3982`) | May corroborate fence progress, but return raw words without an atomic identity tying them to that work and the same queue adoption. Adoption resets history and seeds the fence from the CPU (`1798–1825`); unchanged storage locations do not identify an adoption. |
| Fault captures (`1252–1436`) | Historical snapshots, not per-work completion receipts. Some fault diagnostics poll and can clear a hardware latch. |

`mesboot gpustat` is not a passive observer: its implementation changes the GRBM selector
before reading queue registers (`tools/phxctl/mesboot.c:1056–1066`). It was not run. The audit
found no saved build 58 capture combining per-work attribution, independent completion, and
queue-incarnation identity. The historical Vulkan smoke result and synthetic fault fixtures
do not close this gap. This is a source-based conclusion, not a claim that the hardware fence
is missing or broken. Even a trustworthy read-only completion interface would not fix teardown.
