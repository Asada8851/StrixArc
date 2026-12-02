#pragma once
#include <stdint.h>

// One native CREATE/FREE call. The clock hook is supplied by the kernel or a host test.
enum PhxBoStage { kBoPre, kBoFactory, kBoZero, kBoScan, kBoComplete, kBoRelease, kBoStages };
struct PhxBoPerfOp {
    int mode{0}, pid{0};                 // 0 off, 1 timing, 2 pre-zero audit, 3 dirty/reuse audit
    unsigned kind{3};                    // 0 ordinary VRAM, 1 ordinary GTT, 2 host import, 3 invalid/unknown
    uint64_t size{0}, lockTicks{0}, start{0}, last{0}, bodyTicks{0}, tailTicks{0};
    uint64_t stage[kBoStages]{};
    bool audited{false}, nonzero{false};
    uint64_t dirtyCaptured{0}, dirtyPages{0}, dirtyRejected{0}, identityErrors{0};
    uint64_t previousPages{0}, reusedPages{0}, reusedNonzero{0}, dirtySkipped{0};
    uint64_t zeroChecked{0}, zeroSkipped{0}, zeroFallback{0}, zeroLegacy{0}, zeroWrittenBytes{0};
    uint64_t zeroCheckTicks{0}, zeroWriteTicks{0};
    void edge(PhxBoStage s) {
        if (mode != 1) return;
        const uint64_t now = PHX_BO_PERF_NOW();
        stage[s] += now - last;
        last = now;
    }
    void audit(const void *p) {
        if (mode != 2 && mode != 3) return;
        // Read EVERY byte; no contents or addresses are recorded. The original bzero still follows.
        const volatile uint8_t *v = static_cast<const volatile uint8_t *>(p);
        uint8_t any = 0;
        for (uint64_t i = 0; i < size; i++) any |= v[i];
        audited = true;
        nonzero = any != 0;
    }
    void finish(uint64_t end) {
        if (mode == 1) { bodyTicks = end - start; tailTicks = end - last; }
    }
};
