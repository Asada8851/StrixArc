# Offline ACO feasibility — pinned Mesa audit

## Result (2026-11-16)

**G2 is not achieved.** A real, bounded, GPU-free Mesa configuration attempt
failed because Python **`mako >= 0.8` is absent**. No dependencies were installed,
no Mesa files were edited, and no shader was passed to ACO. No Vulkan loader,
device, GPU probing, driver installation, or hardware execution was used.

Pin: `third_party/mesa` at
`4fac8318e4a533ea8be4782ba3e0ddb8742b14e6` (`27.0.0-devel`). The probe verifies
this SHA and refuses tracked source modifications. Evidence:

- `evidence/aco/status.json`: exact commands, return codes, versions,
  prerequisites, measured monotonic durations, and four separate success gates.
- `evidence/aco/build.txt`: concise real Meson output, including the error.
- `evidence/aco/verification.txt`: host-only probe checks.
- Full generated logs/tree remain ignored under `build/aco*`, not in evidence.

The initial recorded verification attempt took **1.654 s**, including tool inventory
(`verification.txt`). The lead's final rerun took **1.269 s** (`status.json`);
Meson exited **1** at `meson.build:1239`. Re-running updates
the evidence and its actual duration. The probe exits **2** for a blocked or
incomplete build; only successful archive creation permits exit 0. Even exit 0
does **not** mean shader codegen, target ISA correctness, or runnable hardware.

## Reproducer and scope

From `experiments/native-metal-poc`:

```sh
python3 scripts/probe_aco.py --budget-seconds 180 --jobs 2
PYTHONPYCACHEPREFIX=build/aco-pycache python3 -m unittest discover -s aco_probe -v
```

This invokes Mesa's existing Meson build, disables LLVM, Gallium, graphics APIs
and ACO tests, selects RADV *at build configuration time only*, and uses
`--wrap-mode=nofallback` to prohibit Meson fallback downloads. It then requests
only these Ninja targets if configuration succeeds:

```text
src/amd/compiler/libaco.a
src/compiler/spirv/libvtn.a
src/compiler/nir/libnir.a
src/amd/common/libamd_common.a
```

Why configure RADV? `src/amd/meson.build:20-35` only creates the ACO/common
targets when AMD Vulkan or RadeonSI is selected. It exposes no installed,
supported standalone `aco` package. Selecting RADV here does not load or execute
Vulkan. Upstream's compiler graph supplies generated headers/configuration
without hand-maintaining a misleading subset of compiler source files.
The requested archive names follow the pinned build definitions; Ninja target
resolution and actual C/C++ compiler compilation remain **unverified** because
Meson fails first. This is a configuration/build feasibility probe, not a new
standalone shader compiler.

The timeout bounds setup plus compilation after inventory (inventory subprocesses
also have individual 5 s limits). Timeout kills the Meson/Ninja/compiler process
group. Output tails are capped at 12 KB per build phase; full logs are ignored.
The script supports repeated runs without deleting outputs or modifying source.

### Observed prerequisites

| Dependency | This host / requirement |
|---|---|
| Meson | 1.12.1; Mesa requires >=1.7.0 |
| GCC/G++ | 16.2.1; Mesa defaults C11 and C++17 |
| Python | 3.14.10; Mesa requires >=3.10 |
| Python Mako | **Missing**, required >=0.8; actual blocking error |
| Python PyYAML / packaging | Found; required generators/version detection |
| Ninja / pkg-config | Found; exact versions in JSON |
| glslangValidator | Found; RADV configuration requires >=12.2 for BVH shaders |
| libdrm / libdrm_amdgpu | Both 2.4.134; configuration requires >=2.4.133 |
| libelf / zlib / libzstd / expat | pkg-config sees 0.197 / 1.4 / 1.5.7 / 2.10.0 |
| LLVM / llvm-config | llvm-config absent; disabled for archive attempt |
| spirv-val | Found; not invoked on a shader in this probe |

