/* test_kiq_pm4: mesboot's KIQ SET_RESOURCES (tools/phxctl/kiq_pm4.h) against Linux's gfx11_kiq_set_resources, dword by
 * dword, worked out by hand from nvd.h: header PACKET3(0xA0, 6), unmap latency 0xa at bit 16, the queue mask ~0, the
 * cleaner shader's MC address >> 8 split low/high, then two zeros. And s_endpgm's GFX11 encoding. */
#include <assert.h>
#include <stdio.h>
#include "../tools/phxctl/kiq_pm4.h"

int main(void)
{
    uint32_t p[KIQ_SET_RESOURCES_DW];
    kiq_set_resources(p, ~0ull, 0x80025b0000ull);   /* mesboot's page: VRAM MC 0x8000000000 + 0x25b0000 */
    const uint32_t want[8] = {0xC006A000u, 0x000A0000u, 0xffffffffu, 0xffffffffu, 0x80025b00u, 0x00000000u, 0, 0};
    for (int i = 0; i < 8; i++)
        assert(p[i] == want[i]);
    printf("PASS: SET_RESOURCES as gfx11_kiq_set_resources: header, latency, mask ~0, cleaner shader 0x80025b0000 >> 8\n");
    kiq_set_resources(p, 0x0000000c00000002ull, 0x123456789a00ull);
    assert(p[2] == 0x2 && p[3] == 0xc && p[4] == 0x3456789a && p[5] == 0x12);
    printf("PASS: mask and a 48-bit address split into their dwords\n");
    assert(KIQ_S_ENDPGM == (0xBF800000u | (48u << 16)));
    printf("PASS: s_endpgm = SOPP opcode 48\n");
    printf("test_kiq_pm4: all passed\n");
    return 0;
}
