# BO create/free: разбор после round 102

Дата: 2026-11-15. Это разбор и план измерений, **не новая оптимизация и не готовый round 103**.

## Проверенная исходная точка

- `src/phxbringup/PhxBringup.cpp`: build 54; SHA256
  `c2f1b1bf91f9a0cfcd41e6c5ce848f62920039ce23a7bc42e11ce62f5c27ccc9`.
  Совпадает с `nullarc/source101/PhxBringup.cpp` на переносном разделе.
- EFI binary: SHA256
  `5b9e9d72f51dbb33e2172dc7966c3c0071a51272168a6589a2fa1f51f64ffa39`.
- Ядро по `20261115-131615-wsperf/state.txt:5`:
  `xnu-11417.140.69.712.69~1/RELEASE_X86_64` (macOS 15.8.1).
- Публичный XNU для сверки: tag `xnu-11417.140.69`, commit
  `43a90889846e00bfb5cf1d255cdc0a701a1e05a4`. **Это базовая версия, не точное совпадение
  с дополнительной ревизией установленного ядра.**
- Mesa изучалась только на чтение. Ни её исходники, ни binaries не менялись.

## Что действительно измерено

В round 102 оба BO probe завершились: по 96 циклов create/MAP/UNMAP/free, без
GPU submissions и CPU BO mapping. Для запрошенного VRAM-домена, 16 МиБ, batch=1:

| Стадия | Медиана из 8 образцов |
|---|---:|
| create | 3,5055 мс |
| MAP | 0,2560 мс |
| UNMAP | 0,1180 мс |
| free | 1,7690 мс |
| полный цикл | 5,6330 мс |

Источник: `20261115-131615-wsperf/boalloc100-after-batch.log`.
Сумма отдельных медиан не обязана равняться медиане полного цикла.
Нельзя приписать эти 3,5055 мс одному `bzero`, а 1,7690 мс — только VM teardown:
probe измеряет полные IOKit calls. Поздний legacy-проход не является парным
внутренним измерением каждой стадии: allocation/free заметно колеблются.

## Фактический путь драйвера

Номера строк ниже относятся к проверенному build-54 source.

### CREATE

1. `externalMethod`, 3140–3181: берёт **per-client `lock`** до handler.
   Время ожидания этого lock входит во внешний замер, но не отделено от тела операции.
2. `doBoCreate`, 3255–3301: checks, round-up до 4 КиБ, проверка domain/flags/budgets,
   поиск свободного handle. `visUsed/hiUsed/gttUsed` — accounting, не отдельные
   физические backend-аллокаторы.
3. 3303–3309: `IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task,
   kIODirectionInOut | kIOMemoryKernelUserShared, size, PAGE_SIZE)`.
   VRAM/GTT используют один и тот же путь. GPU VA alignment не передаётся как
   повышенный физический alignment: это намеренно, менять нельзя без отдельного обоснования.
4. 3312: **безусловный `bzero` всего BO** после успешного factory call.
5. 3313–3318: accounting, публикация `Bo` и результата с `PHXN_PLACED_ZEROED`.

В CREATE нет отдельного вызова `vmMap`, TLB invalidation или GPU fence wait.
Это не исключает блокировок, zeroing, wiring и другой работы внутри XNU factory.

### FREE

1. Тот же per-client `lock`.
2. `doBoFree`, 3322–3341: поиск BO; проход по **4096 software mapping records**;
   accounting; `boRelease`.
3. `boRelease`, 3344–3348: `complete()` явно вызывается **только для host imports**,
   затем `md->release()` и очистка `Bo`.
4. Обычный BO не вызывает `complete()` прямо здесь, но это **не означает отсутствия
   complete/unwire внутри destructor XNU**.

Нет явного GPU wait в `doBoFree/boRelease`. В отдельном probe GPU submissions вообще
нет, поэтому GPU completion не объясняет его миллисекундный free. Это не утверждение
об отсутствии ожиданий выше по стеку у реальных Metal ресурсов или блокировок внутри XNU.
Проход по mapping records имеет одинаковую длину для BO любого размера; по одним
внешним временам всё равно нельзя численно выделить стоимость scan и release.

### MAP / UNMAP / CLOSE — отдельные операции

- `doGemVa`, 3446–3503: GPU VA mapping/unmapping; именно здесь `vmMap/vmUnmap` и
  сохранённые barriers/TLB invalidation.
- `tools/mtlprobe/boalloc100.c:59–69`: явный UNMAP завершается **до** начала замера free.
  Таким образом, free в этом probe не включает ранее измеренный UNMAP.
- `clientClose/vmidFree` — отдельный teardown с возможным ожиданием lastSeq;
  он не входит в `free_ms` каждого образца.
- `doBoFree` удаляет software records, но сам не делает `vmUnmap` для каждого из них.
  Нормальный RADV destroy и probe делают UNMAP отдельно. Нельзя выводить из этого,
  что произвольный BO можно безопасно парковать или переиспользовать после BOFREE.

## Что добавляет публичный XNU

Источники — читать именно этот tag, не меняющийся `main`:

- [IOBufferMemoryDescriptor.cpp](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.140.69/iokit/Kernel/IOBufferMemoryDescriptor.cpp)
- [IOLib.cpp](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.140.69/iokit/Kernel/IOLib.cpp)
- [IOMemoryDescriptor.cpp](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.140.69/iokit/Kernel/IOMemoryDescriptor.cpp)

Для наших options, page alignment и page-sized capacities в публичном коде:

1. `initWithPhysicalMask` выбирает обычный aligned allocator, передаёт
   `Z_ZERO_VM_TAG_BT_BIT` в `IOMallocAligned_internal`.
