# Status — first offline increment, 2026-11-19

## Outcome

An isolated, tested **host-only fixture harness/scaffold** exists. It is **not** a completed
AIR→gfx1150 compiler, native Metal device, or runnable GPU backend. The authored G1 front-end
fixture gate is now passed; G2/G3 remain open.

The macOS artifacts supplied in `/home/asada/native_strix/output1` now provide a genuine G1
fixture set. All five self-authored AIR/metallib pairs passed the pinned `metal`/`metallib`
generation provenance checks. With the locally built metal2vulkan CLI and the explicit
`amd-780m-hawkpoint-radv.json` profile, Route A passed **5/5**: AIR/metallib → SPIR-V,
metadata checks and `spirv-val`. The validator needed `--uniform-buffer-standard-layout`,
which the chosen profile explicitly enables; the harness now derives that flag from the profile
instead of silently assuming it. This is a 780M profile used for a host translation test, not
an 880M/gfx1150 capability measurement.

Workspace: `/home/asada/native_strix/StrixArc`, branch `experiment/native-metal-offline-g0`.
Base and observed GitHub HEAD: `14f8265406dbeeb8c7f70b757db9c239db890061`.
No commits, force operations, release changes, driver installations, hardware dispatches or boot
changes were performed. Existing `/home/asada/git/StrixArc` developer modifications and the old
`/home/asada/nativestrix` checkout were only read, not edited. Production sources are unchanged.

## Added

- `fixtures/`: five self-authored uint compute MSL kernels, binding/case/workgroup manifest.
  They cover add, fill, indexed access, bounds canaries and a full-group LDS/barrier exchange.
- `scripts/offline.py`: doctor, user-owned Xcode fixture generation, provenance/hash checks,
  isolated external CLI translation, compute metadata shape checks, independent SPIR-V validation,
  profile-derived validator layout flags, stable reports, separate timing output, strict CI skip handling.
- `scripts/build_translator.py`: bounded CPU-only CLI build, isolated Cargo cache, pinned lock,
  no toolchain installation or MSRV override.
- `scripts/verify_sources.py`: verifies revision/index and actual checked-out source blob hashes,
  including sparse omissions and explicit Git CRLF conversions, without lazy blob downloads.
- `scripts/probe_aco.py`: separate real host Mesa build feasibility probe; see ACO_FEASIBILITY.
- `tests/test_offline.py`: 14 no-GPU smoke/negative/orchestration tests, clearly labelled mocks;
  `aco_probe/test_probe.py`: another 5 host-only build-probe tests.
- `dependencies.lock.json`, `cargo-dependencies.lock`, architecture/dependency/ABI/CI docs and
  `evidence/`: commands, tool versions and actual outcomes. External sources/builds are ignored.

## Commands and measured evidence

Commands below run from `experiments/native-metal-poc` unless stated otherwise.

