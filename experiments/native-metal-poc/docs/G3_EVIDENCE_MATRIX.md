# G3 evidence matrix — first real native compute readback (NO-GO currently)

**Rule:** Every PASS must identify a concrete independent observation/record, exact source revision and, for hardware behavior, the **loaded** driver identity. Synthetic states or code review are not hardware proof. Use `PASS / FAIL / UNKNOWN` for each line; missing evidence = UNKNOWN, not PASS. This matrix itself does NOT authorize submission.

| ID | Gate | Required independently checkable evidence | Present status from uploaded docs |
|---|---|---|---|
| G3-01 | Loaded driver identity | macOS version, actually loaded kext/build and exact matching source+local modifications; provenance of build | UNKNOWN: audit is dirty build 58 checkout only |
| G3-02 | Queue selection/ownership | Intended compute queue is the one that will receive work; no fallback to gfx or owner collision; identity per adoption/incarnation | UNKNOWN |
| G3-03 | Readiness and mapping | Verified readiness occurs before live map, mapping valid for same context and generation | UNKNOWN; source can keep software mappings |
| G3-04 | Full compiled ABI | ISA, valid register state `rsrc1/2/3`, descriptor/user-SGPR/push data, wave/LDS/workgroup, placement/relo and resource bindings agree with actual target | PARTIAL offline for four fixtures; no live descriptors/addresses |
| G3-05 | Ownership before possible publish | Code, IBs, buffers, descriptor storage and GPUVM mapping/context have durable pins independent of client | UNKNOWN / current teardown inconsistent |
| G3-06 | Publication outcome | Transport identifies not-attempted vs uncertain vs definitely published without pretending timeout cancels work | MODEL ONLY |
| G3-07 | Exact-work completion | Positive hardware-backed evidence associated atomically with accepted work AND same queue incarnation; no fallback synthetic retirement | FAIL/UNKNOWN on audited build58 contract |
| G3-08 | Timeout / lost identity | New work denied, existing pins retained; no silent release/recycle; proof for old incarnation before recovery | MODEL ONLY |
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
