# Открытые проблемы и план раундов (2026-11-21)

G3 остаётся **NO-GO**. Ни один раунд ниже R6 не трогает железо (без GPU, IOKit, kext, submit).
Номера строк — `src/phxbringup/PhxBringup.cpp` build 58u (аудит-дерево `/home/asada/git/StrixArc`, HEAD `3567988`).
Источник истины по фольтам: `/home/asada/git/StrixArc/docs/gpu-vm-sua-faults-round107.md`
(копия: `/run/media/asada/_________/nullarc/ROUND107_SUA_FAULT_FINDINGS_RU.md`).

## Таблица проблем

| # | Проблема | Доказательство | Гейт | Владелец |
|---|---|---|---|---|
| P1 | Алиасинг fence-слова разрешён проверкой диапазона | L1804-1806 (аудит); **guard реализован** `:1810-1825` | G3-02 | native-abi |
| P2 | Нет токена queue/incarnation; `adoptQueue` сеет fence значением с CPU | L1818-1820 (аудит); **токен реализован opt-in** `:462`, `:1959-1977`, `:4204`, `:3389` | G3-02/08 | native-abi |
| P3 | WAITSEQ fail-open и фолбэк `seq <= gSeq` | L4200-4203; L1939 | G3-06/07 | native-fence |
| P4 | Учёт фольтов — залаченный глобальный статус, сбрасывается `faultPoll`; атрибуция exact-mode ненадёжна | L1312-1315; wsperf 75/4883 | G3-07/08 | native-qa |
| P5 | Нативная compute-очередь никогда не проверялась на железе (0 compute-сабмитов) | bozero105/wsperf: 0 compute строк | G3-11 | native-implementer |
| P6 | Живые ABI-дескрипторы/GPUVM-привязки не доказаны | G3-04: offline PARTIAL, живых адресов нет | G3-04 | native-abi |
| P7 | Service-owned pins при close/stop клиента не доказаны; stop освобождает aperture раньше ready=false | G3-05/09 UNKNOWN | G3-09 | native-lifetime |
| P8 | Видимость CPU-readback (cache/порядок) не доказана | `FIRST_READBACK_GATE.md`; G3-10 UNKNOWN | G3-10 | native-implementer |
| P9 | Нет воспроизводимой сборки; хеш рантайм-образа не измерен | `KEXT_IDENTITY_LEDGER.md`; G3-01 PARTIAL | G3-01 | native-qa |
| P10 | Захваты логов фильтрованы/накопительны (dmesg 14 строк; единый phxboot.log) | `BUILD58_FAULT_EVIDENCE_20261121.md` | G3-01/08 | native-qa |

## План раундов

### R1 — ABI-проверка fence-алиасинга (P1, P2) — DONE 2026-11-21
- Цель: read-only проверка ABI 1.12: может ли клиент направить две очереди на одно fence-слово и
  различает ли HELLO/adopt инкарнации.
- Владелец: native-abi. Риск: низкий (только чтение).
- Критерий приёмки: письменный ответ с номерами строк + падающий host-тест на диапазон L1804-1806; без GPU.
- Итог: клиент ABI 1.12 до adoptQueue не имеет доступа (только debug-селектор 112 при debug+admin,
  L4102-4109/L3173); валидатор aliasing не отвергает (лишь диапазон/выравнивание, L1804-1806), токена
  очереди/incarnation в HELLO/phxn_info/WAITSEQ нет — `docs/R1_FENCE_ALIASING_ABI.md`; G3-02 UNKNOWN, G3 NO-GO.

### R2 — Хост-модель сигнала публикации bring-up (P3; G3-06) — DONE 2026-11-21
- Цель: хост-модель SET_RESOURCES: rptr против scratch-записи; разделение
  not-attempted / uncertain / published.
- Владелец: native-implementer. Риск: низкий (хост-модель).
- Критерий приёмки: модель воспроизводит rptr 11/11 = пакет принят при отсутствующей scratch-записи;
  тесты проходят на хосте; G3-06 не повышает статус без железа.
- Итог: модель `tests/test_bringup_publication_model.py` (исходы NOT_ATTEMPTED/UNCERTAIN/ACCEPTED/UNKNOWN,
  6 case): доказывает лишь корректность интерпретации вердикта публикации (rptr=критерий, не scratch;
  залаченный фольт-статус после сброса `faultPoll` = UNKNOWN); ничего не доказывает о железе —
  G3-06 без изменений, модель только на хосте.

### R3 — Неизменяемая запись завершения (P3, P4) — АУДИТ DONE 2026-11-21; №1–№2 реализованы, №3 смягчена (live UNKNOWN)
- Цель: предложение completion-record, не сбрасываемого `faultPoll`, с fail-closed тестами
  (без `seq <= gSeq` фолбэка и fail-open при `!gpuReady`).
