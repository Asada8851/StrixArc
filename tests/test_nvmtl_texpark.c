/* test_nvmtl_texpark: the texture recycle park (src/nmplugin/nvmtl_texpark.h) on Linux with a stand-in image: a dropped
 * image comes back for the same key only, newest first, its layout undefined again; a pending upload is finished before
 * parking; a placed image, one past the byte cap, or any with NVMTL_NO_TEX_RECYCLE=1 is not parked; the slot and byte
 * caps evict the oldest; an image parked past the age limit is destroyed; drain gives everything back. */
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct { void *img; size_t alloc; uint32_t layout; int placed; int barriered; } nvk_image;
static int g_destroyed, g_barriers;
static void fake_destroy(nvk_image *i) { if (i->img) { g_destroyed++; free(i->img); } memset(i, 0, sizeof *i); }
#define NVTP_DESTROY(i) fake_destroy(i)
#define NVTP_BARRIER(i) ((i)->barriered = 1, g_barriers++)
#include "../src/nmplugin/nvmtl_texpark.h"

static const uint64_t S = 1000000000ull;
static nvk_image mk(size_t bytes) { nvk_image i = { malloc(1), bytes, 7, 0, 0 }; return i; }
static void key(uint32_t k[12], uint32_t w, uint32_t h) { uint32_t t[12] = { 2, w, h, 37, 4, 0, 1, 0, 2, 1, 0, 0 }; memcpy(k, t, sizeof t); }

int main(void)
{
    setenv("NVMTL_TEX_RECYCLE", "1", 1);   /* off by default since round 82 */
    uint32_t ka[12], kb[12]; key(ka, 3072, 1920); key(kb, 512, 512);
    nvk_image a = mk(24u << 20), b = mk(1u << 20), c = mk(24u << 20), out;
    void *pa = a.img, *pc = c.img;
    nvtp_put(&a, ka, 1 * S); nvtp_put(&b, kb, 1 * S); nvtp_put(&c, ka, 2 * S);
    assert(!a.img && !b.img && !c.img && g_tp.n == 3 && g_barriers == 3);
    assert(nvtp_take(kb, 3 * S, &out) == 0 && out.alloc == (1u << 20) && out.layout == 0 && out.barriered); fake_destroy(&out);
    assert(nvtp_take(ka, 3 * S, &out) == 0 && out.img == pc); fake_destroy(&out);   /* the newest of that key */
    assert(nvtp_take(ka, 3 * S, &out) == 0 && out.img == pa); fake_destroy(&out);
    { uint32_t kc[12]; key(kc, 3072, 1919); assert(nvtp_take(kc, 3 * S, &out) == -1); }
    assert(g_tp.n == 0 && g_tp.bytes == 0 && atomic_load(&g_tp.reused) == 3 && atomic_load(&g_tp.made) == 1);
    printf("PASS: same key only, newest first, layout undefined again, upload finished before parking\n");

    g_destroyed = 0;
    nvk_image p = mk(1 << 20); p.placed = 1; nvtp_put(&p, ka, 4 * S); assert(p.img && g_tp.n == 0); fake_destroy(&p);
    nvk_image big = mk((size_t)NVTP_MAX_BYTES + 1); nvtp_put(&big, ka, 4 * S); assert(big.img && g_tp.n == 0); fake_destroy(&big);
    printf("PASS: a placed image and one past the byte cap stay with the caller\n");

    g_destroyed = 0;
    for (uint32_t i = 0; i < NVTP_SLOTS + 3; i++) { nvk_image x = mk(1 << 20); uint32_t k[12]; key(k, 100 + i, 100); nvtp_put(&x, k, 5 * S); }
    assert(g_tp.n == NVTP_SLOTS && g_destroyed == 3 && atomic_load(&g_tp.evicted) == 3);
    { uint32_t k[12]; key(k, 100, 100); assert(nvtp_take(k, 5 * S, &out) == -1); key(k, 103, 100); assert(nvtp_take(k, 5 * S, &out) == 0); fake_destroy(&out); }
    printf("PASS: %u slots: the oldest go first\n", NVTP_SLOTS);

    assert(nvtp_drain() > 0 && g_tp.n == 0 && g_tp.bytes == 0);
    g_destroyed = 0;
    for (int i = 0; i < 9; i++) { nvk_image x = mk(24u << 20); uint32_t k[12]; key(k, 200 + i, 100); nvtp_put(&x, k, 6 * S); }
    assert(g_tp.bytes <= NVTP_MAX_BYTES && g_tp.n == 8 && g_destroyed == 1);
    printf("PASS: %llu MB cap: the oldest go first\n", NVTP_MAX_BYTES >> 20);

    g_destroyed = 0;
    { nvk_image y = mk(1 << 20); uint32_t k[12]; key(k, 999, 1); nvtp_put(&y, k, 20 * S); }   /* the 6 s ones are past 10 s */
    assert(g_tp.n == 1 && g_destroyed == 8 && g_tp.bytes == (1u << 20));
    printf("PASS: parked past %llu s: destroyed at the next put or take\n", NVTP_MAX_AGE_NS / S);

    assert(nvtp_drain() == (1u << 20) && g_tp.n == 0);
    printf("PASS: drain gives everything back\n");
    printf("test_nvmtl_texpark: all passed\n");
    return 0;
}
