# Реестр идентичности PhxBringup.kext (2026-11-21)

## Метод
Только чтение на хосте: sha256 локальных файлов и вербатим-копии дампа `ioreg`,
снятого на живой машине (`/home/asada/native_strix/out3/`). Без GPU, без sudo,
без сети, без сборки, без модификаций EFI-раздела.

## Живое свидетельство
- `evidence/kext-identity-20261121/ioreg.txt` (вербатим `out3/ioreg.txt`):
  `phx-build = 58`, `IOMatchedAtBoot = Yes`, `phx-chip = strix-point`,
  `IOClass`/`CFBundleIdentifier` = `org.drip.PhxBringup`.
- `evidence/kext-identity-20261121/sha256-efi.txt` (вербатим `out3/sha.txt`):
  SHA256 `/Volumes/EFI/OC/Kexts/PhxBringup.kext/Contents/MacOS/PhxBringup` =
  `04cacc569e1aad8fa385f5240f0981061e51981d09ad483ba25da12462962897`.
- Локально проверено: файл `/home/asada/git/nullarc/EFI-Kexts/PhxBringup.kext/Contents/MacOS/PhxBringup`
  имеет тот же sha256 `04cacc…` (nullarc — плоское дерево, не git-репозиторий).

## Цепочка идентичности (hash → дерево → манифест → исходники → аудит)
1. Хеш загруженного образа: `04cacc…` (см. выше).
2. Совпадает с бинарём в дереве `nullarc/EFI-Kexts/…PhxBringup`.
3. Тот же хеш перечислен в `nullarc/ROUND106_SHA256SUMS` вместе с
   `BUILD=1a62e878…`; файл `BUILD` содержит `58`.
4. Исходники раунда 106: `nullarc/source106/PhxBringup.cpp`
   sha256 `034f505ed54f07fbe09fc8d7638e997b1a9e993028bab00d93d7ea622a08c5a0`
   (строка 61: `PHX_KEXT_BUILD 58u`); `nullarc/source106/PhxNativeABI.h`
   sha256 `c2f25e823c8b6654b6842ae5a2e47b842f905a11c06ea7a2ab69796b53919e1e`.
5. Оба хеша совпадают с аудированным деревом `/home/asada/git/StrixArc`
   (идентичные байты исходников).
6. `nullarc/ROUND107_SOURCE_NOTES.txt`: хеш базового kext остаётся `04cacc…`
   — изменений образа нет.
7. Константа в бинаре читается машиночитаемо: `scripts/kext_identity.py`
   выдаёт `PHX_KEXT_BUILD=58` для `04cacc…` (поиск `phx-build` в `__cstring`,
   RIP-relative LEA в `__text`, `mov $imm32,%edx` следом).

## Оговорки
- Воспроизводимой сборки нет: связь «исходники ↔ бинарь» опирается на манифест
  ROUND106, mtime и константу 58 в `__text` — это не доказательство сборки.
- Идентичность загруженного образа опирается на путь boot-injection OpenCore и
  `IOMatchedAtBoot=Yes`: хеш in-memory образа независимо не измерлся,
  `LC_UUID` живого модуля с бинарём не сопоставлялся. Сравнимое значение:
  бинарь `04cacc…` имеет LC_UUID `826DC33D107E303F823D9C2305ED2FD7`; в живом
  дампе `ioreg` LC_UUID отсутствует, поэтому будущая live-проверка должна
  сопоставить именно этот UUID (только чтение, без доказательства по железу).
- Локальные сборки (таблица ниже) — НЕ загруженный образ; не путать.

## Локальные незагруженные артефакты
| Артефакт | build | sha256 (префикс) |
|---|---|---|
| EFI-копии (2 шт.) | 32 | `6fa1f2f8…`, `58fa171d…` |
| release-0.2.5 | 44 | `26fa9040…` |
| kext-48..53 (группа) | 48–53 | `9d7e9474`, `3ac27ab3`, `efff95b5` ×2, `2b690b7c`, `85f523a4`, `4ff2654a` ×4 |
| `StrixArc/build/r95/…PhxBringup` | 53 | `4ff2654a…` (UUID `32E3…`) |

## Что это закрывает
- Ничего относительно fault/reset/completion-семантики не закрывает;
  G3 остаётся **NO-GO**.
- G3-01 допустимо помечать как **PARTIAL**: провенанс бинаря установлен
  (hash→дерево→манифест→исходники→аудит), хеш runtime-образа независимо
  не измерен.
