# Cross-wave fixture: macOS handoff

`threadgroup_cross_wave` uses a 64-thread group and swaps its two 32-thread halves through
256 bytes of static threadgroup storage. It is a cross-wave experiment only when the AMD
compiler explicitly uses wave32; workgroup size alone does not establish wave size. The
separate `cross-wave` suite leaves the original five-fixture manifest and its reports unchanged.

## On macOS 15.8.1

Copy `scripts/offline.py`, `fixtures/cross-wave.json`, and
`fixtures/threadgroup_cross_wave.metal` into a scratch directory preserving `scripts/` and
`fixtures/`. From that directory, with the existing Xcode Metal toolchain and Python:

```sh
python3 scripts/offline.py generate --suite cross-wave \
  --generated generated-cross-wave --require-complete
```

Bring back the complete `generated-cross-wave/` directory: `generation.json`,
`threadgroup_cross_wave.air`, and `threadgroup_cross_wave.metallib`. Do not overwrite
the previous `generated/` or `output1`. Compilation only: do not launch the shader or change
the StrixArc driver. The generation report already includes the Metal compiler version.
Linux checks source, AIR and metallib hashes before attempting translation.

## After transfer to Linux

From the experiment, substitute the actual transfer location and use fresh output directories:

```sh
profile=third_party/metal2vulkan/crates/metal2vulkan-validation/profiles/amd-780m-hawkpoint-radv.json
python3 scripts/offline.py run --suite cross-wave --generated /path/to/generated-cross-wave \
  --profile "$profile" --output build/cross-wave-route-a --require-complete
python3 scripts/probe_nir.py --suite cross-wave --route-a build/cross-wave-route-a \
  --output build/cross-wave-nir
```

## Offline compiler result

The supplied macOS 15.8.1 artifacts in `output2` matched all three provenance hashes.
The commands above passed with the same 780M translation profile, not a measured 880M profile.
From the experiment, continuing with the generated Linux reports:

```sh
python3 scripts/probe_radv_import.py --nir-run build/cross-wave-nir --fixture threadgroup_cross_wave --output build/cross-wave-import
python3 scripts/probe_radv_import.py --nir-run build/cross-wave-nir --fixture threadgroup_cross_wave --postprocess --output build/cross-wave-final
python3 scripts/probe_resource_abi.py --fixture threadgroup_cross_wave --route-a build/cross-wave-route-a \
  --nir-run build/cross-wave-nir --radv-run build/cross-wave-import --output build/cross-wave-resources
python3 scripts/package_compiler_artifact.py package --compiler build/cross-wave-final \
  --resources build/cross-wave-resources/report.json --output build/cross-wave-offline-v1
```

With selected wave32 and group `[64, 1, 1]`, NIR preserves a shared acquire/release workgroup
barrier in the same top-level block as the LDS store and load. The matched-NIR ACO/RADV output
has 160 raw bytes / 140 instruction bytes, 256 LDS bytes, encoded `LDS_SIZE=2`, WGP disabled,
three user SGPRs and inline mask `0x300`. LLVM decodes the full prefix, including
`ds_store_b32 → s_waitcnt_depctr → s_barrier → ds_load_b32 → s_waitcnt lgkmcnt(0)`.
The gate requires a release wait between LDS store and barrier (`vm_vsrc(0)`, printed here as
`s_waitcnt_depctr 0xffe3`, or `lgkmcnt(0)`) and `lgkmcnt(0)` before the output store. The NIR
check also traces both byte offsets to the packed local ID and checks `4 * min(lane, 63)` and
`4 * min(lane ^ 32, 63)`. Changing the XOR operand to `1` in a temporary validated SPIR-V
copy is rejected before ACO. A run with both stronger checks is in `build/cross-wave-address-checked`
and reproduced the original instruction bytes. This is structural compiler evidence, not proof
of GPU execution. The package contains no launch state.

For any future authorized readback, use distinct input/output buffers and full groups only,
with element counts 64, 128 and 192. Expected output is `out[i] = input[i ^ 32]`; use distinct
values per index and canaries at both ends of the output buffer. The CPU test checks the index
formula against a half-swap oracle; it does not execute or validate the compiled shader.
