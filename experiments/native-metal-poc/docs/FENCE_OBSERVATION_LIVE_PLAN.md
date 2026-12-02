# FENCE_OBSERVATION_LIVE_PLAN — атомарность 64-бит чтения fence через BAR0

**Дата плана:** 2026-11-21
**Статус:** план утверждён, инструменты варианта A собраны и разложены на общий раздел.
**Live-прогон не исполнялся** — требуется перезагрузка в macOS (см. §10).
**G3:** NO-GO (этот план не меняет статус).
**Связанные документы:** [COMPLETION_CONTRACT.md](COMPLETION_CONTRACT.md),
[COMPLETION_PROVENANCE_HARNESS.md](COMPLETION_PROVENANCE_HARNESS.md),
[RELEASE_MEM_ORDERING_REVIEW.md](RELEASE_MEM_ORDERING_REVIEW.md),
[G3_EVIDENCE_MATRIX.md](G3_EVIDENCE_MATRIX.md).

## 1. Вопрос

Можно ли через BAR0 получить **согласованное** 64-битное значение fence, которое GPU пишет
одним `RELEASE_MEM` (`DATA_SEL 2`), если CPU читает его двумя 32-битными load'ами?

Гарантия №3 контракта смягчена в рабочем дереве (`queueFence`, подход A: `hi→lo→hi`, до 4
попыток, иначе `0`). Это обнаружение гонки. План отвечает на другой вопрос: **возникает ли
гонка на gfx1150 практическим образом**, и достаточно ли обнаружения или нужен seq-lock.

## 2. Гипотезы

| # | гипотеза | наблюдаемое следствие |
|---|---|---|
| H0 | 64-бит значение наблюдаемо согласованно (BAR0/MC когерентны для этой пары) | все чтения равны одному из записанных значений; torn = 0 |
| H1 | возможен разрыв (torn) при смене hi/lo между load'ами | наблюдаются значения, которых GPU не писал (смесь old/new) |
| H2 | разрыв возможен, но `hi→lo→hi` его детектирует и retry даёт консистентный снапшот | подход A достаточен; torn-значения отбрасываются |
| H3 | разрыв систематичен (порядок половин фиксирован) и double-read не помогает | нужен seq-lock/двухфазная запись (вариант B) |

## 3. Не-цели

- Не доказывает memory-model XNU/PCIe за пределами наблюдённого поведения.
- Не доказывает завершение конкретной работы и **не авторизует** BO/GPUVM free или readback.
- Не проверяет fault/hang/reset-семантику (отдельные рубежи).
- Не заменяет live-проверку incarnation-токена и уникальности слотов.

## 4. Предусловия

1. Известная загрузка: `phx-build`/kext identity зафиксирована (`KEXT_IDENTITY_LEDGER.md`),
   хеши рабочего дерева записаны в журнал эксперимента.
2. KIQ `SET_RESOURCES` включён на bring-up (round107: без него 403/9944 fault).
3. `phxdebug=1`, root, GPU не используется WindowServer/RADV-клиентами (изолированный сеанс).
4. Известный-good EFI/kext и процедура возврата (`R7`), `phxboot-setres` на месте.
5. Логи/счётчики fault читаются до и после; blast radius — одна очередь, один тестовый буфер.
6. Явное одобрение на submit/reset-операции; без него исполнение запрещено.

## 5. Стенд (вариант A — через селектор, без mmap BAR0)

Пользовательский процесс **не может** mmap BAR0: доступ к VRAM из userspace идёт только через
debug-селектор kext. Поэтому читатель — отдельный root-tool поверх уже существующего
`PHXN_SEL_DBG_VRAM_READ` (102), а не собственная BAR-мэппинг-обёртка.

- **Читатель `fence_read`** (`tools/fence_observation/fence_read.c`):
  - `doDbgVramRead` разрешает `count` 1..256 dword (`PhxBringup.cpp:4011-4022`), поэтому пара
    `lo,hi` читается **одним** `IOConnectCallMethod` с `count=2`;
  - `vramRead` на BAR-пути читает `count` dword подряд без `gpuLock` (`PhxBringup.cpp:906-921`) —
    та же `fbAper`, что у `queueFence`;
  - режим `lohi`: один вызов `count=2` → `lo,hi`;
  - режим `hilohi`: `count=1` по `fenceOff+4` → `hi1`; `count=2` по `fenceOff+0` → `lo,hi2`;
    при `hi1 != hi2` sample помечается `unstable` и отбрасывается (порядок `queueFence`,
    `PhxBringup.cpp:1914-1932`, с syscall-границей);
  - `--values` задаёт множество значений писателя: всё вне множества считается `torn`;
  - `--trace` пишет `t_ns mode status value lo hi hi1 hi2`.
- **Писатель A (`rel`, `RELEASE_MEM`):** команда `mesboot fencew` с `FENCEW_MODE=rel` — один
  64-бит `RELEASE_MEM` (`0xC0064900`) на событие, значения
  `0x00000000FFFFFFFF`, `0x00000001AAAAAAAA`, `0x00000002BBBBBBBB`, `0x00000003CCCCCCCC`
  (не монотонны, все пересекают границу 32 бит). Backpressure по `rptr` из `GFX_WB`,
  watchdog 5 с.
