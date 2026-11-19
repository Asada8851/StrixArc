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
