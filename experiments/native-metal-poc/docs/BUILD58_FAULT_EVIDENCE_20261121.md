# Доказательная база: VM-фольты на сборке 58 (2026-11-21)

Копии: `evidence/build58-faults-20261121/` (sha256 совпадают с `/home/asada/native_strix/out4/`).
Источники: `20261121-020758-bozero105/`, `20261121-021558-wsperf/`.

## Обе сессии
- `"phx-build" = 58` в state.txt (bozero105, L73; wsperf — аналогичная строка).
- В boot-args присутствует `phxdebug=1`.

## bozero105
- `gpu-faults.txt` L1: 403 VM-фольта с момента загрузки; статус сейчас `0x00000000`.
- Последние 16 записей — все `CPG (cid 6) read VMID 0, permission 0x3 mapping 1 walker 1`,
  page/va `0x92b08d5ca(000)`; все `at wait`.
- Во всех 105 submit-строках — 0 compute-сабмитов (только gfx, WindowServer).
- `compute rptr(wb) 0x0 / wptr 0x8` в каждой записи (константа).
- `gfx rptr(wb)` продвигается 0x1a8 → 0x418 при wptr 0xbc18.
- `GRBM_STATUS 0xa800302c` и `CP_GFX_ERROR 0x00000010` постоянны во всех снимках.
- `state.txt` L176: `debug.phxvm_fault_sync: 0` — exact mode выключен.

## wsperf
- `gpu-faults.txt` L1: 9944 VM-фольта; одна и та же сигнатура/VA (CPG cid 6, 0x92b08d5ca).
- 0 compute-сабмитов.
- L7: exact mode (`debug.phxvm_fault_sync`): 4883 gfx-сабмитов дожидано, 75 с фольтом,
  0 «не сделано за 20 мс». Счётчик «75 с фольтом» читает залаченный ГЛОБАЛЬНЫЙ статус
  после завершения (L1332), а faultPoll мог уже сбросить его (L1312-1315) — ненадёжен
  в обе стороны; «faulted but done» не доказывает, что работа выполнилась успешно
  несмотря на фольт.
- state.txt: `phxscanout_verify 1`, copies 14869, mismatch 0, busy 0,
  `gpuwait_us 288844`, `gpulate 2`.

## phxboot.log (bozero105)
- На каждый boot-блок ровно одна `adopt queue -> kr 0x0` и одна `adopt gfx queue -> kr 0x0`.
- `kiq: SET_RESOURCES ... NOT DONE in 500 ms, rptr 11 of 11`, а позже в том же блоке
  `KIQ SET_RESOURCES: this boot got through` → первый опрос не успел, операция завершилась позднее.

## dmesg.txt (bozero105)
- 14-строчный фрагмент; строки IOLog про adopt очередей в нём нет.
- Отсутствие — артефакт захвата, а не свидетельство другой kext.

## Ограничения (обязательно)
- Exact-mode «done» означает лишь, что под gpuLock наблюдалось fence(q) >= seq для
  этого seq (L1992-1998, 1951-2030); с оговорками: fence может быть CPU-seeded при
  adoptQueue, а слово fence — алиасироваться между очередями.
- Вердикт «20 мс» — это собственный poll-ожидание драйвера, а не завершение аппаратной работы.
- «0 not done» означает отсутствие наблюдаемого таймаута ожидания, а не успешное выполнение работы.
- Счётчик фольт накопительный; постоянный VA указывает на одно устойчивое unmapped CPG-чтение,
  а не на фольты на каждую единицу работы.
- Compute/native-сабмитов не было, поэтому ничего здесь не тестирует native compute-путь.
- Логи — наблюдение; G3 остаётся NO-GO.
- G3-07/G3-08 не продвинуты.
