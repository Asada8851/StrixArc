/* f1_scan.h: the two pure pieces of PhxBringup's F1c fault logging, kept apart so tests/test_f1_scan.c runs them on
 * Linux. No kernel calls; the includer provides uint32_t/uint64_t.
 *
 * f1_ib_calls: the INDIRECT_BUFFER packets inside an IB (RADV's first IB of a submission calls its preamble IB that
 * way), found by walking the PM4 packets from the start: type 3 and type 0 headers carry their length, type 2 is one
 * dword (type 1 does not exist on GFX11). A packet cut off by the end of the IB is not read past it.
 *
 * f1_match: is the 64-bit value v (any 4-byte-aligned place in memory) the faulting page in a form the CP keeps
 * addresses in? 0: a byte address (bits 47:12; upper 16 bits zero or the sign extension), 1: an address in 256-byte
 * units (the >> 8 the CP uses for ring, MQD and EOP bases), 2: the page number itself, 3: only near it (a byte
 * address in the same 16 MiB), -1: none of these. */
#ifndef PHX_F1_SCAN_H
#define PHX_F1_SCAN_H

static inline uint32_t f1_ib_calls(const uint32_t *d, uint32_t n, uint64_t *va, uint32_t *dw, uint32_t room)
{
    uint32_t k = 0;
    for (uint32_t i = 0; i < n && k < room;) {
        const uint32_t h = d[i], t = h >> 30;
        const uint32_t len = (t == 3 || t == 0) ? ((h >> 16) & 0x3fff) + 2 : 1;
        if (t == 3 && ((h >> 8) & 0xff) == 0x3f && len == 4 && i + 3 < n) {
            va[k] = ((uint64_t)(d[i + 2] & 0xffff) << 32) | (d[i + 1] & ~3u);
            dw[k] = d[i + 3] & 0xfffff;
            k++;
        }
        i += len;
    }
    return k;
}

static inline int f1_match(uint64_t v, uint64_t page)
{
    const uint64_t top = v >> 48, a = v & 0xffffffffffffull;
    const int canon = top == 0 || top == 0xffff;
    if (canon && (a >> 12) == page)
        return 0;
    if ((v >> 4) == page)
        return 1;
    if (v == page)
        return 2;
    if (canon && (a >> 24) == (page >> 12))
        return 3;
    return -1;
}

#endif
