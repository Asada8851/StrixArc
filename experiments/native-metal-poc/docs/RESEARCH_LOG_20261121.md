# RESEARCH LOG 2026-11-21 — хронологический индекс сессии

Индекс: каждый пункт — 1–2 строки со ссылкой на существующий документ. Таблицы не дублируются.

1. **Метод.** Только host: проверено состояние git; без GPU, без IOKit, без sudo. См. docs/STATUS.md.
2. **Baselines тестов.** Host-тесты 65 -> 80 -> 86; aco_probe — 5; четыре offline-пакета gfx1150 верифицированы. См. docs/ARCHITECTURE_CHECKPOINT.md.
3. **Аудит RELEASE_MEM ORDERING.** Разбор barrier/fence ordering. См. docs/RELEASE_MEM_ORDERING_REVIEW.md.
4. **Модель completion на host.** 9 fail-closed случаев, observational classifier, 2 aliasing-случая. См. tests/test_completion_provenance_model.py и docs/COMPLETION_PROVENANCE_HARNESS.md.
5. **Идентичность загруженного kext (build 58).** sha256 04cacc..., manifest ROUND106, hashes source106 равны audited-дереву; reproducible build отсутствует; G3-01 PARTIAL. См. docs/KEXT_IDENTITY_LEDGER.md.
6. **Evidence surfaces build 58.** Перечень наблюдаемых источников доказательств. См. docs/EVIDENCE_SURFACE_58.md.
7. **Fault-наблюдения build 58 и причина.** 403/9944 faults; SUA_ERROR из-за отсутствия KIQ SET_RESOURCES (см. /home/asada/git/StrixArc/docs/gpu-vm-sua-faults-round107.md); семантика rptr; в тех boot-ах switch был выключен. См. docs/BUILD58_FAULT_EVIDENCE_20261121.md.
8. **Семантика exact-mode.** fence >= seq под gpuLock; caveats: CPU seed и fence aliasing; подсчёт "75 с fault" ненадёжен. См. docs/STATUS.md.
9. **R1 — fence aliasing в ABI 1.12.** Клиент не может вызвать `adoptQueue` (только debug-селектор 112 при `debugEnabled` + admin, L4102-4109/L3173); `fenceOff` проверяется только по диапазону/выравниванию (L1804-1806), равные offset и пересечение ring/wb/doorbell не отвергаются; ни HELLO, ни `phxn_info`, ни WAITSEQ не несут queue/incarnation-токена. Ложный «done» достижим лишь при параллельном host tool. G3-02 остаётся UNKNOWN. См. docs/R1_FENCE_ALIASING_ABI.md.
10. **R2 — модель публикации bring-up.** 6 кейсов: нет строки `kiq: SET_RESOURCES` -> NOT_ATTEMPTED; полный `rptr` при отсутствии scratch -> ACCEPTED; частичный `rptr` -> UNCERTAIN; истёкшие 500 мс при полном `rptr` -> ACCEPTED; tally после сброса латча -> UNKNOWN. G3-06 остаётся MODEL ONLY. См. tests/test_bringup_publication_model.py.
11. **R3 — неизменяемая completion-record (проект; №1–№3 частично реализованы, см. пп.16–18).** Предложены поля `work_id`, `queue_id`, `epoch` (инкарнация — новая механика), `seq_in_epoch`, `publish_state`, `completion_state`; вне записи: raw fence-слово, глобальный `gSeq`, латч fault-статуса. Точки линеаризации admit/reserve/publish/observe/complete/release; fail-closed правила для re-adoption, fallback, timeout, сброса латча, fault без атрибуции, смерти клиента, stop, aliasing. Сам дизайн гейты не двигает: G3-07/G3-08 остаются FAIL/UNKNOWN. См. docs/OPEN_PROBLEMS_AND_PLAN.md.
12. **Gate-статусы (сводка; таблица в docs/G3_EVIDENCE_MATRIX.md не дублируется).** G3-01 PARTIAL; G3-02/03/05/06/08/09/10 — UNKNOWN или MODEL ONLY; G3-04 offline PARTIAL; G3-07 FAIL/UNKNOWN; G3-11 только CPU-модель; G3-12 не авторизован. Решение: NO-GO.
13. **Открытые неизвестные.** Живые дескрипторы/GPUVM bindings; pins через close/stop; readback visibility; compute queue не задействована; нет reproducible build; качество log capture; fence aliasing в host-инструментах. См. docs/OPEN_PROBLEMS_AND_PLAN.md.
14. **Коммиты сессии.** 425646c "Checkpoint host-only completion provenance model"; 4464f68 "Checkpoint loaded PhxBringup kext identity"; 2a01e69 "Checkpoint build 58 evidence surface and fault observations"; 8920ebf "Checkpoint exact-mode semantics and project docs to 2026-11-21"; b544064 "Checkpoint SUA fault cause and open-problems plan"; d6a4521 "Checkpoint R1 fence aliasing review and R2 publication model".
15. **G3-FENCE — аудит завершения.** Два параллельных read-only разбора (native-fence, native-abi) + перекрёстное ревью. Единый документ `COMPLETION_CONTRACT.md`; **вердикт B**: `RELEASE_MEM` и порядок корректны, fence не является certification. `RELEASE_MEM_ORDERING_REVIEW.md`, `EVIDENCE_SURFACE_58.md`, `R1_FENCE_ALIASING_ABI.md`.
16. **Гарантия №1 — уникальность fence-слова.** Guard в `adoptQueue` (`:1810-1825`): отказ `kIOReturnBadArgument` при перекрытии 8-байтных слотов compute/gfx/VCN; `PhxBringup.cpp` → `80c952b2…f16e603`. Тесты `test_equal_fence_off_is_accepted_today`, `test_proposed_guard_rejects_the_alias`.
17. **Гарантия №2 — incarnation-токен (opt-in).** `gAdoptGen` (`:462`, инкременты `:1825`, `:2101`), `fseqGen` (`:2039`), `gpuSeqDone(seq, gen)` с обязательным текущим epoch (`:1959-1977`), WAITSEQ in[2] (`:4204`), `QUERYINFO.reserved[3]` (`:3389`); токен `0` = легаси. Тесты `IncarnationTokenTests` (6). Найден и исправлен дефект: epoch сравнивался только с меткой истории.
18. **Гарантия №3 — стабильное чтение (подход A).** `queueFence` читает `hi→lo→hi`, retry до 4, иначе `0` (fail-closed) (`:1914-1932`); ABI и `RELEASE_MEM` не менялись. Тесты `StableObservationTests` (3). Атомарность BAR0 на gfx1150 — UNKNOWN; план live-измерения `FENCE_OBSERVATION_LIVE_PLAN.md` (не исполнялся).
19. **Итог и документация.** Полный host-набор 97/97; текущие sha256: `PhxBringup.cpp` `a74bae65…54c17ee`, `PhxNativeABI.h` `f22bc01d…3fec928`. Обновлены `COMPLETION_CONTRACT.md`, `COMPLETION_PROVENANCE_HARNESS.md`, `G3_EVIDENCE_MATRIX.md`, `ARCHITECTURE_CHECKPOINT.md`, `STATUS.md`, `OPEN_PROBLEMS_AND_PLAN.md`. Kext не собран/не загружен; **G3 — NO-GO**.

