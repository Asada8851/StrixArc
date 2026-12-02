/* kiq_pm4.h: the KIQ packets mesboot sends, built apart so tests/test_kiq_pm4.c checks them on Linux.
 *
 * SET_RESOURCES as Linux's gfx11_kiq_set_resources writes it (gfx_v11_0.c; field positions from nvd.h): VMID mask 0,
 * unmap latency 0xa (~1 s), queue type 0 (KIQ); the queue mask; the cleaner shader's address in 256-byte units; no OAC,
 * no GDS heap. On GFX11 with MES (not unified MES) amdgpu_gfx_mes_enable_kcq sends it with the queue mask ~0 before the
 * kernel queues are mapped. mesboot never sent it, and the gfx CP read an unmapped VMID 0 address at the first IB of
 * every VMID it switched to (F1; round 78's exact mode: 6 of 6 VMID changes, 49 of 4855 same-VMID submissions). With
 * it (round 79) no fault at all: the CP took the cleaner shader's address it was never given. */
#ifndef KIQ_PM4_H
#define KIQ_PM4_H
#include <stdint.h>

#define KIQ_PKT3(op, n) (0xC0000000u | (((uint32_t)(n) & 0x3fff) << 16) | (((uint32_t)(op) & 0xff) << 8))
#define KIQ_SET_RESOURCES_DW 8

static inline void kiq_set_resources(uint32_t p[KIQ_SET_RESOURCES_DW], uint64_t queue_mask, uint64_t cleaner_mc)
{
    const uint64_t s = cleaner_mc >> 8;
    p[0] = KIQ_PKT3(0xA0, 6);                        /* PACKET3_SET_RESOURCES */
    p[1] = (0u << 0) | (0xau << 16) | (0u << 29);    /* VMID_MASK 0, UNMAP_LATENTY 0xa, QUEUE_TYPE 0 */
    p[2] = (uint32_t)queue_mask;
    p[3] = (uint32_t)(queue_mask >> 32);
    p[4] = (uint32_t)s;                              /* cleaner shader address >> 8, low */
    p[5] = (uint32_t)(s >> 32);                      /* and high */
    p[6] = 0;                                        /* OAC mask */
    p[7] = 0;                                        /* GDS heap base 0, size 0 */
}

/* s_endpgm (GFX11 SOPP, opcode 48): the whole stand-in cleaner shader */
#define KIQ_S_ENDPGM 0xBFB00000u

#endif