| Command | Actual result / evidence |
|---|---|
| `git status --short --branch`, `git rev-parse HEAD` (repo root) | Initial new branch clean, SHA above. Subsequent changes confined to new experiment subtree |
| `git ls-remote https://github.com/Asada8851/StrixArc.git HEAD` | Exit 0, matches base; `evidence/strixarc-remote-head.txt` |
| `python3 scripts/verify_sources.py` | Exit 0; all checked files match pinned index; sparse scope reported in `evidence/source-verification.json` |
| `python3 scripts/offline.py doctor` | Exit 0; `evidence/doctor.json`, Linux tool matrix, hardware not attempted |
| `python3 -m unittest discover -s tests -v` | Exit 0; **14 tests OK**, including actual `spirv-as`/`spirv-val` on authored no-op and rejection of truncation; `evidence/smoke-tests.log` |
| `python3 -m unittest discover -s aco_probe -v` | Exit 0; **5 tests OK**; `evidence/aco/verification.txt` |
| `python3 scripts/offline.py generate` | Exit 0 + **skipped**, macOS/Xcode required; `evidence/generation.json` |
| `python3 scripts/offline.py run` | Exit 0 + **5 skipped** (no generated authored metallib); no translation claimed; `evidence/lab-report.json` |
| `python3 scripts/offline.py run --require-complete` | Exit **3**, as required for an incomplete CI gate; `evidence/lab-strict.json` |
| `python3 scripts/offline.py run --generated generated --output build/route-a-2026-11-19-fixed --translator third_party/metal2vulkan/target/release/metal2vulkan --profile third_party/metal2vulkan/crates/metal2vulkan-validation/profiles/amd-780m-hawkpoint-radv.json --validator /usr/bin/spirv-val --require-complete` | Exit **0**; 5/5 translation, metadata and SPIR-V validation passed. The first run without the profile-derived validator flag rejected 4 modules; rerun with the explicit profile feature passed all 5. Summary: `build/route-a-2026-11-19-fixed.stdout.json` |
| Offline Cargo build before dependency cache | Cargo exit 101, missing `ash` registry metadata; `evidence/translator/build.log` |
| Local-cache Cargo dependency download/build | Cargo exit 101, **Rust 1.97.1 < required 1.98**; `evidence/translator/build-network.log` |
| `python3 scripts/build_translator.py` | Script exit 2, Cargo 101, same MSRV blocker; `evidence/translator/repro.json`, `build/translator/build.log` |
| Mesa Meson configure via `scripts/probe_aco.py` | Real configure blocked on missing Python `mako >= 0.8`; `evidence/aco/status.json`, `build.txt`. No ACO library, shader binary or NIR translation was produced |
| Baseline ABI header `c++ -std=c++17 -fsyntax-only` assertions | Exit 0; normal transport struct sizes/offsets checked, no executable emitted; `evidence/baseline/probes.txt` |

Source import failures were investigated rather than counted as success: a no-local clone of the
old metal2vulkan partial repo failed on missing promisor objects; both old downloaded archives
failed with `Unexpected EOF`. The failed new extraction was removed, no old/user files deleted.
Working files were instead copied and **individually verified** against each pinned Git index.
Mesa CSV CRLF checkout conversion is honored; it is not source corruption. An initial LLVM
attribute scan over all 191k sparse paths timed out; the corrected verifier scans only present
paths and passed. These failed attempts do not establish successful builds.

## Tested / untested / blocked

**Tested:** Linux harness paths, deterministic empty-input reporting, unsafe/stale fixture
provenance rejection, malformed headers/metadata, translator failure/timeout classification,
validator absence/failure handling, process timeout cleanup, real SPIRV-Tools plumbing and
source-byte verification. macOS-produced self-authored AIR/metallib provenance passed; the actual
Route A translation produced valid SPIR-V and metadata for all five fixtures, and independent
SPIR-V validation passed with the profile's explicitly enabled layout feature. Orchestration mocks
do not count as translation evidence.

**Blocked:** no current G1 blocker. The earlier Rust/Mako blockers are resolved in the local
environment. G2 remains blocked on connecting validated SPIR-V to RADV's full compute lowering,
shader arguments and ACO output contract; no native ISA has been produced.
No material input is required to preserve or review this increment.

**Untested/unimplemented:** real fixture translation and reflection values; 880M capability
profile; macOS host portability and resource-limit enforcement; AMD native ABI validation;
NIR/ACO codegen, ISA hashes/disassembly/register statistics; dispatch/readback/canaries; reference
runtime comparisons; textures/graphics/Metal device/IOSurface/WindowServer integration.

No zero values or mock hashes were substituted for unavailable ISA, LDS/scratch, SGPR/VGPR or
hardware metrics. No shader compilation success is inferred from unit tests or source inspection.

Baseline audit also found source-reported hazards requiring later review: synthetic immediate
retirement when queues are not ready, BO teardown without an implicit completion wait, and
distinct per-queue versus global retirement semantics. `PhxNativeABI.h` attributes upstream
layouts to BSD-3-Clause while notices call them MIT. These are documented discrepancies, not
hardware failures reproduced in this pass; no production fixes were attempted.

## Next single smallest step toward G2

