# Локальный разбор BO churn для round 107

Дата: 2026-11-16. Частный source audit для пользователя, не публикация/вклад в Mesa.
**Изменений plugin/Mesa/драйвера и включения recycling здесь нет.**

## Зачем возвращаемся к приложению

`20261115-233718-bozero105` подтвердил регрессию full scalar zero-check:
640 успешных lifetimes, 512 measured samples, 128 стабильных snapshots.
240 eligible CREATE пропустили запись, fallback не потребовался, но CREATE и
CREATE+FREE больших BO замедлились в обоих порядках A/B. Для 16 МиБ pooled
measured CREATE: VRAM 2.4255→3.3545 мс, GTT 2.144→3.3595 мс.
Эти времена не являются длительностью кадра. Zero-check остаётся выключенным;
дальнейшего UI A/B этой оптимизации не будет.

## Проверенный source path

1. `src/nmplugin/NVMTLDevice.m:828–886`: `newTextureWithDescriptor:` учитывается
   в `NVS_TEXNEW`. Обычная color texture создаётся через
   `nvmtl_vk_image_create_typed`, если opt-in park не вернул подходящий image.
   Ключ park включает dimensions, format/bpp, mips, storage, texture type/layers.
   `nvmtl_texpark.h:40–44` включает этот обычный texture park только при
   `NVMTL_TEX_RECYCLE=1`; этот флаг не меняется данным раундом.
2. `src/nmplugin/nvmtl_vk.c:1880–1919`: fresh typed image path создаёт image,
   получает memory requirements, вызывает `nvmtl_alloc_opaque_image_mem`, затем
   bind memory и image view. `1761–1810` содержит backing allocation, memory-type
   selection, budget/OOM retry и spill. Поэтому `tex_ms` — не только native
   CREATE: туда входят другие Vulkan/ObjC операции и возможные retries.
3. Локальный Mesa `src/amd/vulkan/radv_device_memory.c` связывает обычное
   allocation с BO path; winsys
   `src/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c:520–650` выбирает flags/domains,
   резервирует VA, вызывает `ac_drm_bo_alloc`, затем GPU VA MAP.
   Darwin bridge `src/amd/common/darwin/ac_darwin_drm.c:870–917` вызывает
   `acd_kext_bo_create` на обычном native пути. Host/import/virtual/placed paths
   отличаются; нельзя объявлять каждый Metal texture отдельным native BO.
4. `NVMTLObjects.m:1176–1192`: dealloc может park подходящую backing image либо
   вызвать `nvmtl_vk_image_destroy`. Views/parent/heap/buffer-backed textures имеют
   отдельную ownership-семантику. `nvmtl_vk.c:6025–6033` сохраняет upload barrier,
   уничтожает view/image и освобождает непомещённую backing memory.
5. RADV winsys destroy `radv_amdgpu_bo.c:373–407` делает GPU VA UNMAP отдельно
   перед `ac_drm_bo_free`. Darwin free `ac_darwin_drm.c:940–961` снимает cached CPU
   mapping до native BOFREE и удаляет handle из таблицы. Убирать эти шаги или
   удерживать backing после FREE на основании частоты allocations нельзя.

## Что пока НЕ установлено

- Не установлено, что WindowServer или Dock запрашивает лишний resource, а не
  несколько нужных одновременно живущих ресурсов одинаковой формы.
- Native diagnostic bins — верхние size bounds, не точные dimensions/format,
  allocation site или identity texture. CREATE/FREE count mismatch не доказывает
  leak: host imports, in-flight lifetimes и разные окна измерения разнятся.
- Нельзя приписать полную `tex_ms` одной BO factory или сложить user/plugin/kernel
  nested elapsed интервалы как независимые затраты. Параллельные elapsed суммы
  не равны wall time/CPU self-time одного кадра.
- Source path не доказывает, какая ветка исполнялась в конкретном macOS binary.
  Новый CPU profile нужен для привязки к реально исполняемым функциям.
- Dock рисует Launchpad. Нельзя заранее объявлять WindowServer единственным
  источником texture churn или интерпретировать BO timing двух PID, снятый в
  разных проходах, как одно одновременное измерение.

## Что собирает round 107

Драйвер/EFI остаются build58 без изменений; `zero_check=0`, PTE0. Сохранённые
координаты, текущее desktop окружение, 16 автоматических открытий папки:
4 warmup, 4 clean, 2 WS BO timing, 2 Dock BO timing, отдельно 2 WS CPU profiles и
2 Dock CPU profiles. Нет native allocation probes, новых Finder windows или
переключений optimization flags. Между проходами Esc/Esc, затем Terminal.

Clean означает **без BO instrumentation и sample**, но read-only polling counters
остаётся во всех capture. Transaction rate и gaps — software/display-pipe proxy,
**не измеренный panel FPS**. ~100ms samples timestamp-bracketed и non-atomic;
они не доказывают, что конкретный CREATE остановил конкретный кадр.

BO mode1 включается после начальных snapshots непосредственно перед click,
выключается после ожидания 2.5с до after snapshot. Есть задержка drain0.1с, но это
не формальный barrier для in-flight calls; границы приблизительны. Dropped,
consistent flags и raw counters сохраняются. При ошибках/drop нельзя безоговорочно
усреднять только success counts; report не выдаёт mean для этих BO rows.

Plugin `statsnow` — deferred request на следующем submit, проверяемый не чаще
200ms (`nvmtl_stats.h:88–124`). Report требует отдельные start/end для каждого PID,
все обязательные поля и отсутствие duplicate/regression. Отсутствующие данные
никогда не становятся «чистыми нулями». `rpipe/xlate/lowmiss=0` означает только
отсутствие compilation в этих наблюдаемых счётчиках и deferred boundaries, а не
универсальное отсутствие компиляции или точную границу click.

Решение о следующей оптимизации — только после этих hardware логов. Возможное
направление: устранить доказанный лишний fresh allocation в вызывающем слое с
сохранением ownership/retirement и zeroing, а не включать общий BO/texture pool.

## Source provenance (прочитано, не изменено)

StrixArc HEAD `3567988ee4153fd71f08f19addf6dc9a885155c5`, существующий dirty tree.
SHA256:

- `NVMTLDevice.m`: `43e73ce12756c497e87d264fe52343081a1ba040fd019d8688a063e90f9f552d`
- `NVMTLObjects.m`: `6355c72e504fb9f0afa8d4cd9356ca2382818d882af5d6cdd43867489194843e`
- `nvmtl_vk.c`: `d9cdb918e43f2553abc67c754f80c1f69eb25bd401ba7f664d0b4a844afa8960`
- `nvmtl_texpark.h`: `d58d4b9957375ce35ba9014e75e8f710713c37de3145c72f6dda6128ed635a78`
- `nvmtl_stats.h`: `74441178902fc8d832f24c63c627fe446066db1988561f32b20c65569722ae63`

Локальный Mesa HEAD `c98b63b17337d51e2ec8bfabaceb6c8e9624590d`, source только read-only:

- `radv_device_memory.c`: `8af3eac06923dbac7392a556ca4b8678b9e16f971a53d4023216edaa03fece84`
- `radv_amdgpu_bo.c`: `94b3b804927b06466497942fe6ed85bdb01d2ab1a4394a3d490c4b76fa410b17`
- `ac_darwin_drm.c`: `61425fae26647f4710977fb16e146f92d0406fe3a65d719f0faf9438305f3f50`

Это provenance прочитанного source, не заявление о побайтовом соответствии всех
этих source установленным macOS binaries. Никаких commits/push/GitLab действий.
