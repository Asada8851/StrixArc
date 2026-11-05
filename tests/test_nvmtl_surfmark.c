/* test_nvmtl_surfmark: the plugin's composite marks over PhxBringup (src/nmplugin/nvmtl_surfmark.h) on Linux, against
 * tools/bench/phxmock.c's model of the kext's selector: a probe and pending/ready marks reach the kext with their
 * surface and state, without a Hello; PhxAccel's answer comes back as it is (taken, or off); a kext without the
 * selector turns the marks off for good after one refused call (run with PHXMOCK_KEXT45=1 for that case); with
 * debug.phx_surfmark off the probe and pending marks are answered "off" and stop there, ready marks still pass. */
#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "../src/nmplugin/nvmtl_surfmark.h"
extern unsigned phxmock_surfmarks, phxmock_surfmark_last_id, phxmock_surfmark_last_pending;
#include "PhxNativeABI.h"
_Static_assert(NVSM_SEL == PHXN_SEL_SURFMARK && NVSM_UC_TYPE == PHXN_UC_TYPE, "the plugin's copy of the selector and client type");

int main(void) {
    if (getenv("PHXMOCK_KEXT45")) {
        assert(nvmtl_phx_surface_mark(0, 0) == NVSM_OFF && g_sm.state == -1);
        assert(nvmtl_phx_surface_mark(42, 1) == NVSM_OFF && phxmock_surfmarks == 0);   /* no more calls */
        printf("PASS: a build without the selector: marks off after one refused call, WindowServer keeps its own wait\n");
        return 0;
    }
    assert(nvmtl_phx_surface_mark(0, 0) == 0 && g_sm.state == 1 && phxmock_surfmarks == 1 && phxmock_surfmark_last_id == 0);
    printf("PASS: the probe reaches the kext without a Hello and is taken\n");
    assert(nvmtl_phx_surface_mark(0x1234abcd, 1) == 0 && phxmock_surfmark_last_id == 0x1234abcd && phxmock_surfmark_last_pending == 1);
    assert(nvmtl_phx_surface_mark(0x1234abcd, 7) == 0 && phxmock_surfmark_last_pending == 1);   /* any non-zero is pending */
    assert(nvmtl_phx_surface_mark(0x1234abcd, 0) == 0 && phxmock_surfmark_last_pending == 0 && phxmock_surfmarks == 4);
    printf("PASS: pending and ready marks carry their surface and state\n");
    setenv("PHXMOCK_SURFMARK", "0x80000002", 1);
    assert(nvmtl_phx_surface_mark(0, 0) == NVSM_OFF && g_sm.state == 1);   /* PhxAccel switched off: asked again later */
    unsetenv("PHXMOCK_SURFMARK");
    assert(nvmtl_phx_surface_mark(0, 0) == 0);
    printf("PASS: PhxAccel's 'off' comes back as it is, and the connection stays for when it is on again\n");
    setenv("PHXMOCK_SURFMARK_SWITCH", "0", 1);
    const unsigned before = phxmock_surfmarks;
    assert(nvmtl_phx_surface_mark(0, 0) == NVSM_OFF && g_sm.state == 1 && phxmock_surfmarks == before);
    assert(nvmtl_phx_surface_mark(0x77, 1) == NVSM_OFF && phxmock_surfmarks == before);
    printf("PASS: debug.phx_surfmark off: the probe and a pending mark are answered off, nothing reaches PhxAccel\n");
    assert(nvmtl_phx_surface_mark(0x77, 0) == 0 && phxmock_surfmarks == before + 1 && phxmock_surfmark_last_pending == 0);
    printf("PASS: ...a ready mark still passes (a composite in flight when it went off)\n");
    unsetenv("PHXMOCK_SURFMARK_SWITCH");
    assert(nvmtl_phx_surface_mark(0, 0) == 0 && g_sm.state == 1);
    printf("PASS: on again: the same connection answers\n");
    printf("test_nvmtl_surfmark: all passed\n");
    return 0;
}