The generic Mesa SPIR-V→NIR frontend preflight now passes on all five authored inputs. See
[NIR_PROBE](NIR_PROBE.md) for the reproducer and scope. The restricted RADV-format import
also produced validated explicit I/O for `vector_add`. The logical resource comparison and
source-level RADV argument audit are in [RESOURCE_ABI](RESOURCE_ABI.md). The real RADV
argument allocator passes synthetic cases and now also consumes shader info measured from
the optimized `vector_add` fixture (direct and forced-indirect). Selected descriptor/ABI
lowering with an explicit set-0 layout also passes SSA-level checks for both variants.
The first restricted direct `vector_add` now produces `gfx1150` bytes via ACO, and LLVM
independently decodes its complete instruction prefix. See [ACO_CODEGEN](ACO_CODEGEN.md).
The stock `radv_compile_cs` reference now builds and runs offline, with matching selected ABI
metadata, different instruction bytes, and validated stock `rsrc1/2/3` fields. A matched-NIR
probe also validates postprocessed fields on exactly the restricted artifact's code bytes.
The restricted `vector_add` result now has a closed offline compiler artifact schema and
packager/verifier. A second authored fixture, `buffer_fill`, now passes the same offline
compiler and artifact gates with its own resource contract. `threadgroup_exchange` now
also passes with explicit LDS and a single-wave barrier. The 64-thread cross-wave fixture
from `output2` passes offline through ACO and packaging; a hardware `s_barrier` is present
in the decoded ISA. See [CROSS_WAVE](CROSS_WAVE.md). The [first readback gate](FIRST_READBACK_GATE.md)
now exercises acceptance/refusal on a CPU oracle and fabricated observations. GPU execution,
live queue readiness and readback remain untested; no submission adapter is implemented.
The build 58 telemetry review found partial attribution and raw fence observations, but not
a completion receipt tied to the same queue incarnation. Timeout-safe teardown independently
remains unproven. Next is design review of a fail-closed transport and in-flight lifetime
contract, not a native GPU test on build 58. The [offline transport model](TRANSPORT_CONTRACT.md)
now tests retained ownership through ambiguous publication, timeout, client death and lost
queue identity. It now also models separate retention budgets and service stop, and records a
candidate service ownership boundary with imports excluded. The quiescence proof is synthetic;
no producer or driver implementation exists for this contract. The host-only ordering tests
now cover 144 mock schedules; the source audit does not establish real IOKit callback ordering
or service quiescence. The active-wait model separately gates teardown on host callers and
in-flight GPU work. GPU testing remains blocked on build 58. See [INTERIM_RESULTS](INTERIM_RESULTS.md)
for the review handoff and open decisions.

G0 audit remains preliminary, not a 25–55 hour completed review. No trustworthy complete session
labor timer was captured; do not fabricate actual engineer-hours or revise the original G0–G8
effort ranges from elapsed subprocess timings. This pass provides concrete blockers/evidence,
not a promise of GPU compatibility or frame-time improvement.

## Состояние на 2026-11-21

Обновление только для документов; код не менялся, коммитов нет, GPU-работы не выполнялось.

