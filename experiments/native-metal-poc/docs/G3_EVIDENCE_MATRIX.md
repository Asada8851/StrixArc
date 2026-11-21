# G3 evidence matrix — first real native compute readback (NO-GO currently)

**Rule:** Every PASS must identify a concrete independent observation/record, exact source revision and, for hardware behavior, the **loaded** driver identity. Synthetic states or code review are not hardware proof. Use `PASS / FAIL / UNKNOWN` for each line; missing evidence = UNKNOWN, not PASS. This matrix itself does NOT authorize submission.

| ID | Gate | Required independently checkable evidence | Present status from uploaded docs |
|---|---|---|---|
| G3-01 | Loaded driver identity | macOS version, actually loaded kext/build and exact matching source+local modifications; provenance of build | PARTIAL: loaded image provenance established (build 58, sha256 04cacc..., source hash match); runtime image hash not independently measured (`docs/KEXT_IDENTITY_LEDGER.md`, `evidence/kext-identity-20261121/`) |
| G3-02 | Queue selection/ownership | Intended compute queue is the one that will receive work; no fallback to gfx or owner collision; identity per adoption/incarnation | UNKNOWN: one adopt per boot, emitted by host tool `tools/phxctl/mesboot.c` (L452-456, L1000-1003, selector 112 -> `doDbgAdoptQueue` -> `adoptQueue`); fence-word aliasing unproven (range check only, L1804-1806); no queue/incarnation token (`docs/EVIDENCE_SURFACE_58.md`) |
| G3-03 | Readiness and mapping | Verified readiness occurs before live map, mapping valid for same context and generation | UNKNOWN; source can keep software mappings |
| G3-04 | Full compiled ABI | ISA, valid register state `rsrc1/2/3`, descriptor/user-SGPR/push data, wave/LDS/workgroup, placement/relo and resource bindings agree with actual target | PARTIAL offline for four fixtures; no live descriptors/addresses |
| G3-05 | Ownership before possible publish | Code, IBs, buffers, descriptor storage and GPUVM mapping/context have durable pins independent of client | UNKNOWN / current teardown inconsistent |
| G3-06 | Publication outcome | Transport identifies not-attempted vs uncertain vs definitely published without pretending timeout cancels work | MODEL ONLY: only observed publication signal is host-tool `SET_RESOURCES` first poll >500 ms then "this boot got through" (`mesboot.c` L1000-1003); `WAITSEQ` fail-open (L4200-4203) does not separate not-attempted/uncertain/published (`docs/EVIDENCE_SURFACE_58.md`) |
| G3-07 | Exact-work completion | Positive hardware-backed evidence associated atomically with accepted work AND same queue incarnation; no fallback synthetic retirement | FAIL / UNKNOWN (exact mode gives partial sub-evidence only): `fence(q) >= seq` observed for exact gfx seq under `gpuLock` (L2019-2021, L1898-1901); NOT per-work fault attribution (latched global status read post-completion L1332, may be cleared by `faultPoll` L1312-1315), no incarnation token; still FAIL as hardware-backed proof (`docs/BUILD58_FAULT_EVIDENCE_20261121.md`, `docs/EVIDENCE_SURFACE_58.md`) |
| G3-08 | Timeout / lost identity | New work denied, existing pins retained; no silent release/recycle; proof for old incarnation before recovery | MODEL ONLY: no queue/incarnation token and `seq <= gSeq` fallback (L1939) leave old-incarnation identity unproven; 403/9944 build-58 faults accumulate without exact-work attribution (`evidence/build58-faults-20261121/`). Update: faults traced to a missing KIQ SET_RESOURCES bring-up packet — round107 control pair off 59/4844 vs on 0/4839 (`/home/asada/git/StrixArc/docs/gpu-vm-sua-faults-round107.md`) — so they are bring-up config artifacts, not per-work faults; absence of exact-work attribution still holds |
| G3-09 | Client-close/service-stop | CPU callers drained AND GPU cannot access memory; callback ordering, locks, destruction criteria actually validated | UNKNOWN |
| G3-10 | CPU readback visibility | Independently verified cache/ordering after completion, before reading host data | UNKNOWN |
| G3-11 | Full vector_add oracle | 33 active positions in padded 64, 31 inactive unchanged, 2 guard regions unchanged, inputs unchanged, u32 wrap; observed **on GPU** | CPU MODEL ONLY |
| G3-12 | Recovery and regression | Separate approved experiment, rollback plan, known-good EFI, production display/WindowServer uninvolved | NOT AUTHORIZED |

## Decisions

- `compiler artifact built` != `ready-to-dispatch pipeline` != `GPU completed work` != `CPU-visible readback`.
- `WAITSEQ` success does not necessarily indicate idle; debug-gated raw VRAM words and pre-doorbell trace events do not independently identify exact completion.
- A planned service-owned ledger is insufficient unless underlying BO backing AND GPUVM mappings/context survive client death and service stop until certified quiescence.
- IOKit `stop()`/`free()` lifetime constraints cannot be inferred from API names; verify relevant callback sequencing and locking against actual code and target OS.
- If ANY gate is FAIL or UNKNOWN, decision stays `NO-GO for live native compute dispatch`.

This matrix is for research and authorization review only, not a recipe for submitting GPU commands.
