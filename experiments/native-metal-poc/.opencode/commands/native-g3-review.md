---
description: Независимая проверка требований G3 без аппаратного запуска и без изменения кода
agent: native-lead
subagent: false
---
Perform a READ-ONLY G3 evidence review for the current StrixArc Native Metal compute experiment. Read `docs/G3_EVIDENCE_MATRIX.md`, `docs/TRANSPORT_CONTRACT.md`, `docs/FIRST_READBACK_GATE.md`, `docs/INTERIM_RESULTS.md`, and current source where available. Ask @native-abi to red-team the proposed evidence and contradictions with historical build 58 source.

For each gate return `PASS (with exact observed evidence)`, `FAIL (contradicted by evidence)`, or `UNKNOWN (not established)`. A modeled/synthetic observation MUST NOT satisfy a real hardware, IOKit or lifetime gate. A nominal build number MUST NOT identify the loaded binary. Also examine whether work that timed out can still access retained memory during client close and service stop.

Output a concise source-grounded decision and the NEXT smallest host-only test. Until all gates are substantiated and the developer separately authorizes a physical run, verdict must be `NO-GO for live dispatch`. No files edited; no GPU/kext/firmware/EFI/mesboot operations.