2. `IOMallocAligned_internal` переводит `Z_ZERO` в `KMA_ZERO`; для больших размеров
   вызывает `kernel_memory_allocate` с этим флагом.
3. Непейджируемый IOBMD выставляет `kIOMemoryAutoPrepare`.
   `IOGeneralMemoryDescriptor::initWithOptions` вызывает `prepare()` при этом флаге
   (`IOMemoryDescriptor.cpp:2339–2341`). Поэтому factory уже включает не только
   выдачу виртуального диапазона.
4. `IOBufferMemoryDescriptor::free` сначала вызывает `super::free()`, затем
   `IOFreeAligned_internal`. В `IOGeneralMemoryDescriptor::free` при `_wireCount`
   вызывается `complete()` (`IOMemoryDescriptor.cpp:2355–2374`); aligned free для
   больших размеров идёт через `kmem_free`.

**Кандидат:** повторное zeroing в драйвере может быть избыточным на этой ветке XNU.
**Не доказано:** его стоимость на железе, совпадение private revision, допустимость
удаления на всех поддерживаемых ядрах. Документация используемого публичного IOBMD
метода не даёт здесь проверенной нами общей гарантии zeroed contents для всех версий.
Гарантию нашего ABI нельзя ослаблять на основании только одного публичного tag.

## Путь RADV / plugin: границы вывода

- `mesa/src/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c:373–407`:
  обычный destroy делает GPU VA UNMAP, затем BO free, accounting и VA range free.
- `mesa/src/amd/common/darwin/ac_darwin_drm.c:940–961`:
  cached CPU mapping, если есть, снимается до native BOFREE; далее userspace handle
  удаляется из таблицы и вызывается `acd_kext_bo_free`.
- У `boalloc100` такого CPU mapping нет. Его `free_ms` не является полной стоимостью
  release Metal texture. Нельзя складывать измеренные в разных процессах стадии
  и объявлять результат длительностью одного кадра WindowServer.

## Проверка модели на Linux

`python tools/bench/bo_lifecycle_test.py` извлекает реальные тела
`shape/findBo/doBoCreate/doBoFree/boRelease` и компилирует с ASan/UBSan против
**модельного** descriptor factory/destructor.

90 случаев: fresh memory изначально нулевая или poisoned; разные размеры/alignments;
VRAM/GTT/HI accounting; плохие запросы и allocation failure; explicit zeroing до
возврата; ordinary release без явного complete и host complete-before-release.
Проверено: даже для изначально нулевой модельной памяти текущий драйвер всё равно
делает один полный `bzero`; запрошенный большой VA alignment не превращается
в большой physical alignment; ошибки не публикуют BO.

Это проверяет текущую логику и инварианты будущей инструментализации. Это **не**
подтверждение поведения реального XNU, безопасности GPU lifetime или скорости.

## Следующее достаточное измерение

Новый обход userland probe не разделит время внутри закрытого factory/destructor.
Для количественного выбора нужен **измерительный kext**, без удаления zeroing:

1. Timing выключен при загрузке; включается только на ограниченную фазу и для
   выбранного PID. Не смешивать отдельный probe с WindowServer в одном счётчике.
2. Раздельные интервалы: client-lock wait, CREATE validation/slot search,
   **IOBMD factory (включая его внутренний auto-prepare)**, explicit driver `bzero`,
   FREE mapping scan/accounting, host complete (отдельный класс), `md->release`.
   Разделить работу внутри самого factory на VM allocation/zero/prepare такой
   внешний таймер не сможет — это явно указать в отчёте.
3. Счётчики count/bytes/error и elapsed по размерным группам; без адресов/contents,
   без IOLog на каждый allocation. Измерить overhead сравнением timing off/on.
   Между стадиями использовать один monotonic kernel clock; user/kernel residual
   не называть чистым «IOKit transport» — в нём есть scheduler и instrumentation.
4. Отдельная **проверочная, не performance-фаза**: проверить весь диапазон freshly
   allocated BO ДО существующего `bzero`, записать только zero/nonzero. Сам `bzero`
   всё равно выполнить до публикации BO. Не печатать найденные байты. Этот full-read
   меняет cache state и потому не должен загрязнять timing-сравнение zeroing.
5. Повторяемый native probe: create/free без GEMVA и create/MAP/UNMAP/free; один
   BO одновременно, фиксированные размеры и чередование/контрбаланс порядка.
   CPU mapping отсутствует; kernel allocator не менять; GPU submissions не нужны.
6. PTE batching держать одинаковым во всех сравниваемых фазах, не смешивать его A/B
   с allocator timings. Прогретая папка — отдельная фаза с фильтром WindowServer PID.
7. При stop/error/signal вернуть диагностические настройки; boot defaults безопасные.
   Перед EFI replacement — воспроизводимая baseline-сборка, source-only delta audit,
   host success/error tests, checksum-проверки и отдельный откат на build 54.

Никакого pooling/recycle, изменения physical alignment, IOMMU/mapper flags,
ослабления ожиданий или удаления `bzero/prepare/complete` на этом шаге.
Более сложный BO cache потребует отдельного доказательства unmap/retirement/zeroing
на повторной выдаче, особенно с несколькими queues/engines.

## Итог этого разбора

Есть конкретный кандидат на лишнюю работу — повторный полный zero-pass — и
конкретное объяснение, почему factory/release могут стоить миллисекунды без GPU wait:
внутри них есть VM и auto-prepare/complete teardown. Их доли **ещё не измерены**.

В этом разборе добавлены только этот документ и host test. Драйвер, ABI, EFI,
Mesa, staging package и номера ROUND/BUILD не изменены. Пакет остаётся round 102.
