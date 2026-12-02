#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include "PhxNativeABI.h"

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

int main(void) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    io_connect_t c = IO_OBJECT_NULL;
    io_service_t s = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("PhxBringup"));
    if (!s) { puts("FAIL no PhxBringup"); return 1; }
    kern_return_t r = IOServiceOpen(s, mach_task_self(), PHXN_UC_TYPE, &c);
    IOObjectRelease(s);
    if (r) { printf("FAIL open kr=0x%x\n", r); return 1; }
    uint64_t hi[2] = {PHXN_ABI_VERSION, PHXN_HELLO_F_MINOR}, ho[4] = {0};
    uint32_t hn = 4;
    r = IOConnectCallScalarMethod(c, PHXN_SEL_HELLO, hi, 2, ho, &hn);
    if (r || hn != 4 || (ho[0] & 0xffff) != PHXN_ABI_VERSION || ho[1] < 53) {
        printf("FAIL hello kr=0x%x count=%u abi=%llu build=%llu\n",r,hn,(unsigned long long)ho[0],(unsigned long long)ho[1]);
        IOServiceClose(c); return 1;
    }
    printf("boalloc100 abi=%llu build=%llu initial_vmid=%llu; separate client; no GPU submissions or CPU BO mapping\n",
           (unsigned long long)ho[0],(unsigned long long)ho[1],(unsigned long long)ho[3]);
    puts("Timings include IOKit transport. MAP may bind a GPUVM context and flush TLB; first sample includes cold page tables.");
    const uint64_t sizes[] = {16384, 262144, 1048576, 4194304, 9437184, 16777216};
    for (unsigned domain = 0; domain < 2; domain++) {
        for (unsigned j = 0; j < sizeof(sizes)/sizeof(sizes[0]); j++) {
            for (unsigned i = 0; i < 8; i++) {
                struct phxn_gem_create_in in = {sizes[j], 4096, domain ? PHX_AMDGPU_GEM_DOMAIN_GTT : PHX_AMDGPU_GEM_DOMAIN_VRAM, 0};
                uint64_t out[4] = {0}; uint32_t n = 4;
                double t0 = now();
                r = IOConnectCallMethod(c, PHXN_SEL_BOCREATE, NULL, 0, &in, sizeof(in), out, &n, NULL, NULL);
                double t1 = now();
                if (r || n != 4 || !out[0] || out[0] >= PHXN_MAX_BOS || out[1] != sizes[j]) {
                    printf("FAIL create bytes=%llu kr=0x%x count=%u\n",(unsigned long long)sizes[j],r,n);
                    IOServiceClose(c); return 2;
                }
                uint64_t handle = out[0];
                struct phxn_gem_va va = {0};
                va.handle = (uint32_t)handle;
                va.operation = PHX_AMDGPU_VA_OP_MAP;
                va.flags = (1u << 1) | (1u << 2);
                va.va_address = 0x20000000ull;
                va.map_size = out[1];
                double m0 = now();
                r = IOConnectCallStructMethod(c, PHXN_SEL_GEMVA, &va, sizeof(va), NULL, NULL);
                double m1 = now();
                if (r) {
                    printf("FAIL map bytes=%llu kr=0x%x\n",(unsigned long long)sizes[j],r);
                    IOServiceClose(c); return 3;
                }
                va.operation = PHX_AMDGPU_VA_OP_UNMAP;
                double u0 = now();
                r = IOConnectCallStructMethod(c, PHXN_SEL_GEMVA, &va, sizeof(va), NULL, NULL);
                double u1 = now();
                if (r) {
                    printf("FAIL unmap bytes=%llu kr=0x%x\n",(unsigned long long)sizes[j],r);
                    IOServiceClose(c); return 4;
                }
                double f0 = now();
                r = IOConnectCallScalarMethod(c, PHXN_SEL_BOFREE, &handle, 1, NULL, NULL);
                double f1 = now();
                if (r) {
                    printf("FAIL free bytes=%llu kr=0x%x\n",(unsigned long long)sizes[j],r);
                    IOServiceClose(c); return 5;
                }
                printf("sample domain=%s bytes=%llu i=%u create_ms=%.6f map_ms=%.6f unmap_ms=%.6f free_ms=%.6f total_ms=%.6f placed_domain=%llu placed_bits=%llu\n",
                       domain ? "GTT" : "VRAM",(unsigned long long)sizes[j],i,(t1-t0)*1000,(m1-m0)*1000,(u1-u0)*1000,(f1-f0)*1000,(f1-t0)*1000,
                       (unsigned long long)out[2],(unsigned long long)out[3]);
            }
        }
    }
    r = IOServiceClose(c);
    printf("DONE samples=96 close_kr=0x%x\n",r);
    return r ? 6 : 0;
}
