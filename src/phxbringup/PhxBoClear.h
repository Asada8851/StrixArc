#pragma once
#include <stdint.h>

// Only newly allocated, private ordinary BO backing, before publication/mapping/submission.
// Volatile scalar loads: no vector/FPU state, no sampling, no allocator-zero assumption.
// Any unsupported alignment/length returns false, forcing the original full bzero.
static inline bool phxBoAllZero(const void *bytes, uint64_t size) {
    if (!bytes || (reinterpret_cast<uintptr_t>(bytes) & 7) || !size || (size & 7)) return false;
    const volatile uint64_t *p = static_cast<const volatile uint64_t *>(bytes);
    const uint64_t words = size / 8;
    uint64_t i = 0;
    for (; i + 4 <= words; i += 4)
        if (p[i] | p[i + 1] | p[i + 2] | p[i + 3]) return false;
    for (; i < words; i++) if (p[i]) return false;
    return true;
}
