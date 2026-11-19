# First offline gfx1150 artifact

From `experiments/native-metal-poc`, after reproducing the schema-2 NIR chain in
[RESOURCE_ABI](RESOURCE_ABI.md), use a fresh output directory:

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --aco --output build/aco-vector-final
```

This compiles the owned `vector_add`, direct set 0 only, using `CHIP_STRIX1`, `GFX11_5`,
explicit wave32 and a 32×1×1 group. `ac_fill_compiler_info` uses Mesa defaults without
a device query. The existing descriptor SSA gate runs before a restricted compiler tail:
return lowering; memory bit-size and global-address lowering; integer and algebraic
lowering; scalar constants and cleanup. Before ACO, the probe validates NIR and rejects
remaining returns, generic global loads, `u2u64` and vector constants. This is not full
`radv_postprocess_nir`. The chosen high address word is synthetic zero.

The ACO callback copies its borrowed code inside the callback. It accepts a single result
with zero symbols and zero constant bytes. The raw 172-byte buffer has a 152-byte instruction
prefix (`exec_bytes`, excludes guard words). Independent LLVM 23.1.5 disassembly wraps just the
prefix using `.byte` in a temporary ELF, then checks exact original bytes and contiguous addresses,
no decoder diagnostics, three buffer loads, one buffer store and `s_endpgm`. `llvm-mc --show-encoding`
alone was insufficient: it re-encoded one operand bit differently despite correct decoding.

Observed raw SHA-256: `1151b9ada1e5653a0983ca476c83bc2ba0fcc826859059b58fec8de57037c4b8`.
ACO config reports 108 SGPRs and 16 VGPRs (allocation fields, not user argument counts),
0 bytes of LDS and scratch, and WGP mode. There are five user SGPRs and inline push mask
`0xf00`. The raw binary and disassembly reproduced byte-for-byte. `readelf` shows no direct
Vulkan loader or ICD dependency; Mesa's build does link libdrm. No Vulkan device or GPU
execution is used. Neither final dispatch register state nor buffer/readback correctness has
been established. Do not upload this artifact as a runnable StrixArc pipeline.

## Stock RADV compiler comparison

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --radv-reference --output build/radv-reference-verified
python3 scripts/compare_radv_reference.py --restricted build/aco-vector-final --reference build/radv-reference-verified
```

The helper links unmodified `radv_compile_cs` from the pinned Mesa objects, including shared
compiler-side Vulkan utilities, and stops before `radv_shader_create`. The same specialized
SPIR-V, set-0 layout, default offline target model and synthetic address high word are used.
The reference requests wave32 via the RADV stage key. No ICD or loader is a dynamic dependency;
no device is created. The model deliberately leaves instruction prefetch distance at zero.

The stock path returns 164 raw bytes / 144 instruction bytes versus 172 / 152 for the
restricted path. Both disassemble completely. The stock listing uses a scalar buffer load for
`count` and coalesces the first two descriptor loads. This is a compiler difference, not a
performance or semantic measurement. Both paths agree on the reported five user SGPRs,
set-0 slot, inline mask, wave size, WGP, allocation counts, LDS and scratch.

For the **stock result only**, RADV postprocess returns `rsrc1=0x202c0001`,
`rsrc2=0x0000008a`, `rsrc3=0x00000020`. The probe decodes these against the pinned
`gfx115.json` register schema and checks expected fields including VGPR encoding 1,
user SGPR count 5, TGID X enabled, no scratch or LDS, WGP enabled and prefetch encoding 2.
This is not postprocessing of the restricted binary and these register words must not be
copied onto it. Program VA, dispatch dimensions, limits, resource lifetime and execution
remain unverified.

## Matched-NIR postprocess

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-v2 --postprocess \
  --output build/matched-postprocess-checked
```

The restricted path clones the final NIR **before** either backend call. Direct
`aco_compile_shader` captures the raw result; unmodified `radv_shader_nir_to_asm` compiles
the clone with the same arguments and target model and runs RADV binary postprocessing.
The helper refuses to compare configurations unless the entire legacy code buffer, executable
size and wave size agree. Both runs produced 172 raw bytes, 152 executable bytes, identical
to the earlier restricted artifact. Raw ACO `rsrc` words were all zero; postprocess supplied
`0x202c0001 / 0x0000008a / 0x00000020`. The six input SGPRs include one system input;
only five are user SGPRs. Register allocation counts (108/16), LDS, scratch, WGP and the
observed FP/memory mode fields did not change. Independent decoding checks the postprocessed
fields against the same pinned register table. Instruction prefetch distance stays synthetic
zero; no GPU VA, command packets or dispatch state were generated.

Next: define a versioned offline metadata contract that binds the ISA, argument layout and
postprocessed fields to the same compile, while keeping addresses and submission state out.
