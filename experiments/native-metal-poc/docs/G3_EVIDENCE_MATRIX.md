# G3 evidence matrix — first real native compute readback (NO-GO currently)

**Rule:** Every PASS must identify a concrete independent observation/record, exact source revision and, for hardware behavior, the **loaded** driver identity. Synthetic states or code review are not hardware proof. Use `PASS / FAIL / UNKNOWN` for each line; missing evidence = UNKNOWN, not PASS. This matrix itself does NOT authorize submission.

| ID | Gate | Required independently checkable evidence | Present status from uploaded docs |
|---|---|---|---|
| G3-01 | Loaded driver identity | macOS version, actually loaded kext/build and exact matching source+local modifications; provenance of build | PARTIAL: loaded image provenance established (build 58, sha256 04cacc..., source hash match); runtime image hash not independently measured (`docs/KEXT_IDENTITY_LEDGER.md`, `evidence/kext-identity-20261121/`) |
| G3-02 | Queue selection/ownership | Intended compute queue is the one that will receive work; no fallback to gfx or owner collision; identity per adoption/incarnation | UNKNOWN (hardware): one adopt per boot, emitted by host tool `tools/phxctl/mesboot.c` (L452-456, L1000-1003, selector 112 -> `doDbgAdoptQueue` -> `adoptQueue`). Рабочее дерево (не загружено): guard уникальности fence-слова (`PhxBringup.cpp:1810-1825`) и opt-in incarnation-токен (`gAdoptGen`, WAITSEQ in[2], info reserved[3]); см. `COMPLETION_CONTRACT.md`. Статус не меняется без собранного/загруженного kext и live-наблюдения |
| G3-03 | Readiness and mapping | Verified readiness occurs before live map, mapping valid for same context and generation | UNKNOWN; source can keep software mappings |
| G3-04 | Full compiled ABI | ISA, valid register state `rsrc1/2/3`, descriptor/user-SGPR/push data, wave/LDS/workgroup, placement/relo and resource bindings agree with actual target | PARTIAL offline for four fixtures; no live descriptors/addresses |
| G3-05 | Ownership before possible publish | Code, IBs, buffers, descriptor storage and GPUVM mapping/context have durable pins independent of client | UNKNOWN / current teardown inconsistent |
| G3-06 | Publication outcome | Transport identifies not-attempted vs uncertain vs definitely published without pretending timeout cancels work | MODEL ONLY: only observed publication signal is host-tool `SET_RESOURCES` first poll >500 ms then "this boot got through" (`mesboot.c` L1000-1003); `WAITSEQ` fail-open (L4200-4203) does not separate not-attempted/uncertain/published (`docs/EVIDENCE_SURFACE_58.md`) |
| G3-07 | Exact-work completion | Positive hardware-backed evidence associated atomically with accepted work AND same queue incarnation; no fallback synthetic retirement | FAIL / UNKNOWN (hardware; exact mode gives partial sub-evidence only): `fence(q) >= seq` observed for exact gfx seq under `gpuLock`; NOT per-work fault attribution (latched global status read post-completion L1332, may be cleared by `faultPoll` L1312-1315). Рабочее дерево (не загружено): opt-in incarnation-токен и fail-closed `queueFence` (`:1914-1932`); hardware-backed доказательства по-прежнему нет (`docs/BUILD58_FAULT_EVIDENCE_20261121.md`, `docs/EVIDENCE_SURFACE_58.md`, `docs/COMPLETION_CONTRACT.md`) |
| G3-08 | Timeout / lost identity | New work denied, existing pins retained; no silent release/recycle; proof for old incarnation before recovery | MODEL ONLY: legacy clients still have no token and `seq <= gSeq` fallback (L1939); рабочее дерево (не загружено) добавляет opt-in epoch-токен и fail-closed стабильное чтение, host-модель 97/97. 403/9944 build-58 faults — артефакт bring-up (missing KIQ SET_RESOURCES), round107 off 59/4844 vs on 0/4839 (`/home/asada/git/StrixArc/docs/gpu-vm-sua-faults-round107.md`); exact-work attribution по-прежнему отсутствует |
| G3-09 | Client-close/service-stop | CPU callers drained AND GPU cannot access memory; callback ordering, locks, destruction criteria actually validated | UNKNOWN |
| G3-10 | CPU readback visibility | Independently verified cache/ordering after completion, before reading host data | UNKNOWN |
| G3-11 | Full vector_add oracle | 33 active positions in padded 64, 31 inactive unchanged, 2 guard regions unchanged, inputs unchanged, u32 wrap; observed **on GPU** | CPU MODEL ONLY |
| G3-12 | Recovery and regression | Separate approved experiment, rollback plan, known-good EFI, production display/WindowServer uninvolved | NOT AUTHORIZED |

## Decisions

- `compiler artifact built` != `ready-to-dispatch pipeline` != `GPU completed work` != `CPU-visible readback`.
- `WAITSEQ` success does not necessarily indicate idle; debug-gated raw VRAM words and pre-doorbell trace events do not independently identify exact completion.
- A planned service-owned ledger is insufficient unless underlying BO backing AND GPUVM mappings/context survive client death and service stop until certified quiescence.
- IOKit `stop()`/`free()` lifetime constraints cannot be inferred from API names; verify relevant callback sequencing and locking against actual code and target OS.
- If ANY gate is FAIL or UNKNOWN, decision stays `NO-GO for live native compute dispatch`.

## Обновление 2026-11-21 (G3-FENCE)