Some prerequisites are inspected before the failing check, others are an
inventory or static build-file audit only. Discovery by pkg-config is not a
link test. Further build blockers may appear after Mako is provided by the
environment owner; no claim that Mako alone is sufficient is made.

Upstream `build-aco-tests=true` is **not** a minimal compiler-only option:
`meson.build:320-322,416-422` requires RADV, LLVM and `tools=drm-shim`;
`src/amd/compiler/tests/meson.build:43-66` links `libvulkan_radeon`, AMD common,
LLVM, and `libamdgpu_noop_drm_shim`, running with `LD_PRELOAD` set to the shim.
Those tests can be useful offline later, but this task prohibits a Vulkan
device/runtime and the host lacks LLVM development discovery. They were not
built or executed here; do not present their shim device as this PoC's final
runtime-free compilation path.

The five local `aco_probe/test_probe.py` tests pass without a GPU. They check
nonzero exits, absent executables, process timeout/output limits, revision-pin
refusal and invalid budgets. The real configuration failure is separately
reproduced in `verification.txt`; simulated failure tests are not evidence that
Mesa itself compiles.

## Exact private interfaces and compute call graph

All paths below are relative to the pinned `third_party/mesa` checkout. These
are **private revision-specific C/C++ APIs**, not stable external interfaces.

### 1. SPIR-V -> NIR

`src/compiler/spirv/nir_spirv.h:176-180`:

```c
nir_shader *spirv_to_nir(const uint32_t *words, size_t word_count,
                       struct nir_spirv_specialization *specialization,
                       mesa_shader_stage stage, const char *entry_point_name,
                       const struct spirv_to_nir_options *options,
                       const nir_shader_compiler_options *nir_options);
```

`src/amd/vulkan/radv_shader.c:477-548` implements
`radv_shader_spirv_to_nir(compiler_info, stage, options, is_internal)`. It
supplies actual SPIR-V capabilities, stage-specific NIR options, specialization
information, descriptor size/alignment and pointer address formats. In particular:

- UBO/SSBO: `nir_address_format_vec2_index_32bit_offset`;
- physical SSBO and constants: `nir_address_format_64bit_global`;
- shared: `nir_address_format_32bit_offset`;
- push constants initially logical, then explicitly lowered later.

The wrapper does much more than call `spirv_to_nir`: subgroup choice, compute
system values (`radv_shader.c:689-714`), explicit memory IO, early intrinsics,
resource and optimization passes (`:846-904`). The standalone `spirv2nir`
tool (`src/compiler/spirv/meson.build:69-78`) only covers the frontend; its
existence does not prove ACO-ready NIR.

### 2. RADV compute lowering / ABI establishment

The exact top-level reference is
`src/amd/vulkan/radv_pipeline_compute.c:78-116`, **`radv_compile_cs`**:

```text
radv_shader_spirv_to_nir
  -> ac_nir_lower_indirect_derefs; nir_lower_vars_to_ssa
  -> radv_optimize_nir
  -> radv_nir_shader_info_init / radv_nir_shader_info_pass
  -> radv_declare_shader_args
  -> copy user_sgprs_locs and inline_push_constant_mask into stage info
  -> radv_postprocess_nir
  -> radv_shader_nir_to_asm
```

Relevant implementations: `radv_shader_info.c/.h`, `radv_shader_args.c/.h`,
`radv_pipeline.c`, `radv_shader.c/.h`, and the `nir/` subtree. In particular
`radv_postprocess_nir` in `radv_pipeline.c:256-610` asserts populated wave and
workgroup sizes and establishes:

- Memory model, uniform/nonuniform behavior, legal access sizes/vectorization.
- `radv_nir_lower_descriptors` (`:379`): descriptor-set/push-constant layout is
  part of the ABI, not automatically inferred by ACO from SPIR-V bindings.
