/* test_nvmtl_stats: the plugin's W0b counters (src/nmplugin/nvmtl_stats.h) on Linux, with a clock the test moves and
 * the plugin's log captured: no line before 10 s, one line per 10 s with the counts since the line before (not since
 * start), scopes counting once with their time, refusals counted always and described at most 32 times, nothing
 * written in a process that is neither WindowServer nor NVMTL_STATS=1; the surface-wrapper counters, the keep
 * table's entry count, the two caches' counters and the GPU's at the end of the line; the statsnow totals, once per new
 * tag in the request file, looked at every 200 ms at most. */
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <syslog.h>
#include <time.h>
#include <unistd.h>
#include "mach/mach_vm.h"
#define CLOCK_UPTIME_RAW 0
static uint64_t g_clock;
static uint64_t clock_gettime_nsec_np(int c) { (void)c; return g_clock; }
static const char *g_prog = "WindowServer";
static const char *getprogname(void) { return g_prog; }
static char g_log[1 << 16];
static const char *nvmtl_log_path(void) { return "/dev/null"; }
mach_port_t mach_task_self(void) { return 1; }
kern_return_t mach_vm_region(mach_port_t t, mach_vm_address_t *a, mach_vm_size_t *s, int f, vm_region_info_t i,
                             mach_msg_type_number_t *n, mach_port_t *o) {
    (void)t; (void)n; (void)o; *s = 8192;
    if (f == VM_REGION_BASIC_INFO_64) { vm_region_basic_info_data_64_t *b = (void *)i; memset(b, 0, sizeof *b);
        b->protection = VM_PROT_READ; b->max_protection = VM_PROT_READ; b->shared = 1; }
    else { vm_region_extended_info_data_t *e = (void *)i; memset(e, 0, sizeof *e); e->user_tag = 1; e->share_mode = 2; }
    (void)a; return 0;
}
/* syslog is where nvs_emit's lines go first: capture them */
#define syslog(p, ...) do { char x_[1800]; snprintf(x_, sizeof x_, __VA_ARGS__); strncat(g_log, x_, sizeof g_log - strlen(g_log) - 2); strcat(g_log, "\n"); } while (0)
#define NVMTL_RELEASE 0
#define NVS_REQ_PATH "/tmp/test_nvmtl_stats.request"
#include "../src/nmplugin/nvmtl_stats.h"
static void req(const char *tag) { FILE *f = fopen(NVS_REQ_PATH, "w"); fputs(tag, f); fclose(f); }
static int count(const char *needle) { int n = 0; for (const char *p = g_log; (p = strstr(p, needle)); p++) n++; return n; }
static void scoped(int k, uint64_t ns) { NVS_TIME(k); g_clock += ns; }
int main(void) {
    const uint64_t S = 1000000000ull;
    g_clock = 100 * S;
    nvmtl_stats_tick();                                   /* the first call only takes the baseline */
    assert(count("stats10") == 0);
    nvs_add(NVS_SYNCIN, 3); nvs_add(NVS_SYNCIN_B, 3 * 20480);
    scoped(NVS_RPIPE, 7000000);                           /* one render pipeline, 7 ms */
    g_clock += 5 * S; nvmtl_stats_tick();
    assert(count("stats10") == 0);                        /* not before 10 s */
    g_clock += 6 * S; nvmtl_stats_tick();
    assert(count("stats10") == 1);
    assert(strstr(g_log, "syncin 3 60KB") && strstr(g_log, "pipelines render 1 7ms") && strstr(g_log, "submits 2"));   /* the two after the baseline */
    nvs_add(NVS_SYNCIN, 2); nvs_add(NVS_SYNCIN_B, 2048);
    g_clock += 10 * S; nvmtl_stats_tick();
    assert(count("stats10") == 2);
    assert(strstr(g_log, "syncin 2 2KB"));                /* since the line before, not since start */
    scoped(NVS_STEX, 3000000); scoped(NVS_SKEEP, 1000000); atomic_store(&g_surface_keep_n, 412);
    nvs_add(NVS_LOW_MEMO, 5); nvs_add(NVS_LOW_DISK, 2); nvs_add(NVS_LOW_DISK_NS, 2000000); nvs_add(NVS_LOW_MISS, 1); nvs_add(NVS_LOW_MISS_NS, 90000000);
    nvs_add(NVS_PC_HIT, 7); nvs_add(NVS_PC_MISS, 1); nvs_add(NVS_PC_SAVE, 1); nvs_add(NVS_PC_SAVE_B, 3 << 20);
    nvmtl_stats_gpu(2000000, 1, 300000, 100000); nvmtl_stats_gpu(9000000, 1, -5, 300000);   /* 2 ms and 9 ms on the GPU */
    nvmtl_stats_gpu(1000000, 0, 0, 0);                                                     /* no clock: GPU time only */
    nvs_add(NVS_FWM, 2); nvs_add(NVS_FWM_NS, 4000000); nvs_add(NVS_FWO, 3); nvs_add(NVS_FWO_NS, 30000000);
    g_clock += 10 * S; nvmtl_stats_tick();
    assert(count("stats10") == 3);
    assert(strstr(g_log, "surface textures 1 3ms (keep 1 1ms, 412 entries) | "
                         "lowering memo 5 disk 2 2ms miss 1 90ms | pcache hit 7 miss 1 saved 1 3072KB | "
                         "gpu 3 busy 12ms (0%) max 9.0ms over8ms 1 | queue avg 0.15ms max 0.3ms | seen after avg 0.20ms | "
                         "fence waits main 2 4ms other 3 30ms\n"));   /* the whole line, not cut short */
    assert(atomic_load(&g_nvs_gpu_max) == 0);             /* the largest is reset for the next line */
    for (int i = 0; i < 40; i++) nvmtl_stats_refused((void *)0x10456a000, 20480, "vkAllocateMemory");
    assert(count("import refused (vkAllocateMemory)") == 32);
    assert(strstr(g_log, "prot r-- max r-- shared 1") && strstr(g_log, "tag 1 share_mode 2"));
    assert(atomic_load(&g_nvs[NVS_IMPORT_NO]) == 40 && atomic_load(&g_nvs[NVS_IMPORT_NO_B]) == 40ull * 20480);
    /* statsnow: running totals once per new tag, at most every 200 ms */
    g_log[0] = 0; unlink(NVS_REQ_PATH);
    g_clock += 1 * S; nvmtl_stats_tick(); assert(count("statsnow") == 0);              /* no file: nothing */
    req("s1\n"); g_clock += 50000000; nvmtl_stats_tick(); assert(count("statsnow") == 0);   /* looked 50 ms ago */
    g_clock += 200000000; nvmtl_stats_tick(); assert(count("statsnow s1 submits") == 1);
    nvs_add(NVS_TEXNEW, 3); nvs_add(NVS_TEXNEW_NS, 1500000); nvs_add(NVS_DSET, 40);
    g_clock += 300000000; nvmtl_stats_tick(); assert(count("statsnow") == 1);              /* same tag: once */
    req("e1"); g_clock += 300000000; nvmtl_stats_tick();
    assert(count("statsnow e1 ") == 1 && strstr(g_log, " tex 3 tex_ms 1.5 dset 40 ") && strstr(g_log, "fwm 2 fwm_ms 4.0"));
    req("x1 all\n"); g_clock += 300000000; nvmtl_stats_tick(); assert(g_nvs_all_bindings == 1 && count("statsnow x1 submits") == 1);
    req("x1\n"); g_clock += 300000000; nvmtl_stats_tick(); assert(g_nvs_all_bindings == 0 && count("statsnow x1 submits") == 1);   /* same tag: the switch alone */
    unlink(NVS_REQ_PATH);
    /* another process without NVMTL_STATS: counts, writes nothing */
    g_log[0] = 0; g_prog = "Finder"; g_nvs_on = -1; unsetenv("NVMTL_STATS");
    g_clock += 20 * S; nvmtl_stats_tick(); nvmtl_stats_refused((void *)0x1000, 4096, "x");
    assert(count("stats10") == 0 && count("import refused") == 0);
    printf("test_nvmtl_stats: all passed\n");
    return 0;
}
