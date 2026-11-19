# Native compute research boundary

## Decision 1: isolated Route A

```text
authored MSL --Xcode metal/metallib--> generated/ (AIR + metallib + provenance)
    --external metal2vulkan CLI, explicit JSON profile-->
    SPIR-V + pipeline/binding/reflection metadata --spirv-val--> G1 evidence
    --FUTURE spirv_to_nir + RADV compute lowerings/args + ACO-->
    gfx1150 ISA + validated AMD ABI metadata                         G2
    --FUTURE reviewed StrixArc submission adapter, authorization-->
    measured GPU dispatch/readback                                   G3
```

Implemented: fixture source inventory, macOS generation script, translator CLI orchestration,
metadata shape checks, independent SPIRV-Tools validation, structured status, no-GPU tests.
The supplied macOS artifacts have now demonstrated the authored MSL→AIR/metallib leg, and the
Linux run demonstrated AIR/metallib→SPIR-V plus metadata and validation on an explicit 780M
profile. **Not yet demonstrated:** gfx1150 ACO codegen or hardware execution.
No imaginary GFX10.3 ISA translation exists in this architecture. RADV already emits native ISA.

`scripts/offline.py` separates `translation`, `metadata`, `spirv_validation`,
`gfx1150_codegen`, `hardware_execution`. A test mock never becomes a shader golden output.
Stable report JSON excludes compile timing; `metrics.json` holds variable timing separately.
Actual upstream metadata is retained unchanged, including specialization/binding/layout and
precision notes; it is not relabelled as AMD ABI metadata.

## Proposed contracts (not implemented APIs)

1. **Front-end artifact:** source/container hash, translator revision/binary hash, profile hash,
   stage, entry point, SPIR-V hash, interface/layout, runtime dependencies, specialization and
   precision notes. Provenance only permits the authored-fixture lab, not arbitrary app inputs.
2. **Compiler artifact:** Mesa revision, target, wave size, workgroup specialization, code bytes,
   code hash/disassembly, SGPR/VGPR counts and locations, descriptors, push data, LDS/scratch,
   relocations and register configuration. All unavailable fields stay unknown, not zero.
3. **Native compute pipeline:** validate compiler artifact against resources and lowering ABI.
   No PM4 protocol or new kernel selector is defined in this increment.
4. **Submission adapter:** later, after `PhxNativeABI.h` and implementation lifetime/cache/fence
   review. There is intentionally no callable adapter, even a live-capable mock wrapper, now.

## Decision 2: do not link raw ACO to arbitrary NIR

`third_party/mesa/src/amd/vulkan/radv_pipeline_compute.c:radv_compile_cs` performs
SPIR-V ingestion, optimization, shader-info analysis, argument declaration, postprocessing and
codegen. `src/amd/vulkan/radv_shader.c:radv_shader_nir_to_asm` fills ACO options/info and passes
`ac_shader_args` plus a binary callback to `aco_compile_shader`. Descriptors, push constants,
robustness, system values and barriers must have the exact expected lowering and ABI.
See [ACO_FEASIBILITY](ACO_FEASIBILITY.md) for the actual host build and module decision.

Choose an isolated Mesa compiler helper over extracting private interfaces prematurely.
Library reuse is possible only after reproducing the full contract, not by linking one symbol.
Route B (direct AIR→NIR) is deferred until Route A vectors work; removing SPIR-V is not inherently
a frame-time improvement. LLVM AMDGPU remains an ISA/reference alternative, not a Metal driver.
Apple closed-driver patching is out of scope.

## Resource and correctness unknowns

- Map translator-generated binding plans/hidden resources to AMD descriptors and user SGPRs;
  reject unmet runtime dependencies explicitly rather than silently accepting an incomplete pipeline.
- Prove workgroup specialization, wave32/64 and threadgroup barrier/LDS semantics; the exchange
  fixture requires full groups of exactly 32 threads. It is not yet known to translate here.
- Check Metal buffer offsets/alignment/lifetimes, bounds/robustness and readback cache visibility.
- G2 acceptance needs independent code hash/disassembly and metadata validation without opening
  a Vulkan device. G3 needs whole-buffer/canary comparison against measured baselines.
- No Linux Mesa or production Metal-over-Vulkan execution reference was collected in this pass.
  A CPU formula/test cannot be presented as one.
- macOS 15 portability is proposed, not demonstrated on this Linux host.

## Containment and safety

Translation and validation are bounded child processes; translation uses a conservative 500 MiB
virtual-address-space limit (`RLIMIT_AS`), which is **not** a portable RSS monitor. macOS enforcement
needs verification. A shared 20-second translation/validation deadline kills the process group;
timeout is a failure, not unsupported semantics. Build commands have their own larger bound.
No source parsing or shaders reach the kernel in this lab. No kext build/load/install, resets,
VMID acquisition, register changes or production boot changes are performed.
