#pragma once
#include <stdint.h>

// Private identities of ONE confirmed dirty BO, never page references or exposed addresses.
struct PhxBoDirtyState {
    static constexpr unsigned kPages = 4096, kSlots = 8192;
    static constexpr uint64_t kMaxBytes = uint64_t(kPages) * 4096;
    uint64_t page[kSlots];
    unsigned count;
    int pid;
    bool valid;
    void reset(int caller) {
        for (unsigned i = 0; i < kSlots; i++) page[i] = 0;
        count = 0; pid = caller; valid = false;
    }
    bool insert(uint64_t phys) {
        if (count >= kPages) return false;
        const uint64_t key = (phys >> 12) + 1;
        unsigned i = static_cast<unsigned>((key * 11400714819323198485ull) & (kSlots - 1));
        for (unsigned n = 0; n < kSlots; n++, i = (i + 1) & (kSlots - 1)) {
            if (page[i] == key) return false; // duplicate page is not independent reuse evidence
            if (!page[i]) { page[i] = key; count++; return true; }
        }
        return false;
    }
    bool contains(uint64_t phys) const {
        const uint64_t key = (phys >> 12) + 1;
        unsigned i = static_cast<unsigned>((key * 11400714819323198485ull) & (kSlots - 1));
        for (unsigned n = 0; n < kSlots; n++, i = (i + 1) & (kSlots - 1)) {
            if (!page[i]) return false;
            if (page[i] == key) return true;
        }
        return false;
    }
};
