// nvmtl_texpark.h: device textures WindowServer drops and creates again every frame, kept for the next one of the same
// shape (round 81). Round 80's profile of the compositor's main thread (window drag): newTextureWithDescriptor ~0.2 ms a
// frame, most of it two kernel calls (RADV's BO create and VA map) for memory that the texture dropped a moment before
// had just given back. A dropped device texture's image - VkImage, its memory, its view - is parked under the texture's
// creation key; newTextureWithDescriptor with the same key takes it instead of creating one. Its contents are undefined,
// as Metal promises for a new texture, and its layout starts undefined again (the heap textures' recycle does the same).
// The dropped texture's GPU work is queued ahead of anything the new one gets (one queue, in order); a pending async
// upload into it is finished first, as a destroy would.
// At most NVTP_SLOTS images and NVTP_MAX_BYTES, none parked longer than NVTP_MAX_AGE_NS; nvtp_drain gives everything back
// (an allocation that found no memory). Plain C: tests/test_nvmtl_texpark.c.
// OFF unless NVMTL_TEX_RECYCLE=1 (round 82). Round 81 measured it on: only 810 of 4096 new textures found an image of
// their exact shape (WindowServer asks for a new size nearly every time - windows, layers, Mission Control's scaling),
// 2385 parked images went unused. The kernel's BO create also read slower (Mission Control: 53 ms against 17 ms in 5 s),
// but runs of one plugin differ by as much (round 82). Reusing memory across shapes would need suballocation, not this.
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define NVTP_SLOTS 24
#define NVTP_MAX_BYTES (192ull << 20)
#define NVTP_MAX_AGE_NS (10ull * 1000000000ull)
#ifndef NVTP_DESTROY
#define NVTP_DESTROY(i) nvmtl_vk_image_destroy(i)
#endif
#ifndef NVTP_BARRIER
#define NVTP_BARRIER(i) nvmtl_vk_image_upload_barrier(i)
#endif

typedef struct { nvk_image img; uint32_t key[12]; uint64_t at; } nvtp_slot;
static struct {
    pthread_mutex_t lk;
    nvtp_slot s[NVTP_SLOTS];   // oldest first
    uint32_t n;
    uint64_t bytes;
    _Atomic uint64_t made, reused, parked, aged, evicted, drained;
} g_tp = { .lk = PTHREAD_MUTEX_INITIALIZER };

static int nvtp_on(void) {
    static _Atomic int on = -1;
    int v = atomic_load(&on);
    if (v < 0) { const char *e = getenv("NVMTL_TEX_RECYCLE"); v = e && *e == '1'; atomic_store(&on, v); }
    return v;
}
// under the lock: the slots parked longer than the age limit move to `out` (destroyed by the caller, outside the lock)
static uint32_t nvtp_age_locked(uint64_t now, nvk_image *out) {
    uint32_t k = 0, keep = 0;
    for (uint32_t i = 0; i < g_tp.n; i++) {
        if (now - g_tp.s[i].at > NVTP_MAX_AGE_NS) { out[k++] = g_tp.s[i].img; g_tp.bytes -= g_tp.s[i].img.alloc; }
        else g_tp.s[keep++] = g_tp.s[i];
    }
    g_tp.n = keep;
    return k;
}
static void nvtp_destroy_all(nvk_image *v, uint32_t k) { for (uint32_t i = 0; i < k; i++) NVTP_DESTROY(&v[i]); }

// 0 and the parked image in *out (layout undefined) when one was made with this key; -1 otherwise
static int nvtp_take(const uint32_t key[12], uint64_t now, nvk_image *out) {
    nvk_image gone[NVTP_SLOTS]; uint32_t ng; int got = -1;
    pthread_mutex_lock(&g_tp.lk);
    ng = nvtp_age_locked(now, gone);
    for (uint32_t i = g_tp.n; i-- > 0; ) {   // the newest first: the one most likely still in the caches
        if (memcmp(g_tp.s[i].key, key, sizeof g_tp.s[i].key)) continue;
        *out = g_tp.s[i].img; g_tp.bytes -= out->alloc;
        memmove(&g_tp.s[i], &g_tp.s[i + 1], (size_t)(g_tp.n - i - 1) * sizeof g_tp.s[0]); g_tp.n--;
        out->layout = 0; got = 0; break;
    }
    pthread_mutex_unlock(&g_tp.lk);
    atomic_fetch_add(&g_tp.aged, ng); nvtp_destroy_all(gone, ng);
    atomic_fetch_add(got ? &g_tp.made : &g_tp.reused, 1);
    return got;
}
// the texture's image goes to the park (and *img is cleared), or - too big, or off - stays for the caller to destroy
static void nvtp_put(nvk_image *img, const uint32_t key[12], uint64_t now) {
    if (!img->img || img->placed || !nvtp_on() || img->alloc > NVTP_MAX_BYTES) return;
    NVTP_BARRIER(img);
    nvk_image gone[NVTP_SLOTS + 1]; uint32_t ng, ne = 0;
    pthread_mutex_lock(&g_tp.lk);
    ng = nvtp_age_locked(now, gone);
    while (g_tp.n && (g_tp.n == NVTP_SLOTS || g_tp.bytes + img->alloc > NVTP_MAX_BYTES)) {   // the oldest make room
        gone[ng + ne++] = g_tp.s[0].img; g_tp.bytes -= g_tp.s[0].img.alloc;
        memmove(&g_tp.s[0], &g_tp.s[1], (size_t)(g_tp.n - 1) * sizeof g_tp.s[0]); g_tp.n--;
    }
    nvtp_slot *s = &g_tp.s[g_tp.n++];
    s->img = *img; memcpy(s->key, key, sizeof s->key); s->at = now; g_tp.bytes += img->alloc;
    pthread_mutex_unlock(&g_tp.lk);
    memset(img, 0, sizeof *img);
    atomic_fetch_add(&g_tp.parked, 1); atomic_fetch_add(&g_tp.aged, ng); atomic_fetch_add(&g_tp.evicted, ne);
    nvtp_destroy_all(gone, ng + ne);
}
// everything parked back to the driver; the bytes given back
static uint64_t nvtp_drain(void) {
    nvk_image gone[NVTP_SLOTS]; uint32_t ng = 0; uint64_t b;
    pthread_mutex_lock(&g_tp.lk);
    for (uint32_t i = 0; i < g_tp.n; i++) gone[ng++] = g_tp.s[i].img;
    b = g_tp.bytes; g_tp.n = 0; g_tp.bytes = 0;
    pthread_mutex_unlock(&g_tp.lk);
    if (ng) atomic_fetch_add(&g_tp.drained, ng);
    nvtp_destroy_all(gone, ng);
    return b;
}
