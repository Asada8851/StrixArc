/* test_nvmtl_dset_probe: nvmtl_dset_probe.h's answers: never seen, seen in another command buffer, seen in this one on another
 * table page, on the same page; a slot taken over by another hash forgets the first. */
#include <assert.h>
#include <stdio.h>
#include "../src/nmplugin/nvmtl_dset_probe.h"

int main(void) {
    int pa = 0, pb = 0;
    assert(nvdp_look(77, 1, &pa) == 0);
    assert(nvdp_look(77, 1, &pa) == (NVDP_SEEN_ANY | NVDP_SEEN_CB | NVDP_SEEN_CB_PAGE));
    assert(nvdp_look(77, 1, &pb) == (NVDP_SEEN_ANY | NVDP_SEEN_CB));
    assert(nvdp_look(77, 2, &pb) == NVDP_SEEN_ANY);
    assert(nvdp_look(77, 2, &pb) == (NVDP_SEEN_ANY | NVDP_SEEN_CB | NVDP_SEEN_CB_PAGE));
    printf("PASS: never, another command buffer, this one on another page, on the same page\n");
    assert(nvdp_look(77 + NVDP_SLOTS, 2, &pb) == 0);
    assert(nvdp_look(77, 2, &pb) == 0);
    printf("PASS: a slot taken over forgets the hash before\n");
    assert(nvdp_look(0, 3, &pa) == 0 && nvdp_look(0, 3, &pa) != 0);
    printf("PASS: hash 0 is not taken for an empty slot\n");
    assert(nvdp_mix(nvdp_mix(7, 5), 6) != nvdp_mix(nvdp_mix(7, 6), 5));
    printf("PASS: the order of what is mixed counts\n");
    printf("test_nvmtl_dset_probe: all passed\n");
    return 0;
}
