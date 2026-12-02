// nvmtl_dset_probe.h: W6's measure (round 89), before any code that reuses descriptor sets. Round 82's cache found 1% of the
// sets again because its key held the buffer offsets, which change at every draw. This asks the question that decides W6:
// keyed only on what a set would still hold if buffer offsets were dynamic (its textures, samplers, buffer handles), how many
// new sets were seen before - in this command buffer on the same address table page, in this command buffer on any page (a
// page lasts 256 tables, so a cache may need longer pages), in any command buffer (a cache would need sets that outlive
// theirs)? Nothing is reused here: only counted. One thread at a time, under its lock. Plain C: tests/test_nvmtl_dset_probe.c.
#include <pthread.h>
#include <stdint.h>

#define NVDP_SLOTS 4096u   // ~1000 new sets a frame at most (rounds 84-88): several frames' worth
enum { NVDP_SEEN_CB = 1, NVDP_SEEN_CB_PAGE = 2, NVDP_SEEN_ANY = 4 };

typedef struct { uint64_t hash, gen; const void *page; } nvdp_slot;
static struct { pthread_mutex_t lk; nvdp_slot s[NVDP_SLOTS]; } g_dp = { .lk = PTHREAD_MUTEX_INITIALIZER };

static inline uint64_t nvdp_mix(uint64_t h, uint64_t v) {
    h ^= v; h *= 0x100000001b3ull; h ^= h >> 29;
    return h;
}
// the set with this hash, wanted by command buffer gen on this table page: was it seen before? (NVDP_SEEN_*; 0: never)
static unsigned nvdp_look(uint64_t hash, uint64_t gen, const void *page) {
    if (!hash) hash = 1;   // 0 marks an empty slot
    unsigned r = 0;
    pthread_mutex_lock(&g_dp.lk);
    nvdp_slot *e = &g_dp.s[hash % NVDP_SLOTS];
    if (e->hash == hash) {
        r = NVDP_SEEN_ANY;
        if (e->gen == gen) { r |= NVDP_SEEN_CB; if (e->page == page) r |= NVDP_SEEN_CB_PAGE; }
    }
    e->hash = hash; e->gen = gen; e->page = page;
    pthread_mutex_unlock(&g_dp.lk);
    return r;
}