- **Писатель B (`wd`, контроль):** `FENCEW_MODE=wd` — `WRITE_DATA` lo, NOP'ы, `WRITE_DATA` hi
  (32 dw). Здесь torn **обязан** наблюдаться: это проверка чувствительности читателя, а не
  `RELEASE_MEM`.
- **Синхронизация:** метки времени в ридере (`CLOCK_MONOTONIC`), `fencew` печатает `w`/`rptr`
  и итог; два ридера (`lohi` и `hilohi`) идут параллельно с писателем.
- **Оркестрация:** `fence_observe.sh rel|wd [seconds]` — изолированный bring-up
  (`bringup5.sh`, отказ при живом `NMXAccel`), `mesboot gart`, `mesboot mes`, два ридера,
  писатель, артефакты на общий FAT-раздел.

## 6. Процедура (вариант A)

1. Зафиксировать baseline: `fence_baseline.sh` — identity (`phx-build`, `phx-chip`), хеши,
   `kextstat`, fault-логи, `mesboot gpustat`. Только чтение.
2. `fence_observe.sh wd`: изолированный bring-up + `wd`-писатель + два ридера. Ожидание:
   `torn > 0` — ридер видит разрыв пары. Если `torn = 0`, читатель нечувствителен, и `rel`
   ничего не докажет.
3. Перезагрузка/повторный bring-up, `fence_observe.sh rel`: `RELEASE_MEM`, те же два ридера.
4. Прогнать `rel` не менее 2 раз (разные загрузки), чтобы исключить разовый артефакт.
5. Классификация sample: `valid` (значение из множества `--values`), `torn` (вне множества),
   `unstable` (hi не сошёлся между вызовами), `stale` (значение из множества, но не текущее —
   допустимо и считается через `changes`).
6. Сохранить журналы: `nullarc/fence-observation-<stamp>-<mode>/` (`writer.log`,
   `reader_lohi.log`, `reader_hilohi.log`, трассы, `bringup.log`, `install.log`, `summary.txt`).

## 7. Метрики и критерии

Единица учёта — **sample** (`count=2`, то есть один согласованный кандидат-64-бит), а не
отдельный dword: syscall-граница `hi|lo+hi` — часть наблюдаемого пути.

| метрика | порог |
|---|---|
| samples на прогон `rel` | цель ≥10⁷; фиксируется фактический `rate` |
| переносов 32-бит (смен значений в `rel`) | ≥10³ суммарно |
| `torn` | фиксируются все; цель 0; в `wd` обязан быть > 0 |
| `unstable` (`hi1 != hi2`) | считаются; доля и распределение |
| `changes` | ожидаемо равно числу смен, которые успел прочитать ридер |
| fault/таймаут/hang | 0 новых; иначе abort |

**Интерпретация:**

- **`wd`: `torn > 0`** — обязательное предусловие. Иначе методика невалидна (ридер не видит
  разрыв, и `rel` с `torn = 0` ничего не значит).
- **`rel`: `torn = 0`, `unstable = 0` на ≥10⁷ samples и ≥10³ переносов** → H0/H1 практически
  не наблюдаются; подход A остаётся защитой, вариант B не обязателен. Это **не**
  доказательство атомарности, а количественная граница риска; в контракте №3 остаётся
  «смягчена, live-подтверждена частично».
- **`rel`: `torn > 0`, `unstable` покрывает их retry'ем** → H2: подход A обязателен,
  документировать частоту.
- **`rel`: `torn > 0`, retry не убирает** → H3: переходить к варианту B (seq-lock/двухфазная
  запись) либо к in-kernel таймингу; гарантия №3 без этого не закрывается.
- Любой fault/hang → немедленный abort, разбор, G3 остаётся NO-GO.

## 8. Abort / rollback

- Abort: новый VM fault, CP hang, таймаут очереди, покраснение экрана, рост fault-счётчика.
- Действия: остановить писатель, не сбрасывать GPU без отдельного плана, сохранить логи,
  вернуться к known-good загрузке.
- Rollback кода не требуется: план не меняет production; изменения рабочего дерева уже
  зафиксированы хешами.

## 9. Артефакты

- Общий FAT-раздел: `nullarc/fence-observation-<stamp>-<mode>/` — `writer.log`,
  `reader_lohi.log`, `reader_hilohi.log`, `reader_*.trace`, `bringup.log`, `install.log`,
  `summary.txt`. Плюс `nullarc/fence-baseline-<stamp>/` от baseline.
- Инструменты: `tools/fence_observation/` (`fence_read.c`, `fence_observe.sh`,
  `fence_baseline.sh`, `build-fence.sh`, `README.md`), `fencew` в `tools/phxctl/mesboot.c`.
- Инструкция: `nullarc/gpu/FENCE_RUN_RU.txt` на разделе
  (копия — `nullarc/fence_observation/FENCE_RUN_RU.txt`).