- `ac_nir_lower_intrinsics_to_args` (`:498-508`): explicit register arguments
  for stage, wave/workgroup size, and grid-size convention.
- `radv_nir_lower_abi` (`:509`): RADV-specific ABI, including address32 high bits.
- Global access, integer widths, divergence-sensitive lowering and final
  algebraic/cleanup passes (`:535-609`).

Graphics, NGG and ray tracing branches are not required by a deliberately
restricted compute contract, but the current reference functions share
translation units with them. Merely linking one `radv_compile_cs` object is
not a proven minimal extraction: includes, generated headers and unresolved
references must be audited. There is no demonstrated standalone closure yet.

### 3. ACO invocation and output ownership

`src/amd/compiler/aco_interface.h:63-66`:

```c
void aco_compile_shader(const struct aco_compiler_options *options,
                        const struct aco_shader_info *info, unsigned shader_count,
                        struct nir_shader *const *shaders,
                        const struct ac_shader_args *args,
                        aco_callback *build_binary, void **binary);
```

`radv_shader.c:3649-3693` selects the backend; the ACO branch converts options
and shader info with `radv_aco_fill_compiler_options` and
`radv_aco_convert_shader_info`, then passes `&args->ac`. The conversion lives in
`radv_aco_shader_info.h:41-72`: hardware stage, wave/workgroup size, LDS size,
descriptor-heap choice and register arguments must agree with lowered NIR.

`src/amd/compiler/aco_shader_info.h:113-163` defines the actual inputs:
`aco_shader_info`, `aco_compiler_options`, `ac_compiler_info`, family,
gfx level, `address32_hi`, WGP mode, and code/debug/optimization settings.
Target mapping is **`CHIP_STRIX1` -> `gfx1150`** in
`src/amd/common/amd_family.c:188-189`, with the **`GFX11_5`** enum in
`amd_family.h:163`. These source definitions show support intent, not verified
codegen for this host experiment.

`aco_callback_params` (`aco_interface.h:29-54`) contains `ac_shader_config`,
wave size, code dwords/execution size, constant data, statistics, symbols,
IR/disassembly and debug data. A helper must copy needed buffers during its
callback rather than assume callback pointers are durable. The exact reference
callbacks are `radv_aco_build_shader_binary` and
`radv_aco_build_shader_binary_elf` (`radv_shader.c:3521,3580`); they package
binary output, not upload or dispatch. ACO can mutate NIR (explicitly noted in
`radv_pipeline_compute.c:118`).

## Minimum modules: build inventory, not a proven link closure

| Module / pinned build file | Required role / transitive obligations |
|---|---|
| `src/compiler/spirv/meson.build` (`libvtn`, `idep_vtn`) | SPIR-V frontend and generated SPIR-V info; NIR, Mesa util, optional SPIRV-Tools dependency as configured |
| `src/compiler/nir/meson.build` (`libnir`, `idep_nir`) | IR, optimization/lowering, generated opcode/intrinsic/builder/algebraic tables |
| `src/compiler/meson.build` | Compiler types/options shared with NIR/VTN |
| `src/util/meson.build` (`idep_mesautil`) | Allocation, hash tables, threading, bitsets, config, format/support dependencies |
| `src/amd/compiler/meson.build` (`_libaco`, `idep_aco`) | All listed ACO passes/ISA selection, generated `aco_opcodes.h/.cpp`, `aco_builder.h`; NIR headers, AMD generated headers, Mesa util, threads; LLVM optional for the library |
| `src/amd/common/meson.build` (`libamd_common`) | `ac_shader_args`, shader config/compiler info/utilities, family and AMD NIR lowerings; generated register headers, Mesa util, NIR, threads, libdrm_amdgpu, optional ELF/zstd |
| `src/amd/addrlib/meson.build` | Included by upstream AMD common library; required by its build graph, not established as inherently needed by a future reduced compiler |
| `src/amd/registers`, `src/amd/packets`, root `meson.build`, `include/` | Input tables, generated headers, feature/configure definitions |
| `src/amd/vulkan/radv_pipeline_compute.c`, `radv_pipeline.c`, `radv_shader.c`, `radv_shader_info.c`, `radv_shader_args.c`, `radv_aco_shader_info.h`, `nir/radv_nir_lower_descriptors.c`, `nir/radv_nir_lower_abi.c` | Compute orchestration and descriptor/argument contract must be retained or deliberately replaced; shared headers include RADV/Vulkan types |
| `src/vulkan/{util,runtime}`, Vulkan registry/header generation as selected by upstream RADV build | Build-time coupling of the RADV reference, not authorization to create a Vulkan device or add a loader dependency to the final helper |

