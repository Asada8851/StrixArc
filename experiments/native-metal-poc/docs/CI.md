# Host-only Linux and macOS checks

No existing production CI is changed. Suggested experiment-only matrix: Linux and macOS 15,
Python 3.10+, Rust >=1.98 for translator build; Mesa prerequisites per ACO_FEASIBILITY.
Do not install or run a Vulkan ICD, query hardware, use `vulkaninfo`, or enable upstream GPU cfgs.

## All hosts, no downloaded dependencies needed

```sh
cd experiments/native-metal-poc
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s aco_probe -v
python3 scripts/offline.py doctor
python3 scripts/offline.py generate
python3 scripts/offline.py run
```

Linux generation and empty-input runs must say `skipped`, not pretend success. The SPIRV-Tools
test is optional when tools are absent; CI should provision them through its approved environment
and ensure it did not skip. It assembles only a self-authored SPIR-V no-op and tests validator
rejection after truncation; it does **not** test AIR translation.

## Compiler lane (explicit pinned sources)

```sh
python3 scripts/verify_sources.py
python3 scripts/build_translator.py --allow-network
python3 scripts/probe_aco.py --help
```

Source verification includes local reference trees; restore those pins or separately record
which optional references are absent. Do not silently pass missing direct compiler sources.

On macOS with Xcode Metal tools:

```sh
python3 scripts/offline.py generate --require-complete
python3 scripts/offline.py run --require-complete --profile /path/to/explicit-profile.json
```

The profile must be supplied consciously and its provenance labelled (generic synthetic vs measured
OS/driver/GPU). Archive `generation.json`, source hashes, per-stage SPIR-V and upstream metadata,
stable `report.json`, separate `metrics.json` and all tool/pin data. Only authored fixture artifacts
may be shared; this repository stores source text, not generated AIR/metallib.

The current verified host invocation uses the supplied macOS 15.8.1 artifacts and the repository's
`amd-780m-hawkpoint-radv.json` profile. It is valid evidence for the front-end/translator harness
only. It must not be relabelled as Radeon 880M or `gfx1150` capability evidence.

Exit 0 + `status: skipped` is acceptable only for the discovery lane. The compiler lane uses
`--require-complete`: skip exits 3, actual failure 2. Native codegen and hardware execution are
separate gates even if every front-end row passes. Never invoke submission from CI in this phase.