- **Вердикт G3-FENCE — B**, см. `COMPLETION_CONTRACT.md`: `RELEASE_MEM` как механизм и порядок
  корректны, но fence не является certification и не авторизует BO/GPUVM free.
- **Рабочее дерево** (загруженный kext — по-прежнему build 58, эти изменения в нём отсутствуют):
  guard уникальности fence-слова (`:1810-1825`), opt-in incarnation-токен (`:462`, `:1825`,
  `:2039`, `:2101`, `:1959-1977`, `:3389`, `:4204`), fail-closed стабильное чтение
  (`queueFence`, `:1914-1932`). Host-модель: 97/97.
- **Гарантии:** №1 — реализована; №2 — реализована opt-in; №3 — смягчена (обнаружение гонки,
  атомарность BAR0 на gfx1150 остаётся UNKNOWN); №4–№7 открыты.
- **Следующее действие:** план live-измерения атомарности BAR0 — `FENCE_OBSERVATION_LIVE_PLAN.md`;
  исполнение (submit) требует отдельного одобрения.
- **G3 остаётся NO-GO**: ни одна строка не повышается до PASS этим обновлением.

This matrix is for research and authorization review only, not a recipe for submitting GPU commands.

## Обновление 2026-11-21 (fence live tooling, вариант A)

Подготовка live-измерения атомарности 64-бит fence; **исполнение ещё не выполнялось**, статусы
G3-07/G3-08 не меняются.

- **Стенд.** Читатель `fence_read` через `PHXN_SEL_DBG_VRAM_READ` (102): `count=2` — один
  `IOConnectCallMethod` на пару `lo,hi`; `hilohi` = `hi` → `lo+hi` → сравнение `hi`, до 4
  попыток. Писатель `mesboot fencew`: `rel` — один 64-бит `RELEASE_MEM` на событие;
  `wd` — два `WRITE_DATA` с NOP'ами (контроль torn). Исходники: `tools/fence_observation/`,
  `tools/phxctl/mesboot.c`. Ссылки на kext: `PhxBringup.cpp:4011-4022` (селектор),
  `:906-921` (`vramRead` без `gpuLock`), `:1914-1932` (`queueFence`).
- **Хеши.** `mesboot` `ec107fb9…798be4`; `fence_read` `56546e86…398f7`.
- **Хост.** `LENOVO 21Q4`, Ryzen AI 9 H 365 / Radeon 880M (`1002:150e`), dual-boot
  Linux/macOS; macOS — `nvme0n1p4`, OpenCore — на общем FAT `nvme0n1p6` (`Boot0000`,
  `EFI/OC`, `ShowPicker=true`), boot-args содержат `phxdebug=1`. Изолированная загрузка —
  `sudo touch /Users/Shared/gpu/phxboot-off` + перезагрузка (`bringup5.sh` отказывается при
  живом `NMXAccel`).
- **Identity.** В EFI сейчас round107 `55f42ea7…9169` (build-константа 58), аудированный
  build 58 — `04cacc56…2897` (в `nullarc/EFI-Kexts/` и backup-каталоге round107). Для
  селектора 102 эквивалентны; фактический хеш фиксирует baseline.
- **Инструкция.** `nullarc/gpu/FENCE_RUN_RU.txt` (+ копия в `nullarc/fence_observation/`).
- **Ожидание.** `wd`: `torn > 0` (проверка чувствительности). `rel`: `torn = 0` — граница
  риска, не доказательство атомарности; `torn > 0` — H2/H3 и эскалация.
- **G3 остаётся NO-GO.** Ни один gate не повышен; BO/GPUVM free по fence не авторизуется.

## Результат первого live-прогона fence (2026-11-21) — НЕДЕЙСТВИТЕЛЕН

Прогон состоялся на macOS 15.8.1 (`MacBookPro16,1`, Ryzen AI 9 H 365 / 880M), 5 baseline:
`phx-build=58`, `phx-chip=strix-point`, `NMXAccel` не запущен, `phxdebug=1`.

- **Bring-up не завершился:** PSP/TMR и все firmware загружены, но SMU не ответил
  (`0x3 -> 0xe00002d6`; `0x2/0x16 -> 0xe00002d5 no response`). `mes ADD_QUEUE` — TIMEOUT,
  `fencew` — `rptr stuck at 0`.
- **Fence не писался:** слово осталось `0x0000000000000000`, `valid=0`, все samples `torn`,
  `changes=1`. Это не torn-пара, а отсутствие записи.
- **Читатель работоспособен по скорости:** 130 755 samples/s (`hilohi`) и 226 127/s (`lohi`)
  до заполнения раздела; после заполнения — 268/274 samples/s.
- **Гипотеза причины:** второй bring-up в той же загрузке (`SETUP_TMR` 1 мс против ~92 мс в
  успешных atboot-логах; SMU молчит). Не доказано.
- **Побочный дефект:** трассы по каждому `torn` заполнили 2 ГБ FAT за 35 с; ридер теперь
  ограничен 20 000 строк, `fence_observe.sh` останавливается на SMU/`ADD_QUEUE`/активной
  очереди и маркирует `run=INVALID_*`.
- **Следствие для гейтов:** G3-07/G3-08 не меняются; гарантия №3 остаётся UNKNOWN.
  Контроль `wd: torn > 0` не получен, поэтому даже будущий `rel: torn=0` пока не
  интерпретируется. Сырые трассы: `evidence/fence-observation-20261121-raw/`.
