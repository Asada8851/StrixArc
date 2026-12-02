# GPU VM faults на Strix Point: SUA_ERROR и KIQ SET_RESOURCES

**Дата:** 21 ноября 2026 г.
**Железо:** Strix Point (GC 11.5.0), macOS 15.8.1, kext PhxBringup build 58
**Статус:** причина найдена и подтверждена контрольной парой загрузок; обход не нужен —
достаточно не выключать KIQ SET_RESOURCES на bring-up.

---

## 1. Кратко

На Strix Point при обычной работе WindowServer копились GPU VM faults:

```
status 0x00000d32 = CPG (cid 6) read VMID 0, permission 0x3 mapping 1 walker 1
CP_GFX_ERROR = 0x00000010  (SUA_ERROR)
```

Faults полностью исчезают, если на bring-up отправлен пакет **KIQ SET_RESOURCES**
(`MES_SCH_API_SET_HW_RSRC`) с адресом cleaner shader `0x25B0000`. Без него CP читает
неинициализированный адрес shader-контекста и сообщает SUA_ERROR; адрес постоянен внутри
загрузки и меняется от загрузки к загрузке.

Проверено: 14 загрузок с включённым SET_RESOURCES — 0 faults; загрузки с выключенным —
403, 9944 и 2279 faults. Контрольная пара: одинаковые kext/mesboot, 59 faults из 4844
submissions при выключенном и 0 из 4839 при включённом.

---

## 2. Симптом

```
# GPU VM faults since boot: 2279 (status now 0x00000000)
status 0x00000d32 = CPG (cid 6) read VMID 0, permission 0x3 mapping 1 walker 1 more 0
page 0x16b0a57ce -> va 0x16b0a57ce000
CP_GFX_ERROR   0x00000010   SUA_ERROR (gc_11_5_0_sh_mask.h:11803)
CPG_UTCL1_ERROR 0x00000000
CPG_UTCL1_STATUS 0x00000001
CP_VMID_STATUS  0x00000000
CP_IB1_BUFSZ    0x00000000
CP_GFX_HQD_VMID 0x00000000
```

Свойства:

- один и тот же адрес на всю загрузку; между загрузками меняется
  (`0x92b08d5ca000` → `0x16b0a57ce000`);
- в IB и в дампе первого fault этого адреса нет (0 совпадений);
- приходит пачками по нескольку штук, чаще всего на `wait`/`submit`, между IB;
- к фризам не приводил: build 58 + fault times отработал без фризов и падений
  (`phxscanout_gpulate=0`, ритм 120/60 ровный).

`SUA_ERROR` — ошибка блока shader/user address, а не выборки IB и не обычный GART-промах
(`CPG_UTCL1_ERROR=0`, `CP_IB1_BUFSZ=0`).

---

## 3. Что НЕ является причиной

- **Смена VMID.** Exact mode: 4833 submissions на одном VMID 8 без смены — 59 с fault;
  при выключенном SET_RESOURCES. Модель «fault на каждой смене VMID» (round 78, 880M) на
  Strix в таком виде не воспроизводится.
- **Ошибка IB / GART.** `CPG_UTCL1_ERROR=0`, `CP_IB1_BUFSZ=0`, адреса нет в IB.
- **MES SET_HW_RESOURCES_1.** Он включён по умолчанию и не мешает, но именно KIQ-пакет
  совпадает с исчезновением faults.
- **Приложение/WindowServer.** Faults исчезают без изменения приложений — это конфигурация
  bring-up, а не поведение клиента.

---

## 4. Причина и исправление

KIQ-пакет `SET_RESOURCES` программирует адрес cleaner shader для CP. В mesboot это
`kiq_setres()`: страница `CLEANER_PG 0x25B0000`, заполненная одной инструкцией `s_endpgm`,
отправляется как `MES_SCH_API_SET_HW_RSRC` (`tools/phxctl/mesboot.c:646-663`).
Включается файлом `/Users/Shared/gpu/phxboot-setres` (`MESBOOT_SETRES=1`,
`mesboot.c:747`).

В логе успешной загрузки:

```
KIQ SET_RESOURCES at bring-up: on
kiq: SET_RESOURCES (queue mask ~0, cleaner shader 0x80025b0000) NOT DONE in 500 ms, rptr 11 of 11
```

Важно: `NOT DONE ... rptr 11 of 11` — **не ошибка**. `rptr 11/11` означает, что KIQ
прочитал всё кольцо, т.е. пакет принят. Не приземляется только scratch-запись после пакета
(так же было на 880M, где пакет дал 0 faults, `kiq_pm4.h:6-8`). Ориентироваться на `rptr`,
а не на «NOT DONE».

Linux-эталон:

- `gfx_v11_0.c:369-384` — `gfx11_kiq_set_resources`;
- `amdgpu_gfx.c:707` — отправляется при `!enable_uni_mes`;
- `gfx_v11_0.c:1753-1768` — гейт cleaner shader для GC 11.5.0: `mec >= 26`, `mes >= 114`;
  нашими firmware пройден (`mec 35`, `mes 256`);