1. **Идентичность загруженного kext — `PARTIAL`:** live `ioreg` — `phx-build` = 58, `IOMatchedAtBoot=Yes`; sha256 `04cacc56...` совпадает с артефактом nullarc/EFI-Kexts; listed in `ROUND106_SHA256SUMS`; `source106/PhxBringup.cpp` `034f505e...` и `PhxNativeABI.h` `c2f25e82...` равны аудируемому дереву. Воспроизводимая сборка отсутствует; хеш рантайм-образа независимо не измерен. См. `docs/KEXT_IDENTITY_LEDGER.md`, `evidence/kext-identity-20261121/`.
2. **Поверхности свидетельств:** `docs/EVIDENCE_SURFACE_58.md`; ни одна поверхность не доказывает завершение конкретной работы; `WAITSEQ` fail-open (L4200-4203), fallback `seq <= gSeq` (L1939), нет token очереди/инкарнации.
3. **Fault-наблюдения build 58:** `docs/BUILD58_FAULT_EVIDENCE_20261121.md`, `evidence/build58-faults-20261121/`; 403 и 9944 fault, единственная CPG (cid 6) с сигнатурой VMID-0 чтения по VA `0x92b08d5ca000`; gfx `rptr` продвигается при накоплении faults; 0 compute-посылок в обеих сессиях.
4. **Exact mode** (`state.txt` L7, `wsperf`): 4883 gfx-посылок дожидались, 75 — с fault, 0 — не завершившихся за 20 мс; fault-счётчик читает защёлкнутый глобальный статус post-completion (L1332), который `faultPoll` может сбросить (L1312-1315), поэтому атрибуция ненадёжна в обе стороны; вердикт 20 мс опрашивает `fence(q) >= seq` под `gpuLock` (L2019-2021, L1898-1901); оговорки: CPU-seeded fence (L1818-1820) и aliasing fence-слова (только range check, L1804-1806).
5. **Adoption:** один adopt на загрузку, эмитируется host-инструментом `tools/phxctl/mesboot.c` (L452-456, L1000-1003) через селектор 112 в `doDbgAdoptQueue` -> `adoptQueue`; `SET_RESOURCES` — первый опрос >500 мс, затем «this boot got through».
6. **Host-модель:** `tests/test_completion_provenance_model.py` — теперь 13 тестов, включая CPU-seed-alias и fence-alias; свежий прогон 2026-11-21: `python3 -B -m unittest discover -s tests -q` — 80 тестов, OK (exit 0); `python3 -B -m unittest discover -s aco_probe -q` — 5 тестов, OK (exit 0).
7. **Старые логи:** 15 сессий в `/home/asada/native_strix/nullarc_logs` не атрибутируются build 58; `dmesg.txt` там и в `out4` — короткие фильтрованные выдержки, отсутствие adopt-`IOLog` (L1824) — артефакт захвата.

**Итог:** G3 остаётся **NO-GO** для live native compute dispatch; никаких GPU-работ, submissions, IOKit-вызовов или изменений kext не было.

## Обновление 2026-11-21 (G3-FENCE)

Аудит завершён, вердикт **B**; нормативный документ — `docs/COMPLETION_CONTRACT.md`.

1. **Механизм.** `RELEASE_MEM` (`C0064900 | 06603514 | 40000000 | addr | seq`) и его порядок
   после IB корректны и совпадают по полям с Linux `gfx_v11_0.c:6111-6142`. Blockers — ABI и
   наблюдение, не аппаратный пакет.
2. **Блокеры:** алиасинг fence-слова, отсутствие incarnation-токена, неатомарное 64-бит
   наблюдение, fail-open пути (`seq <= gSeq`, `!gpuReady → busy=0`), reseed при re-adopt,
   освобождение VMID/BO без доказанного retirement.
3. **Изменения в рабочем дереве** (загруженный kext — по-прежнему build 58, эти изменения в нём
   отсутствуют): guard уникальности fence-слова (`PhxBringup.cpp:1810-1825`), opt-in epoch-токен
   (`:462`, `:1825`, `:2039`, `:2101`, `:1959-1977`, `:3389`, `:4204`), fail-closed стабильное
   чтение `queueFence` (`:1914-1932`). Хеши: `PhxBringup.cpp` `a74bae65…54c17ee`,
   `PhxNativeABI.h` `f22bc01d…3fec928`.
4. **Тесты:** 97/97 host (в т.ч. `IncarnationTokenTests` — 6, `StableObservationTests` — 3).
   Новых абстрактных моделей не добавлялось.
5. **Не закрыто:** атомарность/когерентность 64-бит BAR0 на gfx1150 — UNKNOWN (реализовано
   обнаружение гонки); гарантии №4–№7 открыты; failure signaling отсутствует. План live-измерения —
   `docs/FENCE_OBSERVATION_LIVE_PLAN.md`; исполнение требует отдельного одобрения.

**Итог:** G3 остаётся **NO-GO**.

## Обновление 2026-11-21 (подготовка live-измерения fence, вариант A)

GPU-операций не выполнялось; production `src/` не менялся; kext не пересобирался.