- Владелец: native-fence. Риск: низкий-средний (схема + хост-тесты).
- Критерий приёмки: сценарии fail-open/fallback падают в тестах; спецификация записи с seq+incarnation.
- Итог аудита: решение **B** в `docs/COMPLETION_CONTRACT.md`. Механизм `RELEASE_MEM` и порядок
  корректны, но существующий fence не авторизует BO/GPUVM free: нет уникальности слова
  (`PhxBringup.cpp:1805-1806`), incarnation-токена (`:1818-1820`, `:3335-3338`, `:4195-4197`) и
  атомарного наблюдения (`:1899-1900`). Guard уникальности fence-слова **реализован**
  2026-11-21 в `adoptQueue` (индексы 0–2 под `gpuLock`, отказ `kIOReturnBadArgument` при
  перекрытии 8-байтных слотов). Incarnation-токен **реализован opt-in** 2026-11-21:
  `gAdoptGen` (`:462`, инкременты `:1825`, `:2101`), штамп истории `fseqGen` (`:2039`),
  `gpuSeqDone(seq, gen)` (`:1959-1977`, ненулевой токен обязан равняться текущему epoch),
  WAITSEQ in[2] (`:4204`), QUERYINFO reserved[3] (`:3389`); токен 0 = легаси.
  Наблюдение fence (№3) **смягчено подходом A** 2026-11-21: `queueFence` читает hi→lo→hi,
  повторяет до 4 раз при смене hi, иначе возвращает `0` (fail-closed) (`:1914-1932`).
  Текущие sha256: `PhxBringup.cpp` `a74bae65…54c17ee`, `PhxNativeABI.h` `f22bc01d…3fec928`.
  Host-тесты: 97/97 OK (в т.ч. 6 `IncarnationTokenTests`, 3 `StableObservationTests`).
  Kext не собирался/не загружался, на железе не проверен. Атомарность/когерентность 64-бит
  BAR0 на gfx1150 остаётся UNKNOWN — live-проверка обязательна; план —
  `FENCE_OBSERVATION_LIVE_PLAN.md` (submit требует отдельного одобрения). G3-06/07/08 — NO-GO/UNKNOWN.

### R4 — Модель lifetime/пининга (P7)
- Цель: модель service-owned pins через close клиента и stop сервиса; порядок освобождения aperture
  относительно ready=false.
- Владелец: native-lifetime. Риск: средний (разбор фактических `stop()`/`free()` путей).
- Критерий приёмки: контрпримеры закреплены хост-тестами; G3-09 остаётся UNKNOWN до железа.

### R5 — Модель видимости readback (P8)
- Цель: модель CPU-видимости данных (cache/sync, HDP) после завершения, до чтения.
- Владелец: native-implementer. Риск: низкий (хост-модель).
- Критерий приёмки: задокументированная memory-модель + заглушка харнесса; G3-10 остаётся UNKNOWN до железа.

### R6 — Предложение живых гейтов (P5, P9, P10)
- Цель: только предложение, как проверять живые гейты; требует **отдельного approval разработчика**,
  который этот документ не выдаёт.
- Владелец: native-qa. Риск: высокий при исполнении (железо); причина fault-шторма снята round107
  (не выключать KIQ SET_RESOURCES на bring-up).
- Критерий приёмки: письменный план с критериями остановки и минимальным blast radius; без submit без approval.

### R7 — План восстановления/отката
- Цель: процедуры recovery/rollback: known-good EFI/kext, проверка счётчиков, наличие
  `/Users/Shared/gpu/phxboot-setres` до загрузки.
- Владелец: native-lifetime. Риск: низкий (документ).
- Критерий приёмки: шаги с контрольными точками, dry-run на хосте где возможно.

Ничто в R1-R7 не меняет production `src/`, third_party или сборочные артефакты; изменения — только
документы и хост-тесты внутри `experiments/native-metal-poc/`. G3 остаётся NO-GO, пока не пройден
R6 approval и аппаратные гейты.

### Статус live-инструментов fence (2026-11-21, вариант A)

- Стенд готов: `fence_read` через селектор 102 (`count=2`, `hilohi`), `mesboot fencew`
  (`rel`/`wd`), `fence_baseline.sh`, `fence_observe.sh`; хеши `ec107fb9…`/`56546e86…`.
- Размещено на общем FAT; гайд — `nullarc/gpu/FENCE_RUN_RU.txt`.
- Хост — локальный LENOVO 21Q4 (dual-boot); OpenCore `Boot0000`, `phxdebug=1`; изоляция —
  `phxboot-off` + перезагрузка. В EFI сейчас round107 `55f42ea7…` (build-константа 58);
  аудированный build 58 — `04cacc…` (backup, откат из Linux).
- Прогон не выполнен: гарантия №3 на железе остаётся UNKNOWN. Критерий `wd: torn > 0`
  обязателен до интерпретации `rel`. G3 — NO-GO.

### Первый live-прогон fence (2026-11-21): недействителен

- Bring-up: PSP/TMR и firmware OK, SMU не ответил; MES `ADD_QUEUE` TIMEOUT; `fencew` rptr stuck;
  fence-слово `0`; `valid=0`, все samples `torn`. Атомарность не измерена.
- Похоже на второй bring-up в той же загрузке (`SETUP_TMR` 1 мс против ~92 мс в успешных
  atboot-логах). Нужна свежая загрузка и ровно один bring-up.
- Ридер: 130 755/226 127 samples/s — достаточно; ограничение трассы 20 000 строк.
- `fence_observe.sh` теперь fail-fast: SMU no-response, `ADD_QUEUE` не OK, активная очередь,
  `run=INVALID_*`.
- Следующий шаг: `baseline → wd` (ожидается `torn > 0`) → reboot → `rel`; без `wd`-контроля
  `rel` не интерпретируется. Гарантия №3 — UNKNOWN, G3 — NO-GO.
