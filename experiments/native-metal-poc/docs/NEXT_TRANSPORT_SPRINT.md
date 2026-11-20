# StrixArc Native Metal — next offline sprint (G2-complete fixtures / G3 blocked)

**Basis:** developer-provided `INTERIM_RESULTS.md`, `TRANSPORT_CONTRACT.md` and `FIRST_READBACK_GATE.md` (reported 2026-11-19). This is a proposed workboard, NOT a patch or confirmation of live hardware. Current local Git/source and kext must be rechecked before conclusions. The audited build 58 was a **dirty source checkout at HEAD `3567988`**, not a binary identification.

## Verified vs reported vs unknown

- **Reported / must reproduce when practical:** four authored compute shaders through MSL/AIR -> SPIR-V -> NIR/RADV lowerings -> ACO gfx1150, four offline code artifacts, 65 host-only tests; 168 sequential model event orderings. This is NOT a general Metal compiler, semantic GPU execution, or Vulkan-runtime elimination for an entire device.
- **Source-audited, not runtime reproduced:** build 58 `gpuSeqDone` and `WAITSEQ` may signal completion without exact work+queue-incarnation proof; BO unmap/free, `clientClose`/`vmidFree`, and stop/free have retention holes.
- **Unknown:** trusted per-work proof producer; loaded kext identity; behavior of real IOKit stop/teardown and adopted queues; cache visibility on readback; shader resource ABI and actual running result.

## Plan / dependencies

| ID | Parallel lane / owner | Exact first deliverable | Done when (offline only) | Dependency |
|---|---|---|---|---|
| S0 | `native-lead` | Evidence index: Git SHAs, dirty state, read-only source anchors and observed test outputs; update "reported" vs "verified" labels | Every source reference is reproducible, loaded-kext status marked unknown if unknown | None |
| F1 | `native-fence` | Proposed completion evidence contract and failure table for exact work + selected queue incarnation; identify source paths that can only prove attribution | 8+ negative cases including synthetic retirement, expired history, reused fence, queue adoption; **no claim** actual evidence producer exists | S0 |
| L1 | `native-lifetime` | Lifetime/ownership matrix, conceptual service-owned ledger and client-close/stop protocol with separate CPU/GPU quiescence | Resource pins, mappings, active CPU calls, stop/unload and quarantine release criteria all explicit; 8+ races | S0 |
| C1 | `native-aco` | Offline ISA artifact completeness audit vs RADV postprocess and proposed ABI for `vector_add`; register/SGPR/LDS/descriptor unknowns explicit | Compiler outputs labelled codegen vs runtime-ready; no GPU address or PM4 claim | S0 (parallel F1/L1) |
| Q1 | `native-qa` | Coverage review and proposal for host-only concurrency/fault-injection tests; map existing 144+24 abstract orderings to uncovered races | Includes publication ambiguity, queue identity loss, resources retained on timeout, CPU wait on stop, bounded quarantine, double release | S0 (parallel F1/L1) |
| R1 | `native-abi` | Independent red-team of F1 + L1 with actual build 58 source and possible ABI revision differences | Flags contradictions and missing trustworthy evidence; source vs model separated | F1,L1 |
| I1 | `native-implementer` (one writer only) | One approved host-only test or model refinement under experiment subtree | Small diff, named tests/evidence, revert note; explicit user approval FIRST | Q1,R1 + developer approval |
| G3 | `native-lead` + developer | Separate transport design decision and future hardware review | Proven trusted per-work completion + pins/CPU+GPU quiescence + installation attestation + cache visibility; independent approval | F1,L1,C1,Q1,R1,I1 and additional evidence |

Parallelism: launch F1, L1, C1 and Q1 read-only in parallel AFTER giving each exact file list and output requirements. R1 starts only after F1/L1; I1 is single-writer and requires approval. `native-air` is optional offline differential lane, not a substitute for transport progress.

## Non-negotiable invariants (from transport contract)

1. Admission refuses stale/unknown queue identity, mapping before readiness and exhausted work/byte/map quotas.
2. Reserve quotas and retain **backing and usable GPUVM mappings/context** before crossing possible publication boundary.
3. Once publication may have happened, no "rollback" of in-flight resources, even if client dies, timeout fires or submit reports error.
4. Completion must be affirmative and tied to that work on the same accepted queue incarnation. Sequence, generic `WAITSEQ`, global retirement, raw fence value, log event and synthetic mock are NOT interchangeable proof.
5. Loss of queue identity denies new work and retains possibly in-flight resources; no silent recycling or unbounded eviction.
6. CPU visibility/readback after GPU completion is a separate independently evidenced condition.
7. Client lifetime is shorter than potentially in-flight work; service lifetime must also survive it or have a verified unload/stop quiescence protocol. Client reference/handle alone is insufficient.
8. Safe destruction requires BOTH no future GPU memory access and no active CPU callers accessing the service/resources. Do not wait holding a lock required by completion.
9. First transport design uses **driver-allocated memory only**, not task-owned host imports; `prepare()`/`complete()` and process death need independent audit.
10. Overflow or an unprovable stop/timeout remains fail-closed; quarantine is bounded by quotas and does not magically prove safe unloading.

## Suggested next **single writing task** (not authorized by this document)

After F1/L1/Q1/R1 agree on a narrowed state machine, ask the developer permission to add **one host-only concurrency/fault-injection test** to the existing experiment model. Prioritize: publication begins, client closes, stop starts, queue incarnation is lost, completion is ambiguous, and another CPU wait remains active. Assert that pins stay retained, admission remains closed, and teardown is forbidden until independently qualified conditions are met. No production code changes; don't claim that passing test proves XNU memory ordering.

## Explicit NON-GOALS of this sprint

- No new IOConnect selector, raw command packets, VMID allocation, firmware reload, reset or queue adoption.
- No kernel writes, kext build/load/install, EFI modifications, `mesboot gpustat` (not passive), live GPU dispatch, or hardware readback.
- Do not submit mock `vector_add` and call its CPU oracle an actual gfx1150 execution.
- Do not update Mesa/NullMoth pins or copy differently licensed code without explicit approval and provenance review.
- Do not run independent coding agents concurrently in a shared workspace; read-only parallel agents are okay.

## End-of-sprint lead decision

Present the choices honestly:
- **PROCEED to offline design:** only if F1 + L1 report testable invariants and no contract contradictions. This does not authorize hardware work.
- **BLOCK and continue analysis:** if trusted completion/quiescence producers or IOKit callback mechanics remain unproven.
- **REQUEST separate production transport design review:** only after a complete, independently reviewed spec, regression plan, license review and recovery strategy exist; still no automatic change to StrixArc.
