# `vector_add` resource contract before RADV descriptor lowering

## Measured on the host

`probe_resource_abi.py` cross-checks the authored MSL manifest, metal2vulkan layout and
restricted RADV-format NIR. Set 0 contains SSBO bindings 0/1 (read), SSBO 2 (write), and
UBO 3 (`count`). All four NIR resource indices match. The declared push range is 48 bytes:
32 bytes of dispatch data and four slot bind offsets at bytes 32, 36, 40 and 44. The pre-optimization
dump shows a 16-byte dispatch-region load at byte 0 and four 4-byte loads at those offsets.
The probe uses alignment residues within the bounded range for this structural check; it does
not track general SSA values or prove dispatch correctness.

Fresh reports use schema 2 through Route A, NIR and restricted RADV import. They link the
manifest, published metadata bytes, SPIR-V, parent reports and importer executable by hashes.
These are local consistency checks, not signatures or attestation of the Mesa object files.
Old reports remain usable as historical evidence only. Text dumps are tied to this Mesa pin.

From `experiments/native-metal-poc` (choose fresh output paths):

```sh
profile=third_party/metal2vulkan/crates/metal2vulkan-validation/profiles/amd-780m-hawkpoint-radv.json
python3 scripts/offline.py run --profile "$profile" --output build/route-a-v2 --require-complete
python3 scripts/probe_nir.py --route-a build/route-a-v2 --output build/nir-v2
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --output build/radv-import-v2
python3 scripts/probe_resource_abi.py --route-a build/route-a-v2 --nir-run build/nir-v2 \
  --radv-run build/radv-import-v2 --output build/resource-abi-v2
```

## RADV source prediction, not a measured register table

- At Mesa `4fac8318e4a533ea8be4782ba3e0ddb8742b14e6`, `src/amd/vulkan/radv_descriptor_set.c`
  and `radv_descriptors.c` imply 16-byte records at offsets 0/16/32/48 for the ordinary set,
  not four independent descriptor pointers in SGPRs. `push_descriptor_eligible` is not a
  push-descriptor selection, and Metal slot offsets are not Vulkan dynamic descriptor offsets.
- In `radv_shader_args.c:radv_declare_shader_args`, non-heap compute uses direct set pointers
  if not forced indirect and the set pointers fit the remaining user-SGPR budget (16 total
  before deductions). Otherwise there is an indirect table pointer. Descriptor arguments are
  declared before push-upload/dynamic descriptor arguments and inline push data. An indirect
  dispatch does not by itself select indirect descriptors.
- For ordinary ACO `gfx1150` compute, frozen defaults and no dynamic descriptors, the audit
  predicts set 0 in user SGPR 0. **If** optimization drops the dispatch-region reads and
  shader-info detects all remaining offsets, the predicted inline mask is `0xf00`, with
  push dwords 8–11 in user SGPRs 1–4 and no upload pointer. The declared push range remains
  48 bytes. The actual mask and locations are still unknown; report fields stay `null`.
- `radv_pipeline_compute.c:radv_compile_cs` establishes the order: optimized NIR, shader-info,
  argument declaration, postprocessing/descriptor lowering and then ACO. The next offline probe
  should measure `user_sgprs_locs`, inline mask, total count and dynamic flags for direct and
  forced-indirect cases before ACO. Actual GPU VA/ranges, address high bits, wave size and shader
  execution are outside this increment.

## Allocator measured with synthetic shader info

```sh
python3 scripts/probe_radv_args.py --output build/radv-args-checked
readelf -d build/radv-args-checked/radv_args
```

The probe builds individual Mesa object targets and calls the real `radv_declare_shader_args`
without loading the driver. Input is synthetic non-heap compute info for `GFX11_5`, descriptor
set mask `1`, inline candidate mask `0xf00`, no dynamic descriptors. A fresh stage is used per case.

| Case | Descriptor pointer | Push upload pointer | Inline push | User SGPR count |
|---|---|---|---|---:|
| Direct | set 0 at SGPR 0 | absent | SGPRs 1–4 | 5 |
| Forced indirect | table at SGPR 0 | absent | SGPRs 1–4 | 5 |
| Cannot inline all | set 0 at SGPR 0 | SGPR 1 | SGPRs 2–5 | 6 |

All three kept mask `0xf00`; the first two differ in slot semantics, not count. The probe
also checks the types, register file, width and offsets of the actual `ac_shader_args`. `readelf`
reported no direct Vulkan loader or ICD dependencies. The report records Mesa revision, object
hashes and executable hash. This does **not** fill in the real fixture's `user_sgprs`: the probe
supplies the shader-info flags instead of measuring them from optimized NIR.

## Measured allocator inputs from `vector_add` NIR

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --shader-info --output build/shader-info-checked
readelf -d build/shader-info-checked/radv_import
```

`aco_probe/radv_shader_info.c` starts from the restricted import, explicitly selects wave32,
lowers system values, and runs a bounded optimization loop before gathering NIR info. This is
not RADV's full frontend or its subgroup selection policy. The probe runs original Mesa
`radv_nir_shader_info_init`, `radv_nir_shader_info_pass` and `radv_declare_shader_args`, with a
zero-initialized non-dynamic layout and `stage.key.indirect_bindable` as the sole case switch.
The helper links Mesa compiler archives and selected object files, not the Radeon ICD.

Both cases measured set mask `0x1`, push span 48 bytes, inline candidate and allocated masks
`0xf00`, and no dynamic descriptors or upload pointer. Direct allocates a set pointer at
user SGPR 0; forced indirect allocates a table pointer there instead. Both put four inline
dwords in user SGPRs 1–4, for five user SGPRs total. Unlike the synthetic test, the masks
and flags came from analysis of the authored shader's optimized NIR. This result applies
only to the specialized input and selected policy.

## Targeted descriptor and ABI lowering

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --lower-abi --output build/abi-lowering-checked
```

For this fixture only, the helper gives the original Mesa passes an explicit set-0 layout
with four 16-byte records (`0/16/32/48`), wave32 and synthetic `address32_hi=0`. It runs
`radv_nir_lower_descriptors`, `ac_nir_lower_intrinsics_to_args` and `radv_nir_lower_abi`
on separate direct and forced-indirect clones, folds constants, eliminates dead instructions
and validates the resulting NIR. No live VA or descriptor memory is assigned.

The SSA gate traces each UBO/SSBO consumer to a scalar-memory descriptor load, checks its
record offset and direct set pointer or indirect table entry at offset zero, and matches the
data offset to the corresponding inline push argument. It rejects unresolved Vulkan resource,
push and workgroup/local ID intrinsics. A deliberately wrong address high word must also
fail the gate. `load_ubo`, `load_ssbo`, `store_ssbo`, and AMD argument intrinsics are expected
to remain. This is not full `radv_postprocess_nir`, and not a runnable GPU ABI. Next: check
remaining ACO prerequisites, including global-access lowering, before the first offline codegen.
