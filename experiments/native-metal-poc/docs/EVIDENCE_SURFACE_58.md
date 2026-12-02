# EVIDENCE_SURFACE_58 — наблюдаемые поверхности driver build 58 (read-only обзор)

- Дата: 2026-11-21. Метод: только чтение исходников и уже имеющихся дампов. Без GPU, без IOKit, без загрузки kext, без сети.
- Аудит-дерево: `/home/asada/git/StrixArc`, HEAD `3567988`; `src/phxbringup/PhxBringup.cpp` sha256 `034f505ed54f07fb…`
  (в дереве есть не-коммитнутые правки разработчика; содержимое проверено по хешу, дерево не изменялось). ABI: `src/phxbringup/PhxNativeABI.h`.
- `PHX_KEXT_BUILD 58u` — PhxBringup.cpp L61. Все номера строк относятся к этому содержимому.
- **Обновление 2026-11-21:** описанные поверхности относятся к **загруженному build 58** и остаются
  в силе для него. В рабочем дереве уже есть guard уникальности, opt-in incarnation-токен и
  fail-closed стабильное чтение fence (`COMPLETION_CONTRACT.md`), но **собранного/загруженного
  kext с ними нет**; номера строк там сдвинуты, поэтому цитаты ниже — только для `034f505e…`.

## Таблица поверхностей

| поверхность | доказывает | не доказывает | scope | после fault |
|---|---|---|---|---|
| start `setProperty` phx-build/chip/fb/msr — L656–726 (`phx-build` L695, `phx-chip` L696, MSR L705–718, `phx-fb-aper-*` L725–726) | Идентичность сборки, чип, размер/адрес FB aperture, MSR-снимок — записаны в IORegistry | Что вообще был queue, submit или какая-либо работа; конфигурация ≠ выполнение | per-boot immutable, значения boot-time only | Свойств fault-рекордов нет; срез start не меняется (только L692–693 hdp-flush) |
| HELLO `out[0..3]` — L3327–3339 (`PHXN_ABI_VERSION`/minor L3335, build L3336, `PHXN_MAX_IBS` L3337, `PHXN_VMID` L3338) | Совпадение build/ABI и VMID-конвенция клиента с kext | Ничего об исполнении: это handshake-константы, они успешны и при нулевой работе | per-client, до любой submission | Ответ не зависит от fault-статуса; повторный HELLO не отличает инкарнацию |
| QueryInfo `phxn_info` — L3342–3377 (`seq_emitted`/`seq_retired` L3367–3368, BO/GTT/VRAM-счётчики) | Счётчики emitted/retired и лимиты на момент вызова | Что retired привязан к выполнению: `seq_retired` подменён на `emitted` при `!gpuReady()` (L3368); бит `PHXN_INFO_HUNG` (PhxNativeABI.h L139) никогда не выставляется; бита «queue present» нет | snapshot глобальных счётчиков, без queue-индекса | Fault не виден в структуре; счётчики продолжают расти как ни в чём не бывало |
| WAITSEQ — L4157–4203 | Только «не занято сейчас»: опрос RELEASE_MEM-fence принятой очереди (L4170–4179) и `!done` в `out[0]` | Завершение конкретной работы: fail-open `!gpuReady → busy=0` (L4200–4203) и фолбэк `seq <= gSeq` (L1939) после `bzero` при re-adopt (L1810, посев fence L1819–1820); ни токена queue, ни токена инкарнации в аргументах | per-call poll по глобальному seq | `retired` после fault остаётся «всё до этой границы» (L4181); сам fault не возвращается |
| fence word `queueFence` — L1898–1901 + `PHXN_SEL_DBG_VRAM_READ` (L3302; PhxNativeABI.h L47) | Сырое 64-битное слово из BAR0 aperture по смещению очереди | Кто и какая очередь/работа его записала (ownership неизвестен); при re-adopt перезаписывается `gSeq` (L1819–1820) | одно dword-aligned чтение, 1..256 dword | Значение не аннотировано fault'ом; нельзя отличить «зависло» от «ещё не дошло» |
| F1/F1c fault records `syncSeq` — L1071–1079, вывод exact-режима L1398–1400, sysctl-объявления L235–257 | Привязку seq → конкретный VM fault в exact-режиме (VMID switch, idle) | Завершение успешной работы: `syncSeq` nonzero только когда fault случился; event-кольцо 64 (kEvts, L1070) с насыщением копирования (L1118), рекордов faults 16 (L1082); exact-режим ждёт 20 мс (L2017, сводка L1380) | debug-only, post-fault, sysctl | Полезен именно после fault, но вне exact-окна даёт только «0 — неизвестно»; отсутствие строки `kiq: SET_RESOURCES` означает выключенный переключатель bring-up, а завершение пакета судится по rptr (11/11 = принят), не по scratch-записи (`/home/asada/git/StrixArc/docs/gpu-vm-sua-faults-round107.md`) |
| `phxvm_fault_ibs` — handler L1189–1221 (sysctl L246–248) | Содержимое IB и seq: первые submissions boot + IB перед первыми 3 fault'ами | Порядок и факт исполнения: это снимок байлов кода, а не трассировка CP | 4 + 3 + 3 записи, только после fault | Дамп фиксирует прошлое; live-очередь и её incarnation не показывает |
| sysctl счётчики `phxbo_*`/`phxvcn_*`/`phxscanout_*` — L67–290 (объявления L67–71, L179–189, L205–290) | Агрегаты: вызовы,sem/ack miss'ы, копий и тайминги SDMA/scanout | Привязку к работе: значения глобальные, `phxbo_profile` прямо помечен «non-atomic snapshot» (L165); нет ни seq, ни queue id | global aggregates, RW-фильтры по PID | Продолжают суммироваться поверх fault'а; сбоя и восстановления не различают |
| ioreg live client list — `evidence/kext-identity-20261121/ioreg.txt` | Живые клиенты и их создателей (`IOUserClientCreator` pid, строки 35–75), класс `IOUserClientClass` | Наличие очереди/эпохи: свойства queue/epoch/incarnation в дампе отсутствуют; закрытые клиенты просто исчезают | snapshot живых объектов реестра | Список не говорит, пережил ли kext fault; retention 5 без seq |

