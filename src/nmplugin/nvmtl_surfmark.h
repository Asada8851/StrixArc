// nvmtl_surfmark.h: WindowServer's composite marks on the AMD kexts (W4). nvmtl_ws_kernel_waits marks the surfaces a
// WindowServer command buffer renders as pending at commit and ready once the GPU has finished them, and PhxAccel's swap
// waits for the marks, so WindowServer no longer waits for each composite on its main thread (~1.8 ms of each frame
// while dragging windows, round 66). With NVK the marks went through the Vulkan driver's surface escape; RADV has none,
// so here they go to PhxBringup (build 52+) on a connection of the plugin's own, which passes them on to PhxAccel.
// Answers as PhxAccel does: 0 taken, 0x80000002 off - also while debug.phx_surfmark is 0 (the default at every boot), and
// when PhxBringup is not there or too old (no such selector: refused at its Hello gate), after which no more calls are made.
// Plain C over IOKit: tests/test_nvmtl_surfmark.c runs it on Linux against the bench's model of PhxBringup.
// Part of the single translation unit NVMTLDevice.m builds (included by nvmtl_vk.c).
#include <IOKit/IOKitLib.h>
#include <pthread.h>
#include <stdint.h>

#define NVSM_UC_TYPE 0x4E34384Eu   // PHXN_UC_TYPE
#define NVSM_SEL 22u               // PHXN_SEL_SURFMARK
#define NVSM_OFF 0x80000002u       // NVRM_SS_OFF
static struct { pthread_mutex_t lk; int state; io_connect_t conn; } g_sm = { PTHREAD_MUTEX_INITIALIZER, 0, 0 };

// state: 0 not tried yet, 1 open, -1 not there (no PhxBringup, no connection, or a build without the selector)
static uint32_t nvmtl_phx_surface_mark(uint32_t surfaceID, int pending) {
    if (g_sm.state == 0) {
        pthread_mutex_lock(&g_sm.lk);
        if (g_sm.state == 0) {
            io_service_t s = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("PhxBringup"));
            io_connect_t c = 0;
            const kern_return_t kr = s ? IOServiceOpen(s, mach_task_self(), NVSM_UC_TYPE, &c) : -1;
            if (s) IOObjectRelease(s);
            if (kr == 0) g_sm.conn = c;
            __atomic_store_n(&g_sm.state, kr == 0 ? 1 : -1, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&g_sm.lk);
    }
    if (__atomic_load_n(&g_sm.state, __ATOMIC_ACQUIRE) != 1) return NVSM_OFF;
    const uint64_t in[2] = { surfaceID, pending ? 1u : 0u };
    uint64_t out[1] = { NVSM_OFF }; uint32_t n = 1;
    const kern_return_t kr = IOConnectCallScalarMethod(g_sm.conn, NVSM_SEL, in, 2, out, &n);
    if (kr != 0) {
        // a kext without the selector: the marks stay off for this process (WindowServer waits for its composites)
        pthread_mutex_lock(&g_sm.lk);
        if (g_sm.state == 1) { __atomic_store_n(&g_sm.state, -1, __ATOMIC_RELEASE); IOServiceClose(g_sm.conn); g_sm.conn = 0; }
        pthread_mutex_unlock(&g_sm.lk);
        return NVSM_OFF;
    }
    return (uint32_t)out[0];
}
