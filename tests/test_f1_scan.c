/* test_f1_scan: PhxBringup's F1c helpers (src/phxbringup/f1_scan.h) on Linux. The IB walk on round 77's real first
 * WindowServer IB (it calls RADV's 240-dword preamble IB at 0x800100015000), on packets of every type, on a call cut
 * off by the IB's end and with no room left; the match of a 64-bit value against round 77's faulting page in each form
 * the CP keeps addresses in, near it, and not at all. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "../src/phxbringup/f1_scan.h"

int main(void)
{
    /* round 77, submission 1, IB 0 (decoded by tools/bench/decode_fault_dump.py): the call, then other packets */
    const uint32_t ib0[] = {0xc0023f00, 0x00015000, 0xffff8001, 0x000000f0,
                            0xc0064900, 0x80000528, 0, 0, 0, 0, 0, 0,
                            0xc0047900, 0x00000444, 0x12355123, 0x0001544d, 0x80000260, 0x0002000b,
                            0xc0004600, 0x00000019, 0xc0021000, 0, 0, 0};
    uint64_t va[4];
    uint32_t dw[4];
    assert(f1_ib_calls(ib0, sizeof ib0 / 4, va, dw, 4) == 1 && va[0] == 0x800100015000ull && dw[0] == 240);
    printf("PASS: round 77's first IB: calls 0x800100015000, 240 dw\n");

    /* a NOP whose body looks like a call is skipped as a whole; type 2 and type 0 packets; two calls */
    const uint32_t mix[] = {0xc0031000, 0xc0023f00, 0x1000, 0x8001, 0x10,   /* NOP, 4 body dwords that are not a packet */
                            0x80000000,                                     /* type 2 filler */
                            0x00010000 | 0x100, 0x11, 0x22,                 /* type 0, two registers */
                            0xc0023f00, 0x00002000, 0x00008001, 0x00000020,
                            0xc0023f02, 0x00003004, 0x00000000, 0x00800010}; /* shader-type bit, VALID bit in control */
    assert(f1_ib_calls(mix, sizeof mix / 4, va, dw, 4) == 2);
    assert(va[0] == 0x800100002000ull && dw[0] == 0x20 && va[1] == 0x3004 && dw[1] == 0x10);
    assert(f1_ib_calls(mix, sizeof mix / 4, va, dw, 1) == 1 && va[0] == 0x800100002000ull);
    printf("PASS: packet walk: bodies skipped, type 0/2 lengths, two calls, room respected\n");

    /* a call cut off by the end of the IB is not read */
    assert(f1_ib_calls(ib0, 3, va, dw, 4) == 0 && f1_ib_calls(ib0, 0, va, dw, 4) == 0);
    printf("PASS: a call cut off by the IB's end: none\n");

    const uint64_t page = 0x12b0a5788ull;   /* round 77: va 0x12b0a5788000 */
    assert(f1_match(0x12b0a5788000ull, page) == 0 && f1_match(0x12b0a5788ffcull, page) == 0);
    assert(f1_match(0xffff12b0a5788000ull, page) == 0);           /* sign-extended form */
    assert(f1_match(0x12b0a57880ull, page) == 1 && f1_match(0x12b0a5788full, page) == 1);   /* >> 8 */
    assert(f1_match(0x12b0a5788ull, page) == 1 || f1_match(0x12b0a5788ull, page) == 2);
    assert(f1_match(0x12b0a5000000ull, page) == 3 && f1_match(0x12b0a5ffffffull, page) == 3);
    assert(f1_match(0x12b0a6000000ull, page) == -1 && f1_match(0x0, page) == -1 && f1_match(0x5512b0a5788000ull, page) == -1);
    /* a small page number: the page-number form is told apart from the >>8 form */
    assert(f1_match(0x1234ull, 0x1234) == 2 && f1_match(0x12340ull, 0x1234) == 1 && f1_match(0x1234000ull, 0x1234) == 0);
    printf("PASS: value match: address, sign-extended, >>8, page number, near, none\n");
    printf("test_f1_scan: all passed\n");
    return 0;
}