20. **Fence live tooling (вариант A).** `fence_read` через селектор 102 (`count=2`, `hilohi`),
    `mesboot fencew` (`rel`/`wd`), `fence_baseline.sh`, `fence_observe.sh`; хеши
    `ec107fb9…`/`56546e86…`. См. `FENCE_OBSERVATION_LIVE_PLAN.md`.
21. **Хост и EFI.** Тестовый хост — локальный LENOVO 21Q4 (dual-boot); OpenCore на общем FAT
    `nvme0n1p6` (`Boot0000`), `phxdebug=1`; изоляция — `phxboot-off`. В EFI сейчас round107
    `55f42ea7…` (build-константа 58), аудированный build 58 — `04cacc…`.
22. **Инструкция и статус.** Пошаговый гайд — `nullarc/gpu/FENCE_RUN_RU.txt` (+ копия в
    `nullarc/fence_observation/`). Live-прогон не выполнялся; G3 — NO-GO.

23. **Первый live-прогон fence — недействителен.** SMU не ответил на bring-up (`0xe00002d6`/
    `0xe00002d5`), MES `ADD_QUEUE` TIMEOUT, `fencew` rptr stuck, fence = 0, все samples torn.
    Гипотеза — второй bring-up в той же загрузке (`SETUP_TMR` 1 мс vs 92 мс). См.
    `FENCE_OBSERVATION_LIVE_PLAN.md` §10, `G3_EVIDENCE_MATRIX.md`.
24. **Исправления инструментов.** Ридер ограничен 20 000 строк трассы (иначе 1.08 ГБ за 35 с и
    100% FAT); `fence_observe.sh` проверяет SMU/`ADD_QUEUE`/активную очередь и пишет
    `run=VALID|INVALID_*`. Новые хеши: `fence_read` `56546e86…`, `fence_observe.sh` `07bba6aa…`.
25. **Раздел переименован в `EFIPART`.** Пути в гайде и документах обновлены; сырые трассы —
    `evidence/fence-observation-20261121-raw/` (gzip).
