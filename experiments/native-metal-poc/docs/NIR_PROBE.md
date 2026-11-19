# Offline SPIR-V → NIR frontend preflight

Mesa `4fac8318e4a533ea8be4782ba3e0ddb8742b14e6`, Linux x86_64, SPIRV-Tools v2026.4.
Using the existing Meson build, from `experiments/native-metal-poc`:

```sh
ninja -C build/aco-mesa -j2 src/compiler/spirv/spirv2nir
python3 scripts/probe_nir.py --route-a build/route-a-2026-11-19-fixed \
  --output build/nir-2026-11-19-pass
python3 -m unittest discover -s tests -v
```

Use a new output directory for each run. The first two commands exited 0. The probe produced
five `*.specialized.spv`, five `*.nir.txt` and a versioned `report.json` (all ignored locally).
The report records input, metadata, specialized SPIR-V and NIR hashes and tool identifiers.
All rows produced the compute entry `main`, workgroup `[32, 1, 1]`. In the threadgroup fixture
the dump contains shared `uint[1][32]` and a workgroup barrier with shared `ACQ|REL` semantics.
That is structural evidence, not a comparison of execution results.

The probe accepts the previously validated authored Route A batch using the explicit 780M
profile only. The translator emits `LocalSize` specialization defaults of `[1, 1, 1]`. The
probe gets the three IDs from the metadata, specializes to the manifest dimensions and freezes
the other specialization constants at SPIR-V defaults; it does not implement binding or dispatch
variants. `spirv-val` checks both before and after freezing with the profile's UBO layout flag
because `spirv-opt` does not accept that flag. No other optimizer passes are requested.

Mesa `src/compiler/spirv/spirv2nir.c` uses generic Vulkan-environment frontend options, not
`src/amd/vulkan/radv_shader.c:radv_shader_spirv_to_nir` or its target-specific address formats.
The probe verifies actual NIR stage, entry and dimensions, because the upstream CLI can exit 0
on a failed `spirv_to_nir` call. The binary was built via Mesa's `idep_vtn` target; `ldd` showed
SPIRV-Tools and standard system libraries, no Vulkan loader or Radeon ICD. No Vulkan device,
ACO invocation, AMD shader ABI, `gfx1150` ISA, dispatch or readback. No Mesa source changes.

## Restricted RADV-format import

```sh
python3 scripts/probe_radv_import.py --nir-run build/nir-selfcheck --output build/radv-import-final
readelf -d build/radv-import-final/radv_import
```

`aco_probe/radv_import.c` uses the address formats from the pinned RADV `radv_shader.c`
and two of its early explicit I/O passes. It calls Mesa's NIR validator before and after
I/O lowering (debug assertions required). The wrapper builds against the same Mesa
objects as `spirv2nir` without editing Mesa. It verifies the input hash, runs `spirv-val`,
and checks the SPIR-V capability, memory model and compute entry before launching Mesa.
The direct debug Mesa importer traps on a missing entry; use the wrapper, not the helper
with unchecked input.

On `vector_add`, `main` retained `[32, 1, 1]`. The final dump contains one UBO load,
two SSBO loads, one SSBO store and five push-constant loads. `readelf` showed no Vulkan
loader or ICD dependency. No packages were added. This is a restricted frontend reproduction,
not `radv_shader_spirv_to_nir` with live device capabilities/compiler options, descriptor
lowering, `radv_declare_shader_args`, or ACO. The next boundary is to map the explicit
resource operations and translator layout to RADV's descriptor and user-SGPR ABI.
