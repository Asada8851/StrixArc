# StrixArc baseline and native submission interface audit

Audit date: **2026-11-16**. Scope: source inspection and host-only layout checks;
**no GPU calls, installs, kext builds, firmware downloads, or production edits**.
This is an interface-review inventory, not a submission adapter or an execution recipe.

## Revision and evidence boundary

- Repository: `/home/asada/native_strix/StrixArc`, branch
  `experiment/native-metal-offline-g0`, HEAD
  **`14f8265406dbeeb8c7f70b757db9c239db890061`** (requested SHA verified).
- Initial `git status --short --branch`: only `?? experiments/native-metal-poc/`;
  no tracked production modifications reported. Other agents own that subtree's other files.
- Read-only GitHub `git ls-remote ... HEAD` returned the **same SHA**. This is a
  point-in-time observation, not a moving dependency pin. Command timeout: 20 s;
  HTTP low-speed timeout: 10 s. No fetch/checkout was performed.
- Host: Linux `7.3.4-arch1-1 x86_64`, GCC C++ `16.2.1 20260810`.
  Header size/offset assertions passed `-fsyntax-only` (exit 0); no binary emitted.
  Commands/results: [evidence/baseline/probes.txt](../evidence/baseline/probes.txt).

All root-relative source paths below refer to that pinned StrixArc SHA. Permanent
source roots: [StrixArc](https://github.com/Asada8851/StrixArc/tree/14f8265406dbeeb8c7f70b757db9c239db890061),
[ABI header](https://github.com/Asada8851/StrixArc/blob/14f8265406dbeeb8c7f70b757db9c239db890061/src/phxbringup/PhxNativeABI.h),
[implementation](https://github.com/Asada8851/StrixArc/blob/14f8265406dbeeb8c7f70b757db9c239db890061/src/phxbringup/PhxBringup.cpp).
Line ranges are inspection anchors, not claims of runtime validation.

## Baseline: kickoff versus repository

| Kickoff / documentation claim | Source-backed finding |
|---|---|
| 880M, GC 11.5.0, PCI `1002:150E`, macOS 15.8.1, Lenovo 3K/120 Hz | README.md:14–33 and README_RU.md:11–26 report **one tested machine**. `src/amd/rdna3_chip.h:128–132` identifies `0x150E` as **880M/890M**, `strix1`, GC 11.5.0; 890M operation is not established by those tests. Panel is described as **30–120 Hz**, currently driven at 120 Hz; variable refresh is explicitly not implemented. |
| Bring-up / accelerator / Vulkan plugin separation | Confirmed in README.md:160–185 and source below. The current code already targets native gfx1150 through RADV, not GFX10.3-to-GFX11.5 ISA translation. `mesa-patches-phoenix/0007-radv-darwin-strix-point-gfx1150-canned-device.patch` adds Strix. |
| SDMA copies frames into two scan-out buffers | Confirmed source organization; throughput, 120 fps and macOS behavior are **repository-reported**, not measured in this audit. Compilation and display ownership are separate. |
| Linux cross-build path | Scripts exist. `tools/cross/build-macos.sh:2–7,22–68` targets **macOS x86_64**, requires macOS SDK/MacKernelSDK and special linkers; it does not build the plugin or prove portability of this experiment. Separate `tools/cross/build-nvmtl.sh` and `build-radv.sh` exist. None executed. |
| NullMoth 2.4.1 supplies separate AIR translator | Both README.md:188–194 and README_RU.md:157–163 explicitly say the bundle/translator are **not in the StrixArc zip**. `tools/phxctl/setup_metal_strix.sh:24–45` reads the user's NullMoth pkgroot, copies its bundle, replaces only NVMTLDriver, and locates/copies its translator. |
| Release translator licensing/provenance | **Internal discrepancy:** LICENSE:29–32 says release archives contain the translator/LLVM/zstd; THIRD_PARTY_NOTICES.md:22–25 says the translator is shipped unmodified and its source archive accompanies every **nullarc** release. That does not establish StrixArc release contents or corresponding source for the user's 2.4.1 binary. Actual archives/pkgroot were not inspected. |
| ABI comments as current behavior | **Stale comments:** PhxNativeABI.h:2–7 says Phoenix/v1/selectors 0..8; it actually declares minor **12**, host import 21, debug 100..114. PhxBringup.cpp:2–10 describes bookkeeping-only E1, but later code maps GPUVM/submits hardware and still retains an immediate-retirement fallback. Hello/info report nominal VMID 8 although actual user VMIDs are dynamically lent from 8..15. |

The kickoff omits the newer VCN Vulkan Video/FFmpeg status now described by both
READMEs. It is outside the native compute experiment, but explains ABI IP type 7
and debug adoption selector 114. Nothing here validates a new native Metal backend.

## Existing compilation/submission boundary (not a proposed API)

```text
Metal library / function
  src/nmplugin/NVMTLDevice.m -> NVMTLLibraryLoad.m
  AIR bitcode -> textual AIR/LLVM IR -> libnvmtl_translate.dylib -> SPIR-V
  nvmtl_vk.c -> Vulkan shader module / pipeline / descriptors / queue submission
  RADV Darwin winsys -> IOKit 'N48N' -> PhxBringup GPUVM + adopted gfx/compute queues

Display transaction (separate):
  phxaccel/accel/nvrm-accel.cpp -> PhxAMDFB 'phxGpuCopy'
  -> PhxBringup 'phxScanoutCopy' -> SDMA0/VMID 7 -> carve-out -> DCN flip
```

- `src/nmplugin/NVMTLLibraryLoad.m:25–42,99–139,604–670,864–890`:
  `nvmtl_xlate_ready` tries the dylib next to the plugin, then
  `/Library/GPUBundles/nvmtl/libnvmtl_translate.dylib`; uses `dlopen`/`dlsym`.
  AIR text conversion uses in-process LLVM with an `air-opt` fallback; it is not
  evidence that Apple compiler tools can be redistributed or run on Linux.
  **Reference-version difference:** current read-only NullMoth
  `plugin/NVMTLLibraryLoad.m:25–38` instead uses its own `nvmtl-air-dis`
  (`plugin/air_dis.c`) and explicitly no longer searches for Apple `air-opt`.
  Do not substitute current NullMoth behavior for the pinned StrixArc source.
- Existing C boundary, **not a newly invented wrapper**:
  `int nvmtl_translate(const char *ll, const char *stage, uint8_t **out,
  size_t *out_len, char *err, size_t err_len)` and
  `void nvmtl_translate_free(uint8_t *p, size_t len)`.
  Other resolved exports include `nvmtl_translate_fc`, `nvmtl_reflect[_fc]`,
  `nvmtl_lower_buffer_addresses[_ex]`, `nvmtl_translate_samplers`,
  `nvmtl_translate_set_threadgroup_lengths`, `nvmtl_translate_set_caps`,
  `nvmtl_visible_refs`, `nvmtl_link_visible`, `nvmtl_link_runtime`,
  `nvmtl_link_externs`, `nvmtl_lower_mesh[2]`. These are the old NullMoth contract,
  not the current upstream metal2vulkan Rust API.
- Read-only NullMoth reference `translator/wrapper/src/lib.rs:210–255` confirms
  stages `vertex|fragment|kernel`, success 0/error -1, byte-length output allocated
  as Rust boxed bytes and freed by the matching export. Retain the exact length;
  do not use caller `free`. Threadgroup lengths are thread-local, caps atomic
  (`:6–34`): state, variant identity and thread affinity need explicit review.
- `src/nmplugin/NVMTLLibraryLoad.m:50–73,105–108` hashes translator contents for
  a cache tag and falls back to process-private identity on read failure. A future
  ISA cache must additionally key compiler revision, target, lowering options,
  shader/resource ABI and specialization; existing SPIR-V cache identity is not
  proof of native-pipeline cache correctness.
- `src/nmplugin/nvmtl_vk.c:705–740,979` opens an ICD directly or falls back to the
  Vulkan loader, then creates a **Vulkan instance and device**. Direct ICD loading
  is not removal of Vulkan. `nvmtl_vk_compute_pipeline_create` (`:4271–4322`)
  creates a SPIR-V shader module, descriptor/push-constant pipeline layout and
  `vkCreateComputePipelines`; queue submission is `pvkQueueSubmit` (`:5772`).
  Replacing only the translator would leave this Vulkan resource/runtime path intact.
- Mesa baseline is exactly `f5cb8ee032adabef599ae892ec4e42d796b84da9` **plus**
  Cobalt64 Darwin patches 0001..0009 and StrixArc patches 0001..0011
  (`mesa-patches-phoenix/README.txt:3–5`). A Mesa SHA alone is insufficient to
  reproduce the deployed ABI. Local patch paths identify
  `src/amd/common/darwin/ac_darwin_iokit.c`, `ac_darwin_drm.c`,
  `ac_darwin_bo.c`; the full patched baseline was not built by this audit.

## Exact normal user-client ABI

Source: `src/phxbringup/PhxNativeABI.h:17–39,176–215` and
`src/phxbringup/PhxBringup.cpp:2191–2779,3009–3055`.
Transport: `IOServiceOpen(PhxBringup, owningTask, 0x4E34384E)`;
`IOConnectCallMethod`; CPU map `IOConnectMapMemory64(memoryType=BO handle)`.
ABI major **1**, minor **12**, kext build **44**. Hello must precede normal
operations. Scalars are 64-bit transport values; struct members keep declared widths.
Table notation: **scalar in/out counts; struct in/out bytes**.

| Selector / handler | Shape | Contract actually implemented |
|---|---|---|
| 0 HELLO / `doHello` | `2/4; 0/0` | in `[major=1, flags=0 or 0x100]`; out `[1 OR (12<<16) if minor requested, build=44, maxIBs=64, nominalVMID=8]`. |
| 1 QUERYINFO / `doQueryInfo` | `0/0; 0/192` | `phxn_info`; minor in `reserved[2]`, VCN firmware in `reserved[0]` if flag set. Capacity/sequence fields are not a hardware-health attestation. |
| 2 READREGS / `doReadRegs` | `3/0; 0/(4*count)` | in `[first dword register, count=1..16, 0xFFFFFFFF]`. Administrator except GOLDEN_TSC window `0x16a2d..0x16a2e`. Hardware access; not used here. |
| 3 BOCREATE / `doBoCreate` | `0/4; 32/0` | `phxn_gem_create_in`; out `[handle, rounded size, domain, placement bits]`. Handles 1..4095, size rounded to 4 KiB. Alignment power-of-two <=2 MiB validated, then allocation is only page-aligned; GPU VA alignment is caller's job. Domains GTT=2/VRAM=4 are accounting: allocation uses shared **system memory**. |
| 4 BOFREE / `doBoFree` | `1/0; 0/0` | in `[handle]`; removes bookkeeping maps, releases descriptor; no completion wait here. |
| 5 GEMVA / `doGemVa` | `0/0; 64/0` | `phxn_gem_va`; MAP=1/UNMAP=2 only; canonical 48-bit VA, >=64 KiB after masking, 4 KiB VA/BO-offset/length alignment, nonzero length. Pad/timeline/syncobj fields must be zero; PRT/CLEAR/REPLACE unsupported. Exact VA+size match for unmap. |
| 6 CTX / `doCtx` | `0/0; 16/16` | `phxn_ctx`; ALLOC=1 returns id **in output.op**, not output.ctx_id; FREE=2; QUERY_STATE2=4 returns zeroed output. IDs 1..64. These are logical IDs, not 64 owned hardware queues/VMIDs. |
| 7 SUBMIT / `doSubmit` | `0/1; (32+32*N)/0` | `phxn_cs_in` followed by N `phxn_cs_ib`, N=1..64 (64..2080 B); returns sequence, **not completion**. Raw AMD IB commands, not shader ISA or pipeline descriptors. |
| 8 WAITSEQ / `doWaitSeq` | `3/3; 0/0` | in `[target, timeout_ns, third scalar]`; third scalar is not examined. `UINT64_MAX` means this client's last emitted seq; target > emitted rejected; timeout capped 2 s, polling 100 us. out `[busy=!done, global contiguous retired, client emitted snapshot]`. IOReturn success can mean **busy**. |
| 21 BOIMPORTHOST / `doBoImportHost` | `4/4; 0/0` | in `[task host VA, size, 0, 0]`, VA and size 4 KiB aligned/nonzero; out `[handle,size,0,0]`. Descriptor `prepare()` wires caller pages until release `complete()`; GPU mapping is a later GEMVA operation. |

`shape()` checks exact scalar counts and byte sizes and rejects descriptor-based
struct transport for most methods (`:2317–2320`); READREGS/SUBMIT have their own
checks. Header static assertions: create=32, VA=64, ctx=16, IB=32, CS=32,
info=192 B. Verified host offsets: VA address=16, VM timeline=40, input handles=56;
IB VA=8, byte count=16, ring=28; CS fence handle=16, reserved=24;
info visible VRAM total=32, emitted=104, reserved=160. No packed structs.

**Proxy is a distinct transport route, not new native selectors:**
`src/phxaccel/accel/nvrm-accel.cpp:183–206,512–542` creates a same-task
`IOAccelNMXNativeProxy` via `NMXAccel`, type `N48N`; proxy selectors **15 -> 3**,
**16 -> 21**, all others unchanged, memory mapping forwarded. Mesa patch
`0005-radv-darwin-reach-PhxBringup-through-the-accelerator.patch` makes the inverse
remapping. This introduces the PolyForm accelerator dependency even when the
direct bring-up path can otherwise be used independently.

Debug selectors are **not** a future backend API. All require administrator and
`phxdebug=1`; `PhxNativeABI.h:40–67` enumerates 100 SMU, 101 PSP ring, 102 VRAM
read, 103 PSP submit, 104 firmware stage, 105 firmware load, 106 PSP control,
107 arbitrary PSP command, 108 register write, 109 VRAM write, 110 doorbell,
111 system-memory debug, 112 adopt queue, 113 claim accelerator, 114 adopt VCN.
Do not call them from an offline probe or create a competing queue owner.
For completeness, their checked shapes in `PhxBringup.cpp:2782–2982`, in the same
notation, are: 100=`2/2;0/0`, 101=`2/4;0/0`, 102=`2/0;0/(4*count)` (count 1..256),
103=`1/4;0/0`, 104=`1/0;(1..4096)/0`, 105=`3/4;0/0`, 106=`2/4;0/0`,
107=`7/4;0/0`, 108=`2/1;0/0`, 109=`2/0;0/0`, 110=`3/0;0/0`,
111=`3/2;0/0`, 112=`6/0;0/0`, 113=`1/0;0/0`, 114=`5/0;0/0`.

## Fence, cache, lifetime and ownership review gates

1. **No-GPU false positive:** `doSubmit:2774–2779` increments/instantly retires
   when `gpuReady()` is false; WAITSEQ does likewise (`:3051–3054`). Successful
   transport/layout/mock tests are not dispatch evidence. Hardware proof later
   needs an independently confirmed live queue and complete guarded readback.
2. **Raw-command trust and pipeline ABI:** `doSubmit:2686–2710` checks executable
   IB coverage, alignment/length, IP/instance/ring/flags, not arbitrary command
   semantics, descriptor bounds or shader resource usage. IP GFX=0/COMPUTE=1,
   instance=ring=0; ready VCN=7 cannot mix with CP IBs. GFX+compute mixing is not
   rejected; first IB selects queue; missing gfx/compute queue falls back to the
   other (`gpuSubmit:1096–1099`). Accepted PREAMBLE/PREEMPT/TC_WB flags are not
   propagated into that routine's packets. Header declarations alone are not
   equivalent scheduling guarantees.
3. **Physical VMID is not client identity:** `vmidAlloc/vmBind:861–935` allocates
   page-table contexts and lazily lends hardware VMIDs **8..15**. All logical
   contexts in one user client share its `ensureVmid()` context (`:409`). The
   global `gpuLock`, adopted queues, ring history and VMID reuse belong to
   PhxBringup. Do not independently assign nominal VMID 8 or operate reset paths.
4. **Permissions/coherency:** `vmMap:1006–1026` installs system/snooped PTEs with
   fixed EXEC/READ/WRITE flags (`kPteSysFlags:755–756`); software executable-map
   coverage is not hardware W^X isolation. `flushBos:2984–3007` is optional CPU
   CLFLUSH[OPT]+MFENCE maintenance; **default mode is 0** (`:54–71`) and host
   imports have no KVA and are skipped. GPU/CPU cache ordering and native PM4
   barriers must be proven, not inferred from this default or x86 coherency.
5. **Three different completion notions:** `gpuSubmit:1127–1164` wraps IBs with
   INDIRECT_BUFFER and RELEASE_MEM (`0xC0064900`, GCR `0x06603514`) to the queue
   fence, drains WC writes/HDP before doorbell. `gpuSeqDone:1082–1093` checks one
   sequence; `gpuRetired:1059–1075` means all earlier sequences completed across
   queues. Optional client BO fence is a **kernel CPU copy after a completed
   WAITSEQ**, not a directly GPU-written general timeline. Only one pending
   handle/offset/seq is stored (`:2766–2769`), so later submissions overwrite it;
   `PHXN_FENCE_SLOTS=16` does not implement a 16-entry per-client fence queue here.
6. **Teardown is not automatically safe:** BOFREE marks maps unused but does not
   `vmUnmap` GPU PTEs or wait; explicit GEMVA unmap changes PTEs without waiting.
   `clientClose:2262–2270` releases BOs **before** `vmidFree`; the latter's wait is
   bounded ~2 s and then clears/recycles tables even without a success result
   (`:938–961`). Failed `vmMap` can leave partially written PTEs. Future review
   must define retention of BOs/host pages/IBs/code/descriptors through completion,
   failed-submit rollback, unmap/free ordering and quarantine after timeout. These
   are source-observed hazards, not reproduced hardware failures in this audit.

## Display SDMA is not native compute submission

`src/phxaccel/accel/nvrm-accel.cpp:1223–1247` hands a frame descriptor and existing
source KVA to `phxGpuCopy`; `src/phxaccel/accel/phxfb.cpp:546–561` forwards to
`PhxBringup::callPlatformFunction("phxScanoutCopy")` (`PhxBringup.cpp:1827–1845`).
This is a **kernel platform function**, not an IOConnect selector.

Arguments: p1 `IOMemoryDescriptor*`, p2 byte count, p3 GOP carve-out byte offset,
p4 `ScanArgs*` with magic `0x32415350` (PSA2), `uint32_t n`, `uint64_t us`,
`uint64_t srcKva`, `uint32_t off[32]` (152 B by declared x86_64 layout, not compiled
as a kernel type here). KVA must remain valid during call; older PSA1/bare timing
pointer gets no sample verification (`:193–203,1831–1840`).

`PhxBringup.cpp:1299–1304,1381–1475,1580–1732` owns SDMA0 queue 0, ring
`0x6000000` (16384 dwords), writeback `0x6010000`, IB `0x6020000`, private VMID
**7**, two <=32 MiB buffers at `0x8000000`/`0xA000000`. It refuses an already
enabled queue. It retains/prepares cached frame descriptors, unmaps/completes/releases
evicted ones; COPY_LINEAR is followed by GCR_REQ and SDMA FENCE, then DCN pipe 0
flip. It waits <=25 ms for prior flip, <=50 ms for existing global GPU work
**but copies anyway if late**; 32 sampled pixels are a heuristic, not a full
producer/resource fence. Busy drops a frame; copy timeout halts/resets SDMA and
disables the path; eight stable mismatches disable it; fallback restores GOP
before CPU copying. Never reuse its VMID, carve-out, rings or lifetime model for
the compiler PoC. No performance/tearing claims were independently verified.

## License inventory and unresolved compliance questions

License findings concern the files inspected, **not certification of a release**.
No third-party implementation was copied into this deliverable.

| Component / exact inspected paths | Pin and license evidence / boundary |
|---|---|
| StrixArc bring-up/tools | Pin above; `LICENSE:13–16`, `LICENSES/MIT.txt`, `LICENSES/GPL-2.0-only.txt`: MIT **or** GPL-2.0-only unless file overrides. `tools/phxctl/mes_v11_api_def.h`, `csb_gfx11.h` retain AMD MIT-style notices. |
| StrixArc accelerator/plugin | `src/phxaccel`, `src/nmplugin`, `tools/nvmtl-patches`: PolyForm-Noncommercial-1.0.0, `LICENSE:14,18–25`, `LICENSES/PolyForm-Noncommercial-1.0.0.txt`; e.g. `NVMTLLibraryLoad.m:1–5` SPDX. Preserve **Required Notice: Copyright (c) 2026 NullMoth Systems (https://nullmothsystems.com)**. Noncommercial permission is not a permissive/open-source grant for unrestricted use. |
| Cobalt64 ABI ancestry | **Discrepancy:** `PhxNativeABI.h:5–7` attributes upstream layouts to **BSD-3-Clause**; `THIRD_PARTY_NOTICES.md:61–64` calls them **MIT**. `LICENSES/` has no BSD-3-Clause text. Resolve exact upstream revision/file and notice obligations before copying; do not silently choose MIT for the header. Cobalt64 patch revision is not pinned in the local Mesa README. |
| NullMoth read-only reference | `/home/asada/nativestrix/upstream/NullMoth` HEAD **`87e524ab36f12d17c04626d6cf7fc3bde1cc63e4`**, tracked tree clean. Root `LICENSE` PolyForm; `README.md:178`, `translator/LICENSE` (LGPLv3), `translator/COPYING` (GPLv3), `translator/translator/Cargo.toml:7` **LGPL-3.0-or-later**. `translator/wrapper/Cargo.toml` has no own license field; README applies LGPL to `translator/`, but wrapper provenance still merits confirmation. This checkout is **not proven to be the 2.4.1 binary's source**. `plugin/` and `docs/HOW-IT-WORKS.md` are reference architecture only, no native AMD backend claim. |
| Current independent metal2vulkan | Experiment `third_party/metal2vulkan` HEAD **`d9236a8a11d3b90a1aa27b54e2d74d3891c4d2e5`**; root `LICENSE`, `LICENSE-GPL-2.0`, `LICENSE-LGPL-3.0`, `LICENSE-GPL-3.0`; dual **GPL-2.0-or-later OR LGPL-3.0-or-later**. Not the same source/API as NullMoth's nested legacy crate. Select and document a license route for actual reuse. |
| Radeonized read-only reference | `/home/asada/nativestrix/upstream/Radeonized` HEAD **`e86b986d20fe84224473075ac3e62fb0809b364f`**, tracked tree clean. `LICENSE:1–21` MIT, ©2026 RembrandtGPU contributors; `:25–47` excludes firmware, Linux reference headers and Lilu. `src/common/rb_retire.h`, `rb_frametime.h`, `tools/hosttest/retire_test.c` are useful retirement/instrumentation references, **not verified gfx1150/DCN 3.5 interfaces**. |
| LLVM read-only reference | `/home/asada/nativestrix/upstream/llvm-project` HEAD **`afecd96b96c1baa78fcea740145c609255f3ad75`**, tracked tree clean. `llvm/LICENSE.TXT`: Apache-2.0 WITH LLVM-exception (plus listed exceptions); `llvm/lib/Target/AMDGPU/GCNProcessors.td:250` declares `gfx1150`. Source target support is verified; compiler build/codegen/macOS deployment were not tested. |
| Mesa / runtime payloads | `mesa-patches-phoenix/README.txt` gives Mesa pin and patches above; `LICENSE:15`, notices `:38–43` identify MIT/per-file permissive terms. `THIRD_PARTY_NOTICES.md:27–36,45–75` separately lists LLVM/zstd, Vulkan Loader Apache-2.0, FFmpeg LGPL-2.1-or-later, SDL zlib and AMD binary-only firmware. Packaged LLVM/zstd license locations are reported as `NVMTLDriver.bundle/Contents/Resources/air-runtime/`; these assets were not available/inspected. Do not replace per-file audits with “all Mesa MIT”. |

**Release gates, not legal conclusions:**

- PolyForm code must not be copied into an LGPL/GPL library and presumed relicensed.
  Likewise GPL-selected translation code cannot simply be absorbed into the
  PolyForm driver. LGPL permits some separately licensed applications, but the
  actual combined-work terms must satisfy LGPLv3 §4, including debugging library
  modifications, notices, usable replacement/relinking and installation information
  where required (`LICENSES/LGPL-3.0-or-later.txt:79–126`). `dlopen` alone is not
  proof of compliance or a guarantee of license compatibility.
- Determine source, patches/build instructions, license selection and binary hash
  for **the exact translator distributed/used**, including the wrapper. Test that
  interface-compatible user replacements really load under signing/install policy.
  README's external package requirement does not prove a corresponding-source offer.
- Audit standalone helper/process separation before distribution; it reduces
  technical coupling but does not automatically settle derivative-work questions.
  Resolve commercial intent/PolyForm permissions with rights holders/legal review.
- Retain MIT/BSD/LLVM exception notices and resolve ABI attribution discrepancy.
  The supplied tree has no BSD license text despite the ABI header's claim.
- Do not redistribute Apple `air-opt`/SDK content, app shaders or OEM firmware.
  AMD firmware license restrictions are distinct from the driver source licenses.

## Verified / untested / next interface-review exit

**Verified here:** pinned revisions, bounded remote HEAD observation, source paths,
selector shapes, header host sizes/offsets, license text/manifest distinctions.
**Repository-reported only:** macOS 15.8.1 operation, measured SDMA bandwidth,
WindowServer/VCN behavior and release equivalence. **Untested here:** Darwin ABI
compilation, macOS 15 linkage/runtime/sandbox/signing, translator dylib replacement,
AIR semantics, SPIR-V/ACO compilation, shader ABI compatibility, GPU execution,
cache/fence correctness, error recovery and other machines/890M/arm64 portability.
Linux host layout checks do not establish any of those.

Next bounded step: review a documented compute pipeline's RADV-derived resource
ABI and command/barrier requirements against this existing transport, with
host-only negative shape/lifetime tests. Resolve BO teardown, synthetic retirement
and library provenance before authorizing **any** live submission. This document
adds no executable adapter and grants no hardware-test authorization.
