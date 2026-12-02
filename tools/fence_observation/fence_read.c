// fence_read: observe a 64-bit GPU fence through PhxBringup's read-only debug selector.
//
// This is the variant-A reader of docs/FENCE_OBSERVATION_LIVE_PLAN.md. The fence word itself is
// written by the GPU (RELEASE_MEM) and is read through the same 'fbAper' mapping that
// PhxBringup::queueFence() uses. The selector allows count up to 256 dwords, so a 64-bit pair is
// fetched by one IOConnectCallMethod (selector 102, count=2), not by two separate user calls.
//
// Modes:
//   lohi    one call: lo, hi                 (the old two-load observation)
//   hilohi  hi, then lo+hi, then hi compare  (the queueFence order, with a syscall boundary)
//
// The tool only reads. It does not submit work, write registers, reset the GPU or free memory.
// Build on macOS: clang -O2 -framework IOKit -framework CoreFoundation -o fence_read fence_read.c
// Run as root with phxdebug=1.
#include <IOKit/IOKitLib.h>
#include <CoreFoundation/CoreFoundation.h>
#include <mach/mach.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <signal.h>
#include <unistd.h>

#define UC_TYPE 0x4E34384Eu
#define SEL_HELLO 0
#define SEL_DBG_VRAM_READ 102
#define MAX_VALUES 16

static io_connect_t gConn;
static volatile sig_atomic_t gStop;

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static void on_signal(int sig)
{
    (void)sig;
    gStop = 1;
}

static int open_kext(void)
{
    io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("PhxBringup"));
    if (!svc) {
        fprintf(stderr, "fence_read: no PhxBringup service\n");
        return -1;
    }
    kern_return_t kr = IOServiceOpen(svc, mach_task_self(), UC_TYPE, &gConn);
    IOObjectRelease(svc);
    if (kr) {
        fprintf(stderr, "fence_read: IOServiceOpen failed: 0x%x\n", kr);
        return -1;
    }
    uint64_t hin[2] = {1, 0}, hout[4] = {0, 0, 0, 0};
    uint32_t hn = 4;
    kr = IOConnectCallScalarMethod(gConn, SEL_HELLO, hin, 2, hout, &hn);
    if (kr) {
        fprintf(stderr, "fence_read: HELLO failed: 0x%x\n", kr);
        return -1;
    }
    return 0;
}

static int read_dwords(uint32_t off, uint32_t count, uint32_t *out)
{
    uint64_t in[2] = {off, count};
    size_t sz = (size_t)count * sizeof(uint32_t);
    kern_return_t kr = IOConnectCallMethod(gConn, SEL_DBG_VRAM_READ, in, 2, NULL, 0,
                                           NULL, NULL, out, &sz);
    if (kr) {
        fprintf(stderr, "fence_read: VRAM_READ off=0x%x count=%u failed: 0x%x\n", off, count, kr);
        return -1;
    }
    if (sz != (size_t)count * sizeof(uint32_t)) {
        fprintf(stderr, "fence_read: VRAM_READ short output: %zu\n", sz);
        return -1;
    }
    return 0;
}

static int parse_values(const char *s, uint64_t *vals, int max)
{
    int n = 0;
    char *copy = strdup(s);
    if (!copy) return 0;
    char *p = copy;
    while (p && *p && n < max) {
        while (*p == ' ' || *p == ',' || *p == '\t') p++;
        if (!*p) break;
        char *end = NULL;
        unsigned long long v = strtoull(p, &end, 0);
        if (end == p) break;
        vals[n++] = (uint64_t)v;
        p = end;
    }
    free(copy);
    return n;
}

static int in_set(uint64_t v, const uint64_t *vals, int n)
{
    if (n == 0) return 1;
    for (int i = 0; i < n; i++)
        if (vals[i] == v) return 1;
    return 0;
}

static void usage(const char *argv0)
{
    fprintf(stderr,
            "usage: %s [--off 0x2580000] [--seconds 30] [--mode lohi|hilohi]\n"
            "          [--values 0x...,0x...] [--trace FILE] [--limit N]\n"
            "          [--trace-limit N]  (default 20000 lines; 0 = unlimited)\n", argv0);
}