1. **Инструменты.** Собраны `fence_read` (селектор 102, `count=2`, режимы `lohi`/`hilohi`) и
   `mesboot` с командой `fencew` (`rel` = `RELEASE_MEM`, `wd` = два `WRITE_DATA` как контроль
   torn). Созданы `fence_baseline.sh` (read-only) и `fence_observe.sh` (изолированный bring-up +
   два ридера + писатель). Хеши: `mesboot` `ec107fb9…798be4`, `fence_read` `56546e86…398f7`.
2. **Размещение.** Всё лежит на общем FAT (`nvme0n1p6`): `nullarc/gpu/phxctl/{mesboot,fence_read}`,
   `nullarc/gpu/{fence_baseline.sh,fence_observe.sh}`, гайд `nullarc/gpu/FENCE_RUN_RU.txt`.
   `fence_observe.sh` при запуске сам копирует новые бинарники в `/Users/Shared/gpu/phxctl`
   (иначе `phxboot` использовал бы старый `mesboot` без `fencew`).
3. **Хост и загрузка.** Тестовый хост — локальный `LENOVO 21Q4` (dual-boot). OpenCore —
   `EFI/OC` на `nvme0n1p6`, запись `Boot0000`; `ShowPicker=true`, boot-args содержат
   `phxdebug=1`. Изоляция от `NMXAccel` — `phxboot-off` + перезагрузка.
4. **Identity EFI.** В `EFI/OC/Kexts/PhxBringup.kext` сейчас **round107** `55f42ea7…9169`
   (build-константа 58); аудированный build 58 — `04cacc56…2897` в `nullarc/EFI-Kexts/` и
   `round107-backup-before-faulttimes-20261121/`. Откат — `rollback_faulttimes107_efi.sh`
   (из Linux, затем перезагрузка). Это уточняет прежнюю запись «загружен build 58»: номер
   build совпадает, образ — round107.
5. **Не закрыто:** live-прогон (`baseline → wd → rel`) требует ручной загрузки в macOS;
   атомарность BAR0 остаётся UNKNOWN.

**Итог:** G3 остаётся **NO-GO**.

## Обновление 2026-11-21 (первый live-прогон fence: недействителен)

1. **Что запускалось.** На macOS 15.8.1, build 58, `strix-point`, без `NMXAccel`: 5 baseline и
   5 прогонов (`wd` 16:45, `rel` 16:32/16:50/16:54/16:59). Артефакты — `nullarc/fence-*` на
   разделе `EFIPART`.
2. **Результат.** PSP/TMR и firmware загрузились, но SMU не ответил
   (`0x3 -> 0xe00002d6`, `0x2/0x16 -> 0xe00002d5`); `mes ADD_QUEUE` TIMEOUT; `fencew` —
   `rptr stuck at 0`; fence-слово `0`, `valid=0`, все samples `torn`, `changes=1`.
   **Атомарность BAR0 не измерена.**
3. **Скорость читателя.** 130 755 samples/s (`hilohi`), 226 127/s (`lohi`) — методика быстрая;
   после заполнения FAT — 268/274 samples/s.
4. **Дефект инструмента.** Логирование каждого `torn` дало 1.08 ГБ за 35 с и заполнило 2 ГБ
   раздел. Трассы вынесены в `evidence/fence-observation-20261121-raw/` (gzip), ридер ограничен
   20 000 строк, `fence_observe.sh` теперь падает на SMU no-response / `ADD_QUEUE` TIMEOUT /
   уже активной очереди и пишет `run=INVALID_*`.
5. **Гипотеза.** Второй bring-up в той же загрузке: `SETUP_TMR` 1 мс против ~92 мс в успешных
   atboot-логах, SMU молчит. Требуется свежая загрузка и один bring-up; не доказано.
6. **Новые хеши.** `fence_read` `56546e86…398f7`; `fence_observe.sh` `07bba6aa…c2406`;
   `mesboot` без изменений `ec107fb9…798be4`.

**Итог:** G3 остаётся **NO-GO**; гарантия №3 — UNKNOWN; `wd`-контроль чувствительности не получен.
