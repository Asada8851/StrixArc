# Модель происхождения завершения (completion provenance) — только CPU

**Это хостовая CPU-модель, а НЕ аппаратное доказательство.** Никаких GPU,
IOKit, submissions или firmware; результаты не изменяют статус G3 —
**G3 остаётся NO-GO** (см. `G3_EVIDENCE_MATRIX.md`). Модель живёт в
[`../tests/test_completion_provenance_model.py`](../tests/test_completion_provenance_model.py)
и мимикрирует семантику audited build58 (`PhxBringup.cpp`, грязное дерево
`3567988`) для проверки fail-closed классификатора: исход — только
UNKNOWN/INCOMPLETE, кроме positive control. Легаси-путь (`WAITSEQ` in[2] = 0) остаётся без
incarnation-токена: совпадение fence-значения там неотличимо от CPU-засева или следов
прежнего adoption. Дополнительно модель отражает opt-in epoch-токен (`gAdoptGen`,
`fseqGen`, `gpuSeqDone(seq, gen)`), чтобы закрепить fail-closed ветку.

## Сценарии

| # | Тест | Дефект | Строки |
|---|------|--------|--------|
| 1 | fault-then-later-label | единый слот fence: позже M>N удовлетворяет N | 1936–1937 |
| 2 | adoption-after-observe | adoptQueue сбрасывает историю, CPU сеет fence из gSeq | 1810, 1819–1820 |
| 3 | adoption-wipe-history | доказательство N стёрто; повторный вопрос проходит по fallback | 1810, 1939 |
| 4 | history-wrap | таблица 64 записи, вытеснение по `i & 63`, пустая история → gSeq | 1905–1921, 1939 |
| 5 | fence-reuse | завершение M переписывает слот; N более не атрибуируем | 1936–1937 |
| 6 | skipped-work-advanced-label | метка выдана, публикация в ring не состоялась | 1939 |
| 7 | queue-missing | WAITSEQ без gpuReady: retired=emitted (синтетический retirement) | 4200–4203 |
| 8 | torn-read | наблюдение 64-бит fence двумя раздельными 32-бит чтениями | 1899–1902 |
| 9 | queue-fallback | compute-запрос оседает на gfx при отсутствии compute-очереди | 1944 |
| 10 | fence-uniqueness (guard реализован) | adoptQueue проверяет только диапазон/выравнивание, не сравнивает `fenceOff` двух очередей: алиасинг разрешён → сценарии 1/5/8 достижимы; guard резервирует 8-байтное слово | 1804–1806, 1810–1825 |
| 11 | incarnation-token (opt-in) | re-adopt стирает историю и сеет fence = gSeq → старый seq выглядит done; ненулевой токен требует текущий epoch + живую запись + fence ≥ seq, без fail-open fallback | 462, 1825, 2021, 2083, 3371, 4186, 4198–4210 |
| 12 | stable-fence-read (подход A) | 64-бит fence читается двумя 32-бит load: hi→lo→hi, при смене hi retry (4), иначе `0` (fail-closed); обнаружение гонки, не доказательство атомарности BAR0 | 1914–1932 |
| + | positive control | та же инкарнация, непрерывный успех → COMPLETED (контроль дискриминатора) | — |

Строка 10: тесты `test_equal_fence_off_is_accepted_today` (дефект существовал) и
`test_proposed_guard_rejects_the_alias` (guard отвергает совпадение и пересечение слов,
соседние адреса разрешает) фиксируют форму проверки. Guard **реализован** в `adoptQueue`
(индексы 0–2, под `gpuLock`, отказ `kIOReturnBadArgument`); kext не собирался и не
загружался, поведение на железе не проверено.

Строка 11: `IncarnationTokenTests` (6 тестов) закрепляют opt-in-ветку — токен 0 совпадает с
легаси-ответом; текущий epoch + живая запись + `fence ≥ seq` → done; `fence < seq` → нет;
старый epoch после re-adopt → нет (хотя легаси-путь говорит done); старый epoch при
сохранившейся истории другой очереди → нет (проверка именно текущего `gAdoptGen`);
вытесненный из истории seq с токеном → нет. Токен **не** делает fence-слово самодостаточным.

Строка 12: `StableObservationTests` (3 теста) — стабильное слово возвращается как есть;
one-shot смена даёт целое новое значение (не смесь old/new); непрерывно меняющийся hi → `0`
и `last_observation_atomic = False`. Это обнаружение гонки наблюдения, **не** доказательство
атомарности/когерентности 64-бит BAR0 на gfx1150: live-проверка остаётся обязательной,
гарантия №3 не закрыта полностью; G3 — NO-GO.

## Границы

- Классификатор использует только наблюдаемое состояние драйвера (история,
  fence, readiness, intent/landing); ground truth (`executed`) служит лишь
  демонстрацией расхождения с оптимистичным `gpu_seq_done`.
- Номера строк относятся к исходникам build58, identity загруженного kext —
  UNKNOWN; совпадение двух файлов хешам не равно идентификации бинарника.
- Запуск: `python3 -B -m unittest discover -s tests -q` (хост-only, детерминированно).
