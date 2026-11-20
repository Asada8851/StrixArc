# Модель происхождения завершения (completion provenance) — только CPU

**Это хостовая CPU-модель, а НЕ аппаратное доказательство.** Никаких GPU,
IOKit, submissions или firmware; результаты не изменяют статус G3 —
**G3 остаётся NO-GO** (см. `G3_EVIDENCE_MATRIX.md`). Модель живёт в
[`../tests/test_completion_provenance_model.py`](../tests/test_completion_provenance_model.py)
и мимикрирует семантику audited build58 (`PhxBringup.cpp`, грязное дерево
`3567988`) для проверки fail-closed классификатора: исход — только
UNKNOWN/INCOMPLETE, кроме positive control. В модели **нет incarnation-токена** —
совпадение fence-значения принципиально неотличимо от CPU-засева или следов
прежнего adoption.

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
| + | positive control | та же инкарнация, непрерывный успех → COMPLETED (контроль дискриминатора) | — |

## Границы

- Классификатор использует только наблюдаемое состояние драйвера (история,
  fence, readiness, intent/landing); ground truth (`executed`) служит лишь
  демонстрацией расхождения с оптимистичным `gpu_seq_done`.
- Номера строк относятся к исходникам build58, identity загруженного kext —
  UNKNOWN; совпадение двух файлов хешам не равно идентификации бинарника.
- Запуск: `python3 -B -m unittest discover -s tests -q` (хост-only, детерминированно).
