#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <sys/types.h>
#ifndef BO103_HOST_TEST
#include <sys/sysctl.h>
#else
extern int sysctlbyname(const char *, void *, size_t *, void *, size_t);
#endif
#include <unistd.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "PhxNativeABI.h"

static volatile sig_atomic_t stopped;
static int armed;
static void signal_stop(int sig) { stopped = sig; }
static double now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}
static int get_int(const char *name, int *v) {
    size_t n = sizeof(*v);
    return sysctlbyname(name, v, &n, NULL, 0) || n != sizeof(*v);
}
static int set_int(const char *name, int v) {
    return sysctlbyname(name, NULL, NULL, &v, sizeof(v));
}
static void restore(void) {
    if (!armed) return;
    int a = set_int("debug.phxbo_profile_mode", 0);
    int b = set_int("debug.phxbo_profile_pid", 0);
    int mode = -1, pid = -1;
    int c = get_int("debug.phxbo_profile_mode", &mode) | get_int("debug.phxbo_profile_pid", &pid);
    printf("profile_restore mode=%d pid=%d ok=%d\n", mode, pid, !a && !b && !c && mode == 0 && pid == 0);
}
static char *snapshot(void) {
    for (unsigned attempt = 0; attempt < 5; attempt++) {
        size_t n = 0;
        if (sysctlbyname("debug.phxbo_profile", NULL, &n, NULL, 0) || n == 0 || n > 262000) return NULL;
        n += 128;
        char *s = calloc(1, n + 1);
        if (!s) return NULL;
        if (!sysctlbyname("debug.phxbo_profile", s, &n, NULL, 0)) {
            s[n] = 0;
            if (strstr(s, "\nSNAPSHOT consistent=1 ")) return s;
        }
        free(s);
    }
    return NULL;
}
static uint64_t field(const char *text, const char *prefix, const char *key) {
    const char *line = text;
    while (*line) {
        const char *end = strchr(line, '\n'); if (!end) end = line + strlen(line);
        if (!strncmp(line, prefix, strlen(prefix))) {
            char token[80]; snprintf(token, sizeof token, " %s=", key);
            const char *v = strstr(line, token);
            return v && v < end ? strtoull(v + strlen(token), NULL, 10) : 0;
        }
        line = *end ? end + 1 : end;
    }
    return 0;
}
static int verify(const char *a, const char *b, int mode, const char *kind, uint64_t size) {
    if (mode == 0) return 0;
    for (unsigned op = 0; op < 2; op++) {
        char prefix[100];
        snprintf(prefix, sizeof prefix, "mode=%d op=%s kind=%s bin_max=%llu ", mode, op ? "free" : "create", kind, (unsigned long long)size);
        const char *count = op ? "free_ok" : "create_ok", *errors = op ? "free_err" : "create_err";
        uint64_t x = field(a, prefix, count), y = field(b, prefix, count);
        if (y < x || y - x != 8 || field(a, prefix, errors) != field(b, prefix, errors)) return 1;
        if (mode == 2 && !op && field(b, prefix, "audit_calls") - field(a, prefix, "audit_calls") != 8) return 1;
    }
    return 0;
}
int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc != 4 || (strcmp(argv[1], "0") && strcmp(argv[1], "1") && strcmp(argv[1], "2")) ||
        (strcmp(argv[2], "plain") && strcmp(argv[2], "mapped")) ||
        (strcmp(argv[3], "forward") && strcmp(argv[3], "reverse"))) {
        puts("usage: boalloc103 MODE(0/1/2) plain|mapped forward|reverse (via sudo)"); return 1;
    }
    if (geteuid() != 0) { puts("FAIL: run via sudo for PID-filtered diagnostic controls"); return 1; }
    int initial_mode = -1, initial_pid = -1;
    if (get_int("debug.phxbo_profile_mode", &initial_mode) || get_int("debug.phxbo_profile_pid", &initial_pid) || initial_mode || initial_pid) {
        puts("FAIL: diagnostic controls must initially be mode=0 pid=0"); return 1;
    }
    struct sigaction sa; memset(&sa, 0, sizeof sa); sa.sa_handler = signal_stop; sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL); sigaction(SIGTERM, &sa, NULL); sigaction(SIGHUP, &sa, NULL); sigaction(SIGALRM, &sa, NULL);
    int mode = atoi(argv[1]), mapped = !strcmp(argv[2], "mapped"), reverse = !strcmp(argv[3], "reverse");
    io_connect_t c = IO_OBJECT_NULL;
    io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("PhxBringup"));
    if (!svc) { puts("FAIL no PhxBringup"); return 1; }
    kern_return_t r = IOServiceOpen(svc, mach_task_self(), PHXN_UC_TYPE, &c); IOObjectRelease(svc);
    if (r) { printf("FAIL open kr=0x%x\n",r); return 1; }
    int result = 1;
    uint64_t hi[2] = {PHXN_ABI_VERSION, PHXN_HELLO_F_MINOR}, ho[4] = {0}; uint32_t hn = 4;
    r = IOConnectCallScalarMethod(c, PHXN_SEL_HELLO, hi, 2, ho, &hn);
    if (r || hn != 4 || (ho[0] & 0xffff) != PHXN_ABI_VERSION || ho[1] != 55) { puts("FAIL hello: build 55 required"); goto done; }
    printf("boalloc103 build=55 pid=%d mode=%d path=%s order=%s; no submissions, no CPU BO mapping\n", getpid(), mode, argv[2], argv[3]);
    if (atexit(restore)) goto done;
    armed = 1;
    if (stopped || set_int("debug.phxbo_profile_pid", getpid()) || stopped || set_int("debug.phxbo_profile_mode", mode) || stopped) goto done;
    const uint64_t sizes[] = {16384,262144,1048576,4194304,9437184,16777216};
    for (unsigned di = 0; di < 2 && !stopped; di++) for (unsigned si = 0; si < 6 && !stopped; si++) {
        unsigned domain = reverse ? 1 - di : di, j = reverse ? 5 - si : si;
        const char *name = domain ? "GTT" : "VRAM", *kind = domain ? "gtt" : "vram";
        char *before = snapshot();
        if (!before) { puts("FAIL before snapshot"); goto done; }
        printf("KERNEL_BEGIN which=before domain=%s bytes=%llu\n%sKERNEL_END\n", name, (unsigned long long)sizes[j], before);
        for (unsigned i = 0; i < 8 && !stopped; i++) {
            struct phxn_gem_create_in in = {sizes[j],4096,domain ? PHX_AMDGPU_GEM_DOMAIN_GTT : PHX_AMDGPU_GEM_DOMAIN_VRAM,0};
            uint64_t out[4] = {0}; uint32_t n = 4;
            double t0 = now();
            r = IOConnectCallMethod(c, PHXN_SEL_BOCREATE, NULL, 0, &in, sizeof in, out, &n, NULL, NULL);
            double t1 = now();
            if (r || n != 4 || !out[0] || out[0] >= PHXN_MAX_BOS || out[1] != sizes[j] || !(out[3] & PHXN_PLACED_ZEROED)) {
                printf("FAIL create kr=0x%x n=%u\n",r,n); free(before); goto done;
            }
            double map_ms = 0, unmap_ms = 0;
            if (mapped) {
                struct phxn_gem_va va = {0}; va.handle = (uint32_t)out[0]; va.operation = PHX_AMDGPU_VA_OP_MAP;
                va.flags = (1u << 1) | (1u << 2); va.va_address = 0x20000000ull; va.map_size = out[1];
                double m0 = now(); r = IOConnectCallStructMethod(c, PHXN_SEL_GEMVA, &va, sizeof va, NULL, NULL); map_ms = (now()-m0)*1000;
                if (r) { printf("FAIL map kr=0x%x\n",r); free(before); goto done; }
                va.operation = PHX_AMDGPU_VA_OP_UNMAP;
                double u0 = now(); r = IOConnectCallStructMethod(c, PHXN_SEL_GEMVA, &va, sizeof va, NULL, NULL); unmap_ms = (now()-u0)*1000;
                if (r) { printf("FAIL unmap kr=0x%x\n",r); free(before); goto done; }
            }
            uint64_t handle = out[0]; double f0 = now();
            r = IOConnectCallScalarMethod(c, PHXN_SEL_BOFREE, &handle, 1, NULL, NULL);
            double f1 = now();
            if (r) { printf("FAIL free kr=0x%x\n",r); free(before); goto done; }
            printf("sample mode=%d path=%s domain=%s bytes=%llu i=%u create_ms=%.6f map_ms=%.6f unmap_ms=%.6f free_ms=%.6f total_ms=%.6f\n",
                mode, argv[2], name, (unsigned long long)sizes[j], i, (t1-t0)*1000,map_ms,unmap_ms,(f1-f0)*1000,(f1-t0)*1000);
        }
        char *after = snapshot();
        if (!after) { puts("FAIL after snapshot"); free(before); goto done; }
        printf("KERNEL_BEGIN which=after domain=%s bytes=%llu\n%sKERNEL_END\n", name, (unsigned long long)sizes[j], after);
        int bad = !stopped && verify(before, after, mode, kind, sizes[j]);
        if (mode == 2 && !stopped) {
            char prefix[100]; snprintf(prefix, sizeof prefix, "mode=2 op=create kind=%s bin_max=%llu ", kind, (unsigned long long)sizes[j]);
            printf("audit_result domain=%s bytes=%llu checked=8 nonzero=%llu\n", name, (unsigned long long)sizes[j],
                (unsigned long long)(field(after,prefix,"audit_nonzero")-field(before,prefix,"audit_nonzero")));
        }
        free(before); free(after);
        if (bad) { puts("FAIL diagnostic count delta (expected eight creates/frees and audit scans if enabled)"); goto done; }
    }
    result = stopped ? 128 + stopped : 0;
done:
    r = IOServiceClose(c);
    printf("DONE samples_expected=96 result=%d close_kr=0x%x stopped=%d\n",result,r,stopped);
    return r ? 2 : result;
}