ACO is not a single-file library. Its static library deliberately uses hidden
symbol visibility and `build_by_default:false`. Prefer Meson's declared
dependencies over a guessed raw `-laco` link: generated sources/includes and
transitive linkage matter. This audit identifies the minimum **module families
and ABI-bearing sources**, not a measured byte/file-minimal extraction.

## Decision: external offline compiler helper, not production linkage

**Chosen next approach:** revision-pinned, separately built process accepting
self-authored validated SPIR-V plus an explicit restricted compute ABI schema;
return ISA and a versioned metadata JSON. No Vulkan instance/device/queue,
loader call, DRM query, allocation/upload or dispatch is permitted in that
helper. This helper is a **decision and interface proposal, not implemented
compiler code in this increment**.

1. Environment owner supplies missing Python Mako (outside this no-install task),
   then reruns the archive probe. Stop on any subsequent real build error.
2. Prove one frontend-only SPIR-V -> NIR invocation with validation, using the
   exact options and shader entry point. Reject unsupported capabilities.
3. Build a helper against the pinned Mesa build outputs, initially reusing or
   carefully adapting the compute lowering path. Avoid copying shared driver
   translation units wholesale and avoid pretending a default-zero
   `aco_shader_info`/`ac_shader_args` is a Metal ABI.
4. Emit target/pin, entry point, workgroup dimensions, wave size, SGPR/VGPR counts,
   user SGPR mapping, descriptor representation/alignment, address convention,
   scratch/LDS bytes, code/constant sizes and hashes, relocation symbols and
   compiler options. Fail closed on unknown constructs, unresolved relocations
   or absent metadata; distinguish codegen success from pipeline validity.
5. Audit final register/resource programming against the native submission
   interface in a later gate. ISA bytes alone are not a complete compute
   pipeline. **GPU execution/readback remains separately authorized G3 work.**

Alternative: an upstream RADV/DRM-shim reference tool/test may validate baseline
codegen after LLVM prerequisites are supplied, but violates the final runtime
independence objective if used as the production helper. A fully extracted
private minimal library is deferred until its dependency closure and upkeep
cost are measured. LLVM AMDGPU is an independent future comparison/fallback,
not evidence for this ACO path.

### License and macOS boundary

The cited ACO interface/compiler files, RADV ABI/compute sources, and build
files carry **MIT** SPDX notices; preserve notices. Mesa as a whole is not
uniformly one license: audit all copied/linked files and transitive modules,
including utility and addrlib notices, before distribution. No Mesa source is
copied or modified in this increment. A process boundary helps isolate private
APIs and independently licensed components but does not resolve license
compatibility by itself.

Only Linux x86_64 feasibility was run. ACO/NIR compiler algorithms are host-side,
but the configured AMD common graph includes `ac_linux_drm.c` on non-Windows
(`src/amd/common/meson.build:207-211`) and libdrm/amdgpu dependencies. A portable
macOS 15 helper therefore requires an audited compiler-only build boundary or
an offline Linux build service/artifact step; native macOS linkage is
**untested**, not asserted by the absence of runtime GPU calls here.
