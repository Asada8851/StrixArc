# Native Metal offline compute lab

**Host-only scaffolding, not a native Metal backend.** Target: `gfx1150` / GC 11.5.0.
No Vulkan loader/device, IOKit connection, dispatch, firmware or production runtime changes.

From this directory:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/verify_sources.py
python3 scripts/offline.py doctor
python3 scripts/build_translator.py                 # offline Cargo cache only
python3 scripts/offline.py generate                 # macOS + Xcode tools only
python3 scripts/offline.py run --profile /path/to/explicit-profile.json
```

`build_translator.py --allow-network` permits Cargo dependency downloads into **local**
`build/cargo-home`; it does not install Rust or bypass the upstream MSRV. See
[DEPENDENCIES](docs/DEPENDENCIES.md). Run `scripts/probe_aco.py --help` for the separate
host-only Mesa feasibility probe. Use `--require-complete` with `generate`/`run` in compiler
CI: skips then return 3, failures return 2. Default local discovery returns 0 for an explicit skip.

Only five self-authored MSL sources are accepted by the lab. `generation.json` ties metallib
hashes to source hashes; it is provenance bookkeeping, **not a security signature**.
Never point the lab at private application shaders. AIR and metallib are generated into ignored
`generated/`; all emitted shader modules and full reflection remain in ignored `build/`.

The profile is data only, **not** a live Vulkan device. No 880M profile was measured here.
Upstream `vk12-floor.json` is usable as a clearly labelled generic translation experiment, not
an assertion about 880M semantics/limits. Do not silently substitute a 780M capture.

Evidence and current limitations: [STATUS](docs/STATUS.md).
Architecture: [ARCHITECTURE](docs/ARCHITECTURE.md).
Future ABI review: [BASELINE_ABI](docs/BASELINE_ABI.md).
Linux/macOS test instructions: [CI](docs/CI.md).

New scripts, tests and authored fixtures carry `SPDX-License-Identifier: MIT`; no third-party
implementation was copied into them. Parent and external source licenses remain separate.