- Хеши собранных бинарников: `mesboot` `ec107fb9…798be4`, `fence_read`
  `56546e86…398f7` (Mach-O x86_64).
- **Identity загружаемого kext.** В `EFI/OC/Kexts/PhxBringup.kext` сейчас лежит
  **round107** диагностический образ `55f42ea7…9169` (та же build-константа 58,
  исходник `3e6cd19f…`); аудированный build 58 — `04cacc56…2897`
  (`nullarc/EFI-Kexts/`, `round107-backup-before-faulttimes-20261121/`). Для селектора
  102 они эквивалентны; в отчёт пишется фактический хеш из baseline. Откат —
  `nullarc/rollback_faulttimes107_efi.sh` (только из Linux, затем перезагрузка).
- Production `PhxBringup.cpp` (`a74bae65…54c17ee`) и `PhxNativeABI.h`
  (`f22bc01d…3fec928`) не пересобирались и не загружались.
- Обновление `COMPLETION_CONTRACT.md` §5/§8 и `G3_EVIDENCE_MATRIX.md` G3-07/G3-08 по факту.

## 10. Журнал попыток исполнения

| дата | результат | детали |
|---|---|---|
| 2026-11-21 | **BLOCKED** | Тестовый Mac недоступен с ведущего хоста: `ssh imac` → `No route to host` (192.168.0.100), `ip neigh` — `FAILED`, альтернативные адреса .101/.103/.104 не отвечают. Ни одной GPU/IOKit-операции не выполнялось. |
| 2026-11-21 (повтор) | **уточнение, не блокер** | `ssh imac` отвечает, но это **iMac11,3** (Mac OS X 10.9.5, AMD Juniper) без `PhxBringup`. Это **не** тестовый хост. |
| 2026-11-21 (инвентаризация) | **хост найден локально** | Тестовый хост — сам ноутбук `LENOVO 21Q4` (Ryzen AI 9 H 365, Radeon 880M `1002:150e`, gfx1150), **dual-boot Linux/macOS**. macOS — раздел `nvme0n1p4` (APFS). Общий FAT-раздел (`nvme0n1p6`, метка нечитаема) смонтирован в Linux как `/run/media/asada/_________`; в нём уже лежит `nullarc/` (bring-up, `mesboot`, `TESTS`, round107). SSH к macOS-стороне с Linux невозможен: это та же машина в другой загрузке. |
| 2026-11-21 (подготовка) | **инструменты готовы** | Выбран вариант A. Собраны `fence_read` и `mesboot` с `fencew`, созданы `fence_baseline.sh` и `fence_observe.sh`, всё разложено в `nullarc/gpu/` и `nullarc/gpu/phxctl/` на общем разделе. Kext не пересобирался. В EFI загружается round107 `55f42ea7…` (build-константа 58); аудированный build 58 — `04cacc…`. Пошаговый гайд — `nullarc/gpu/FENCE_RUN_RU.txt`. |
| 2026-11-21 16:32–16:59 | **прогон выполнен, данные НЕДЕЙСТВИТЕЛЬНЫ** | 5 baseline и 5 прогонов на macOS 15.8.1 (build 58, strix-point, `NMXAccel` нет). Bring-up загрузил PSP/TMR и все firmware, но SMU не ответил: `msg 0x03 -> kr 0xe00002d6`, `msg 0x02/0x16 -> kr 0xe00002d5 (no response)`. `mes ADD_QUEUE` → TIMEOUT, `fencew` — `rptr stuck at 0`, fence-слово осталось `0`, все samples `torn` (`valid=0`). Атомарность не измерена. |
| 2026-11-21 (разбор) | **причина, гипотеза** | В успешных atboot-логах `SETUP_TMR` ≈ 92 мс и все SMU-сообщения `resp 0x01 (OK)`; в неудачном — `SETUP_TMR` 1 мс и SMU молчит. Это похоже на **второй bring-up в той же загрузке** (PSP уже держит TMR, mailbox в другом состоянии). Не доказано; альтернатива — bring-up после того, как панель забрал `PhxAMDFB`/WindowServer. |
| 2026-11-21 (побочный дефект) | **раздел заполнен** | Ридер писал каждый `torn`: 1.08 ГБ трасс за 35 с, FAT (`EFIPART`, 2 ГБ) заполнен на 100%, последующие прогоны писали пустые/битые логи. Трассы перенесены в `evidence/fence-observation-20261121-raw/` и сжаты; ридер ограничен 20 000 строк на файл. |
| — | **следующая попытка** | Свежая загрузка, **один** bring-up на boot. `fence_observe.sh` теперь сам отказывается при SMU no-response / `ADD_QUEUE` TIMEOUT / уже активной очереди и пишет `run=VALID|INVALID_*`. Порядок: `baseline → wd → reboot → rel` (см. гайд). |

## 11. Что этот план **не** разрешает

- Не разрешает освобождение BO/GPUVM по fence.
- Не разрешает readback как доказательство успеха.
- Не меняет вердикт **B** и статус **G3 NO-GO**.