## Топ-3 в сторону гейтов G3-06 / G3-07 / G3-08

- WAITSEQ (L4157–4203): ближайший кандидат к G3-07, но fail-open (L4200–4203), фолбэк `seq <= gSeq` (L1939) и отсутствие queue/incarnation токена оставляют его «not busy», а не «выполнено».
- F1c `syncSeq` (L1071–1079, L1398–1400): единственный механизм seq→событие; закрывает часть G3-08 (потеря идентичности видна), но только когда fault уже случился, поэтому не даёт положительного G3-07.
- `QueryInfo.seq_retired` (L3367–3368): подмена на `emitted` при `!gpuReady` — ровно тот «fallback synthetic retirement», который G3-07 запрещает; сам гейт не проходит, но дефект локализован и проверяем.

## Самое дешёвое read-only наблюдение

Посчитать в уже существующем логе kext строки `PhxBringup: adopted … queue` (IOLog на L1824): каждое появление = новый re-adopt, то есть смена incarnation очереди; это единственный сигнал смены инкарнации, доступный без GPU. В локальном `evidence/` такого лога сейчас нет, поэтому пункт остаётся обзорной заметкой, а не выполненным наблюдением.

## Граница отчёта

Обзор ограничен исходниками и property/sysctl-дампами: CPU-модель, ioreg-свойства, HELLO/QueryInfo-ответы и fence-слова не являются доказательством аппаратного завершения. Ничего не выполнялось на GPU, не вызывалось через IOKit, не переводилось в команды; recipes команд намеренно не приводятся. G3 остаётся NO-GO: G3-06 и G3-08 — MODEL ONLY, G3-07 — FAIL/UNKNOWN на audited build58-контракте (см. `docs/G3_EVIDENCE_MATRIX.md`).

Наблюдения build-58 за 2026-11-21 (bozero105/wsperf): см. `docs/BUILD58_FAULT_EVIDENCE_20261121.md` и копии в `evidence/build58-faults-20261121/`.
В обеих build-58 сессиях фольты были только на gfx-пути при 0 compute-сабмитах (native compute-путь не задействовался).
