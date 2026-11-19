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
