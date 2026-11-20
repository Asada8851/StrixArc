# Native Metal PoC — OpenCode project instructions

Scope: **`experiments/native-metal-poc/` only**. This is an existing experiment, not a greenfield rewrite.

## Read first (from this directory)
- `README.md`, `docs/STATUS.md`, `docs/ARCHITECTURE.md`, `docs/BASELINE_ABI.md`, `docs/CI.md`.
- `docs/ACO_FEASIBILITY.md` and `docs/DEPENDENCIES.md` if they exist.
- `dependencies.lock.json`, `cargo-dependencies.lock` and `fixtures/` before changing scripts.

## Ground truth on 2026-11-16
- StrixArc base: `14f8265406dbeeb8c7f70b757db9c239db890061`; branch `experiment/native-metal-offline-g0` (verify current working tree rather than assume unchanged).
- Existing: five authored MSL fixtures; `scripts/offline.py`; `scripts/build_translator.py`; `scripts/probe_aco.py`; `scripts/verify_sources.py`; metadata and SPIR-V validation; 14 host-only tests plus five probe tests reported.
- No verified AIR→SPIR-V vector on this Linux host; no gfx1150 ISA produced; no physical GPU dispatch; no native Metal backend.
- Known blockers in `STATUS.md`: Rust 1.97.1 whereas translation needs >=1.98; Mesa Meson missing Mako >=0.8; macOS/Xcode required for fixture generation.
- Do not relabel `skipped` or mocks as success. Strict lane: `--require-complete` returns 3 for skips and 2 for failures.

## Architecture invariants
- Route A: authored MSL → AIR/metallib → pinned external translator → SPIR-V and preserved metadata → future RADV lowerings + ACO → gfx1150 ISA.
- No fictitious gfx10.3 ISA translation. SPIR-V is currently a deliberate intermediate representation.
- ACO alone is not a compiler for arbitrary NIR. Reuse RADV's compute lowering, shader arguments and ABI coherently.
- `PhxNativeABI.h` is an existing transport ABI, not authorization to send arbitrary GPU commands. `SUBMIT` success is not execution proof; `WAITSEQ` success may still report busy. No usable native submission adapter exists in this PoC.
- Treat host-only checks as host-only. Preserve truthful evidence, build pins, source hashes and licensing provenance.

## Work area and protection
- Only change files under this experiment after explicit approval, and never change `src/phxbringup`, `src/phxaccel`, `src/nmplugin`, EFI, kexts, production CI or system configuration.
- No GPU submission, IOKit calls, firmware operations, Vulkan device/ICD creation, kernel loads, sudo, reboot, or automatic installation of dependencies.
- Network fetches and changes to upstream/pinned dependencies require explicit approval.
- Before any edit: inspect `git status --short`, compare pending changes, and do not overwrite someone else's uncommitted work.
- Concurrent subagents share the **same filesystem**. Parallelize reading/review; serialize write tasks. Only one writer at a time, no overlapping file ownership.
- No automatic commits, merges, pushes or cleanup of files. Do not infer that branch work is clean from historical `STATUS.md`.
- Never copy third-party code into differently licensed modules without provenance and license review (PolyForm/LGPL/GPL/MIT/BSD are not interchangeable).

## Report format
For every deliverable: scope, exact files/commits inspected, what was changed (if anything), commands run, exit codes, actual artifacts, blocked/skipped/untested states, unknowns, next smallest safe step. Reply in Russian; keep code identifiers in English.

<!-- STRIX-NATIVE-TRANSPORT-2026-11 -->
## Latest verified report boundary (2026-11-19, newer than the 2026-11-16 snapshot)

Historical G1/G2 blockers in this file are **dated history**, not current facts. Developer-provided INTERIM_RESULTS reports four authored gfx1150 offline compute codegens, 65 host-only tests, and 168 abstract event orderings. These are reported past results; verify the actual local artifacts and current Git status. NO live GPU dispatch or readback is established. Driver build 58 examined from dirty `3567988` source is NOT proven to match the macOS loaded kext. Do not treat `WAITSEQ` or mock retirement as hardware proof.

Before continuing, read `docs/NEXT_TRANSPORT_SPRINT.md`, `docs/G3_EVIDENCE_MATRIX.md`, `docs/TRANSPORT_CONTRACT.md`, `docs/FIRST_READBACK_GATE.md` and `docs/INTERIM_RESULTS.md` if available. If paths moved, locate source files read-only. CPU and GPU quiescence are independent gates, and service-owned pins must survive client close. Host imports are excluded from the first transport design. Parallel research is read-only; ONE explicitly approved writer inside this experiment only.
