# Variant-A fence observation

Tools for the live measurement in `docs/FENCE_OBSERVATION_LIVE_PLAN.md`. The reader uses
PhxBringup's debug selector 102; it does not map BAR0 from user space and does not change the
loaded kext.

## Tools

- `fence_read.c` — reader. `lohi` gets `lo,hi` in one `count=2` call. `hilohi` gets `hi`, then
  `lo,hi` in one call, then compares `hi`; unstable samples are discarded. `--values` defines
  the set of values the writer emits, so a pair outside that set is counted as `torn`.
- `fence_baseline.sh` — read-only identity/preconditions capture.
- `fence_observe.sh` — isolated bring-up + writer + two readers; saves everything on the shared
  FAT volume. `rel` uses `RELEASE_MEM`, `wd` uses two `WRITE_DATA` packets as a torn control.
- `build-fence.sh` — cross-builds `mesboot` (with the new `fencew` command) and `fence_read`.

## Build on Linux

```sh
tools/fence_observation/build-fence.sh /home/asada/opt/nullarc-cross/env.sh
```

## Stage on the shared FAT volume

```sh
V=/run/media/asada/_________
cp tools/fence_observation/dist/mesboot      "$V/nullarc/gpu/phxctl/mesboot"
cp tools/fence_observation/dist/fence_read   "$V/nullarc/gpu/phxctl/fence_read"
cp tools/fence_observation/fence_baseline.sh "$V/nullarc/gpu/"
cp tools/fence_observation/fence_observe.sh  "$V/nullarc/gpu/"
```

## Run on macOS (isolated boot, no NMXAccel)

From the mounted FAT volume:

```sh
bash /Volumes/<volume>/nullarc/gpu/fence_baseline.sh
bash /Volumes/<volume>/nullarc/gpu/fence_observe.sh wd
bash /Volumes/<volume>/nullarc/gpu/fence_observe.sh rel
```

`wd` is expected to produce `torn > 0`: it proves the reader can see a split pair. `rel` is the
actual `RELEASE_MEM` test. Before the test, put the GPU on an isolated boot:
`sudo touch /Users/Shared/gpu/phxboot-off` + reboot, then check `ioreg -rc NMXAccel` is empty.
`fence_observe.sh` copies the new `mesboot`/`fence_read` from `~/gpu/phxctl` into
`/Users/Shared/gpu/phxctl` itself; `phxboot` reads the latter. Each run creates `nullarc/fence-observation-<stamp>-<mode>/` with
`writer.log`, `reader_hilohi.log`, `reader_lohi.log`, traces, bring-up and install logs.

Interpretation (plan §7):

- `rel` with `torn = 0`, `unstable = 0` over the achieved sample count → no practical torn pair
  observed through this path. This is a quantitative risk bound, not a proof of atomicity.
- `rel` with `torn > 0` and `unstable = 0` → a consistent pair was not observed; escalate.
- `rel` with `unstable > 0` but no torn → the reader detected a change; retry logic is working.
- any new fault/hang → abort, keep logs, G3 remains NO-GO.

No BO/GPUVM free, readback-as-success, or G3 gate change is authorized by these tools.

## Ready-to-run guide

`nullarc/gpu/FENCE_RUN_RU.txt` on the shared volume is the step-by-step hand copy of this
procedure (with the identity/round107 notes). A copy lives in this directory.