- `mes_v11_0.c:1145-1165` — второй канал, MES `SET_HW_RESOURCES_1.cleaner_shader_fence_mc_addr`.

---

## 5. Доказательства

### 5.1. Все сохранённые загрузки

Сверка блока `phxboot.log` (наличие строки `KIQ SET_RESOURCES at bring-up: on`) с
`gpu-faults.txt`:

| загрузка | SET_RESOURCES | faults since boot |
|---|---|---|
| 2026-11-10 … 11-15, 14 загрузок | on | 0 в каждой |
| 2026-11-19 16:57 | off (phxboot выключил сам после незавершённого bring-up) | — |
| 2026-11-21 02:06 | off | 403, затем 9944 (тот же boot) |
| 2026-11-21 03:37 | off | 2279 |
| 2026-11-21 14:02 | **on** | **0** (4839 exact submissions) |

Типичная ошибка чтения логов: строка `kiq: SET_RESOURCES ...` печатается **только когда
переключатель включён**. Её отсутствие = выключен, а не «включён, но не дошёл».

### 5.2. Контрольная пара

| | прогон 1 (03:41) | прогон 2 (14:03) |
|---|---|---|
| kext | PhxBringup 46847EDB… | тот же |
| mesboot | каталог phxctl Nov 19 | тот же |
| build | 58 | 58 |
| SET_RESOURCES | **off** | **on** |
| сценарии | quick: idle/fpsanim/missioncontrol/launchpad/f1-exact | те же |
| exact submissions | 4844 | 4839 |
| из них с fault | **59** | **0** |
| faults since boot | 2279 | **0** |

Оба прогона: 119.5–120.1 движений/с, 124–129 транзакций/с, `gpulate=0`, VSync late 0.
Различие в конфигурации одно — файл `/Users/Shared/gpu/phxboot-setres`.

---

## 6. Что делать в проекте (нативный Metal)

1. **Не выключать KIQ SET_RESOURCES.** На Strix это не «эксперимент», а обязательный шаг
   bring-up. Файл `/Users/Shared/gpu/phxboot-setres` должен существовать до загрузки.
2. **Не считать `NOT DONE ... rptr 11 of 11` поводом отключать пакет.** Проверка завершения
   через scratch-запись ненадёжна; признак применения — `rptr` и отсутствие faults.
3. **Если появились SUA_ERROR после нового движка/очереди** — сначала проверить, не пропал
   ли SET_RESOURCES, и сравнить адрес fault между загрузками. Адрес, постоянный внутри
   загрузки и меняющийся между загрузками, — характерный признак этой проблемы.
4. **Fault-redirect на dummy page** (`GCVM_L2_PROTECTION_FAULT_CNTL`, `FAULT_DEFAULT`)
   маскирует остановку очереди, но не устраняет причину; не использовать как «фикс».
5. **Метрики**: `debug.phxvm_faults`, `debug.phxvm_fault_sync` (exact mode),
   `debug.phxvm_fault_times` (пассивный семплер, не чистит latch). Для прогонов использовать
   `fault_times` + `exact`, не `debug.phxvm_faults` внутри замера (он вызывает `faultPoll(5)`
   и чистит latch).
6. **Приложение не должно обходить это в шейдерах/API** — причина в bring-up, а не в клиенте.

---

## 7. Ограничения и открытые вопросы

- Причинность подтверждена на уровне загрузок (14 on / 3 off + контрольная пара), но не
  на уровне конкретного регистра CP: какой именно регистр остаётся неинициализированным
  при выключенном SET_RESOURCES, по логам не установлено.
- Значение `0x16b0a57ce000` при off не объяснено; вероятно, неинициализированное поле
  адреса shader-контекста.
- Диагностическая ветка `setres-probe` (`MESBOOT_SETRES_PG`, перенос cleaner-страницы)
  подготовлена, но **не нужна**: при включённом SET_RESOURCES faults и так 0. Осмысленный
  inverse-опыт (заведомо неотображённая страница) требует отдельного разрешения — это
  снова fault-шторм на живой машине.
- Выводы получены на build 58; при смене kext/firmware повторить проверку счётчиков.

---

## 8. Артефакты

- `nullarc/ROUND107_RUN1_ANALYSIS_RU.txt` — прогон 1 + Дополнение 2 (помечено как неверное)
  и Дополнение 3 (исправление).
- `nullarc/ROUND107_RUN2_ANALYSIS_RU.txt` — прогон 2, контрольная пара.
- `nullarc/ROUND107_FAULT_TIMES_SOURCE_NOTES.txt` — провенанс и две коррекции.
- `nullarc/NOTE_FAULT_TIMES_RU.txt` — короткая инструкция.
- `nullarc/setresprobe/` — пробная страница (не нужна), ACTIVATE/DEACTIVATE, диффы.
- Логи: `nullarc_logs/20261121-034158-faulttimes/`,
  `20261121-140300-faulttimes/` (корень раздела).
- Код: `tools/phxctl/mesboot.c:646-663` (`kiq_setres`), `:747` (вызов),
  `tools/phxctl/phxboot.sh` (создание переключателя), `tools/phxctl/full.sh`
  (`MESBOOT_SETRES`).