int main(int argc, char **argv)
{
    uint32_t off = 0x2580000u;
    int seconds = 30;
    const char *mode = "hilohi";
    const char *trace_path = NULL;
    const char *values_arg = NULL;
    unsigned long limit = 0;
    unsigned long trace_limit = 20000;
    uint64_t vals[MAX_VALUES];
    int nvals = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--off") && i + 1 < argc) off = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--mode") && i + 1 < argc) mode = argv[++i];
        else if (!strcmp(argv[i], "--values") && i + 1 < argc) values_arg = argv[++i];
        else if (!strcmp(argv[i], "--trace") && i + 1 < argc) trace_path = argv[++i];
        else if (!strcmp(argv[i], "--limit") && i + 1 < argc) limit = strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--trace-limit") && i + 1 < argc) trace_limit = strtoul(argv[++i], NULL, 0);
        else { usage(argv[0]); return 2; }
    }
    if (strcmp(mode, "lohi") && strcmp(mode, "hilohi")) { usage(argv[0]); return 2; }
    if (off & 3) { fprintf(stderr, "fence_read: offset must be 4-byte aligned\n"); return 2; }
    if (values_arg) nvals = parse_values(values_arg, vals, MAX_VALUES);
    if (geteuid() != 0) fprintf(stderr, "fence_read: warning: not root; the selector requires root\n");

    if (open_kext()) return 1;

    FILE *trace = NULL;
    if (trace_path) {
        trace = fopen(trace_path, "w");
        if (!trace) { perror(trace_path); return 1; }
        setvbuf(trace, NULL, _IOFBF, 1u << 20);
        fprintf(trace, "# t_ns mode status value lo hi hi1 hi2\n");
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    const int hilohi = !strcmp(mode, "hilohi");
    const uint64_t t0 = now_ns();
    uint64_t samples = 0, valid = 0, torn = 0, unstable = 0, changes = 0, errors = 0, logged = 0;
    uint64_t last = 0;
    int have_last = 0;

    while (!gStop) {
        if (limit && samples >= limit) break;
        if (!limit && seconds > 0 && now_ns() - t0 >= (uint64_t)seconds * 1000000000ull) break;

        uint64_t value;
        uint32_t hi1 = 0, hi2 = 0, pair[2] = {0, 0};
        if (hilohi) {
            if (read_dwords(off + 4, 1, &hi1)) { if (++errors > 32) break; continue; }
            if (read_dwords(off, 2, pair))    { if (++errors > 32) break; continue; }
            hi2 = pair[1];
            if (hi1 != hi2) {
                unstable++;
                if (trace && (trace_limit == 0 || logged < trace_limit)) {
                    fprintf(trace, "%llu %s unstable 0 0x%08x 0x%08x 0x%08x 0x%08x\n",
                            (unsigned long long)now_ns(), mode, pair[0], pair[1], hi1, hi2);
                    logged++;
                }
                continue;
            }
            value = (uint64_t)pair[0] | ((uint64_t)hi1 << 32);
        } else {
            if (read_dwords(off, 2, pair)) { if (++errors > 32) break; continue; }
            value = (uint64_t)pair[0] | ((uint64_t)pair[1] << 32);
            hi1 = hi2 = pair[1];
        }

        samples++;
        if (in_set(value, vals, nvals)) valid++;
        else {
            torn++;
            if (trace) fprintf(trace, "%llu %s torn 0x%016llx 0x%08x 0x%08x 0x%08x 0x%08x\n",
                               (unsigned long long)now_ns(), mode,
                               (unsigned long long)value, pair[0], pair[1], hi1, hi2);
        }
        if (!have_last || value != last) {
            changes++;
            if (trace) fprintf(trace, "%llu %s change 0x%016llx 0x%08x 0x%08x 0x%08x 0x%08x\n",
                               (unsigned long long)now_ns(), mode,
                               (unsigned long long)value, pair[0], pair[1], hi1, hi2);
            last = value;
            have_last = 1;
        }
    }

    const uint64_t elapsed_ns = now_ns() - t0;
    if (trace) fclose(trace);
    printf("fence_read: off=0x%x mode=%s seconds=%.3f samples=%llu valid=%llu torn=%llu "
           "unstable=%llu changes=%llu read_errors=%llu set=%d rate=%.0f/s logged=%llu\n",
           off, mode, (double)elapsed_ns / 1e9,
           (unsigned long long)samples, (unsigned long long)valid, (unsigned long long)torn,
           (unsigned long long)unstable, (unsigned long long)changes, (unsigned long long)errors,
           nvals, elapsed_ns ? (double)samples * 1e9 / (double)elapsed_ns : 0.0,
           (unsigned long long)logged);
    return (torn || unstable || errors) ? 1 : 0;
}
