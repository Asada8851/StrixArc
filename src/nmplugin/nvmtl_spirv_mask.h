// nvmtl_spirv_mask.h: which bindings of a stage's descriptor set a SPIR-V module declares, so that a draw's new set writes those
// and not all of them. Apart from the plugin so that tests/test_nvmtl_spirv_mask.c runs it on Linux, also on real shaders.
// Only the stage's own set counts. Sets 2 (the bindless texture heap, bound once per command buffer) and 3 ([[color(n)]]
// framebuffer fetch, bindings 192+n, bound by nvmtl_fetch_set) have bindings of their own: the heap's binding 0 is not the stage's
// buffer 0, and counting it put every textured draw on the slow descriptor path. Set 3's numbers fall outside the stage's bands,
// which answered "no mask" for 516 of WindowServer's 803 shaders: each new set wrote ~188 descriptors where the shader reads
// at most 7, costing 1.4-4.4 ms a frame (round 89), and buffer changes could not take the "only the table moved" way.
// The includer defines NVMTL_ADDRESS_BINDING, NVMTL_ADDRESS_BINDING_NUMBER, NVMTL_STEX_BINDING_NUMBER, NVMTL_NSTEX.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static int nvmtl_spirv_bmask(const void *p, size_t n, uint64_t out[4])
{
    const uint32_t *w = (const uint32_t *)p; size_t nw = n / 4;
    memset(out, 0, 4 * sizeof *out);
    if (!p || nw < 5 || w[0] != 0x07230203u) return 0;
    const uint32_t bound = w[3];
    uint8_t *other = bound && bound < (1u << 24) ? (uint8_t *)calloc(bound, 1) : NULL;
    if (!other) return 0;
    for (size_t i = 5; i < nw; ) {
        uint32_t wc = w[i] >> 16, op = w[i] & 0xffffu;
        if (!wc || i + wc > nw) { free(other); return 0; }
        if (op == 71 && wc == 4 && w[i + 2] == 34 && w[i + 3] >= 2 && w[i + 1] < bound) other[w[i + 1]] = 1;
        i += wc;
    }
    int ok = 1;
    for (size_t i = 5; i < nw; ) {
        uint32_t wc = w[i] >> 16, op = w[i] & 0xffffu;
        if (op == 71 && wc == 4 && w[i + 2] == 33 && !(w[i + 1] < bound && other[w[i + 1]])) {
            uint32_t b = w[i + 3];
            if (b == NVMTL_ADDRESS_BINDING_NUMBER) out[NVMTL_ADDRESS_BINDING >> 6] |= 1ull << (NVMTL_ADDRESS_BINDING & 63);
            else if (b < NVMTL_ADDRESS_BINDING) out[b >> 6] |= 1ull << (b & 63);
            else if (!(b >= NVMTL_STEX_BINDING_NUMBER && b < NVMTL_STEX_BINDING_NUMBER + NVMTL_NSTEX)) { ok = 0; break; }
        }
        i += wc;
    }
    free(other);
    return ok;
}
