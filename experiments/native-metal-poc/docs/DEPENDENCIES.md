# Dependency audit — 2026-11-16

Machine pins: [`dependencies.lock.json`](../dependencies.lock.json). Source-byte evidence:
[`source-verification.json`](../evidence/source-verification.json). Revisions below are full pins,
not inferred release versions. `verify_sources.py` checks actual tracked working files against
Git index blob hashes, honors explicit CRLF conversion, reports sparse omissions, and checks
index vs HEAD. It does not authenticate upstream authors or verify Git signatures.

| Project / local location | Revision | License / relevant API and paths |
|---|---|---|
| StrixArc `../..` | `14f8265406dbeeb8c7f70b757db9c239db890061` | Parent `LICENSE`, `THIRD_PARTY_NOTICES.md`; bringup MIT OR GPL-2.0-only; nmplugin/phxaccel PolyForm Noncommercial. `PhxNativeABI.h`, `NVMTLLibraryLoad.m`, `NVMTLDevice.m` |
| metal2vulkan `third_party/metal2vulkan` | `d9236a8a11d3b90a1aa27b54e2d74d3891c4d2e5` | 0.2.0; GPL-2.0-or-later OR LGPL-3.0-or-later; root and published-crate `LICENSE*`. `metal2vulkan-air/src/{container,bitcode,abi}`, `DeviceDescription::from_khronos_json`, `Device::new`, `Library`, `Device::compile_compute_pipeline`; CLI `src/main.rs` |
| Mesa `third_party/mesa` | `4fac8318e4a533ea8be4782ba3e0ddb8742b14e6` | 27.0.0-devel, `docs/license.rst`, per-file SPDX; predominantly MIT. `src/compiler/spirv/nir_spirv.h:spirv_to_nir`; `src/amd/vulkan/radv_pipeline_compute.c:radv_compile_cs`; `radv_shader_args.c:radv_declare_shader_args`; `radv_pipeline.c:radv_postprocess_nir`; `src/amd/compiler/aco_interface.h:aco_compile_shader` |
| LLVM sparse `native_strix/references/llvm-project` | `afecd96b96c1baa78fcea740145c609255f3ad75` | Apache-2.0 WITH LLVM-exception, `llvm/LICENSE.TXT`; `llvm/docs/AMDGPUUsage.rst`, `llvm/lib/Target/AMDGPU`. No compiled ISA tools imported |
| NullMoth `native_strix/references/NullMoth` | `87e524ab36f12d17c04626d6cf7fc3bde1cc63e4` | Per-directory `LICENSE`, `plugin/`, `translator/`, `docs/HOW-IT-WORKS.md`; see BASELINE_ABI for details. Reference only |
| Radeonized `native_strix/references/Radeonized` | `e86b986d20fe84224473075ac3e62fb0809b364f` | Root LICENSE MIT with exclusions (firmware/Linux reference headers/Lilu); `rb_retire.h`, `rb_frametime.h` references only, not copied into product |

Remote HEAD checks on this run: StrixArc and metal2vulkan matched their pins. Mesa mirror HEAD
was `0fea7027b2a650114cee41cfaa5a952df41cf1d8`; **we retained the independently inventoried local
snapshot above**. The shipping Mesa is separately documented by
`mesa-patches-phoenix/README.txt` as `f5cb8ee032adabef599ae892ec4e42d796b84da9` plus
Cobalt64 patches 0001..0009 and Phoenix patches 0001..0011. That source baseline was not
built/verified here and is not substituted for our independently checked compiler pin.
No shipping Mesa binary was built or replaced.

## Source import and reproducibility

The sources were copied into `native_strix` from existing local checkouts without changing them.
metal2vulkan is sparse: 3,894 actual files checked, 3,637 corpus/fixture/recording omissions;
LLVM is sparse: 940 checked, 190,236 omitted. Mesa: 11,812 checked. No proprietary Apple tools,
firmware, VBIOS, application AIR/metallib or release assets downloaded. The two pre-existing
metal2vulkan `.tar.gz` files in the old workspace are truncated and **not trusted or used**.
A local partial-clone transport attempt also failed on missing promisor blobs; source/index hash
verification of the copied working files was used instead, with sparse scope explicitly recorded.

For a fresh checkout, clone each URL from the lock file at its exact revision into its listed
path; dependencies are ignored, not vendored/committed. For metal2vulkan use `--no-checkout`,
`git sparse-checkout set --no-cone` with the upstream sparse exclusions shown below before
checkout, so corpus/recordings and raw fixture binaries are not pulled into this lab:

```text
/*
!/crates/
/crates/*/
!/crates/metal2vulkan-validation/corpus/
!/crates/metal2vulkan-validation/cutover/
!/crates/metal2vulkan-validation/fixtures/
!/crates/metal2vulkan-conformance/recordings/
!/crates/metal2vulkan-conformance/probes/
```

Copy [`cargo-dependencies.lock`](../cargo-dependencies.lock) to the translator's `Cargo.lock`
before building with `--locked` to reuse the Cargo resolution attempted here. This is an
experimental dependency lock, not evidence of a successful build or a complete license audit.
Network cache imports are confined to `build/cargo-home`. No automatic system/toolchain install.

## Build prerequisites and portability

Actual environment: Python 3.14.10; GCC/G++ 16.2.1; Meson 1.12.1; Ninja 1.13.2;
SPIRV-Tools v2026.4; Rust/Cargo 1.97.1. No `xcrun`, `metal`, `metallib`, Clang,
`llvm-objdump` or `llvm-readelf` on PATH. Full tool outputs are in `evidence/doctor.json`.

- metal2vulkan requires Rust **1.98** (`workspace.package.rust-version`); this build failed on
  that declared MSRV. Do not use `--ignore-rust-version` and call it validated.
- macOS requires user-owned Xcode/Metal compiler tools, SDK macOS 15+, and Python 3.10+.
  Fixture generation uses MSL 2.4 and deployment minimum 15.0. Not executed on macOS here.
- Translator CLI `cli` enables serde, **not** `ash`; no loader/runtime is needed in that source
  boundary. The actual translator executable still must be built and exercised before claiming
  no-runtime compilation evidence.
- Mesa prerequisites and actual build blockers: `ACO_FEASIBILITY.md`. Existing parent
  `tools/cross/build-macos.sh`/`build-radv.sh` are reference-only and were not invoked.
- macOS Rust CLI, resource limits, Mesa compiler linkage and all generated Metal fixtures remain
  untested. Host-only Python smoke tests exercise Linux, not macOS compatibility.

## License decisions / unresolved review

Keep original license files in external trees. Do not merge PolyForm plugin/accelerator code into
the new MIT harness. metal2vulkan is used as a separate build/executable boundary, with LGPL as
the candidate distribution option; that boundary **does not by itself guarantee compatibility**.
Before distribution/linking, review corresponding source, modifications, relinking/replacement,
notices and the Cargo dependency licenses. No compatibility determination is made here.
Mesa modules must retain individual SPDX/notices, not just a blanket “MIT”. LLVM exceptions do
not license unrelated Apple binaries. AMD ISA specification is documentation, not PM4/GPUVM ABI.
