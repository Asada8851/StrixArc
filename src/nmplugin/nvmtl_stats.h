// nvmtl_stats.h: where a process's plugin spends its time, for measuring WindowServer (W0b). Counters only, no change in
// what the plugin does. In WindowServer (or with NVMTL_STATS=1) one line every 10 s, "stats10: ...", the counts since
// the line before - shader translation (the function-constant cache: in memory / from disk / missed / bypassed; the
// translator's own time; uncached variants), pipeline creation (Vulkan, RADV's compile inside), the per-submission copies
// of buffers whose memory could not be imported (sync in/out, bytes), submissions, host-pointer imports taken / refused;
// IOSurface wrappers (newTextureWithDescriptor:iosurface:plane:, of it the keep table's insert, and its entries);
// the lowered-shader cache (in memory / from disk / lowered now) and the pipeline cache (hits, compiles, saves: nvmtl_pcache.h);
// each of the first refusals also on a line of its own, with what the VM system says about that memory (protection,
// sharing, the allocator's tag). Written past nvlog's per-site limit, to the same places (syslog + the plugin's log file).
// Part of the single translation unit NVMTLDevice.m builds (included after nvlog).
#include <mach/mach_vm.h>
#include <stdatomic.h>

// counter pairs: a count at an even index, its nanoseconds or bytes right after
enum {
    NVS_FC_REQ, NVS_FC_REQ_NS, NVS_FC_MEMO, NVS_FC_MEMO_X, NVS_FC_DISK, NVS_FC_DISK_NS, NVS_FC_MISS, NVS_FC_MISS_NS,
    NVS_FC_BYPASS, NVS_FC_BYPASS_X, NVS_XLATE_FC, NVS_XLATE_FC_NS, NVS_VARIANT, NVS_VARIANT_NS,
    NVS_RPIPE, NVS_RPIPE_NS, NVS_CPIPE, NVS_CPIPE_NS, NVS_SYNCIN, NVS_SYNCIN_B, NVS_SYNCOUT, NVS_SYNCOUT_B,
    NVS_SUBMIT, NVS_SUBMIT_X, NVS_IMPORT_OK, NVS_IMPORT_OK_B, NVS_IMPORT_NO, NVS_IMPORT_NO_B, NVS_COPYBUF, NVS_COPYBUF_B,
    NVS_XLIB, NVS_XLIB_NS, NVS_VKGP, NVS_VKGP_NS, NVS_VKCP, NVS_VKCP_NS,
    NVS_STEX, NVS_STEX_NS, NVS_SKEEP, NVS_SKEEP_NS,
    NVS_LOW_MEMO, NVS_LOW_MEMO_X, NVS_LOW_DISK, NVS_LOW_DISK_NS, NVS_LOW_MISS, NVS_LOW_MISS_NS,
    NVS_PC_HIT, NVS_PC_HIT_X, NVS_PC_MISS, NVS_PC_MISS_X, NVS_PC_SAVE, NVS_PC_SAVE_B,
    NVS_N
};
static _Atomic uint64_t g_nvs[NVS_N];
static inline void nvs_add(int k, uint64_t v) { atomic_fetch_add_explicit(&g_nvs[k], v, memory_order_relaxed); }
static inline uint64_t nvs_now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static _Atomic unsigned long g_surface_keep_n;   // entries in the keep table (nvmtl_surface_keep.h)
static int g_nvs_on = -1;
static int nvmtl_stats_on(void) {
    if (g_nvs_on < 0) { const char *e = getenv("NVMTL_STATS"); const char *p = getprogname();
        g_nvs_on = (p && !strcmp(p, "WindowServer")) || (e && *e == '1'); }
    return g_nvs_on;
}
// a scope's count and time: struct nvs_scope s __attribute__((cleanup(nvs_scope_end))) = NVS_SCOPE(NVS_RPIPE)
struct nvs_scope { int k; uint64_t t; };
#define NVS_SCOPE(k) { (k), nvs_now() }
static inline void nvs_scope_end(struct nvs_scope *s) { nvs_add(s->k, 1); nvs_add(s->k + 1, nvs_now() - s->t); }
#define NVS_TIME(k) struct nvs_scope nvs_scope_ __attribute__((cleanup(nvs_scope_end))) = NVS_SCOPE(k)
// a call into the translator library (libnvmtl_translate), counted with its time: NVS_XC(xlate_lower, a, b, ...)
#define NVS_XC(fn, ...) ({ const uint64_t nvs_t_ = nvs_now(); __auto_type nvs_r_ = fn(__VA_ARGS__); \
                           nvs_add(NVS_XLIB, 1); nvs_add(NVS_XLIB_NS, nvs_now() - nvs_t_); nvs_r_; })

static void nvs_emit(const char *fmt, ...) {
    char b[1200]; va_list a; va_start(a, fmt); vsnprintf(b, sizeof b, fmt, a); va_end(a);
#if NVMTL_RELEASE
    (void)b;
#else
    syslog(LOG_NOTICE, "NVMTL: %s", b);
    FILE *f = fopen(nvmtl_log_path(), "a"); if (f) { fprintf(f, "pid %d NVMTL: %s\n", getpid(), b); fclose(f); }
#endif
}
static inline double nvs_ms(uint64_t ns) { return (double)ns / 1e6; }
// called at every submission: one line every 10 s with the counts since the line before
static void nvmtl_stats_tick(void) {
    static _Atomic uint64_t last; static uint64_t prev[NVS_N]; static pthread_mutex_t lk = PTHREAD_MUTEX_INITIALIZER;
    nvs_add(NVS_SUBMIT, 1);
    if (!nvmtl_stats_on()) return;
    const uint64_t now = nvs_now(), l = atomic_load(&last);
    if (l && now - l < 10ull * 1000000000ull) return;
    if (!atomic_compare_exchange_strong(&last, &(uint64_t){l}, now)) return;
    if (!l) { pthread_mutex_lock(&lk); for (int i = 0; i < NVS_N; i++) prev[i] = atomic_load(&g_nvs[i]); pthread_mutex_unlock(&lk); return; }
    uint64_t d[NVS_N];
    pthread_mutex_lock(&lk);
    for (int i = 0; i < NVS_N; i++) { const uint64_t v = atomic_load(&g_nvs[i]); d[i] = v - prev[i]; prev[i] = v; }
    pthread_mutex_unlock(&lk);
    time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm);
    nvs_emit("stats10 %02d:%02d:%02d %.1fs | fc req %llu %.0fms: memo %llu disk %llu %.0fms miss %llu %.0fms bypass %llu | "
             "xlate_fc %llu %.0fms variant %llu %.0fms translator calls %llu %.0fms | pipelines render %llu %.0fms (vkCreate %llu %.0fms) "
             "compute %llu %.0fms (vkCreate %llu %.0fms) | "
             "syncin %llu %lluKB syncout %llu %lluKB | submits %llu | import ok %llu %lluKB refused %llu %lluKB | copied buffers new %llu %lluKB | "
             "surface textures %llu %.0fms (keep %llu %.0fms, %lu entries) | "
             "lowering memo %llu disk %llu %.0fms miss %llu %.0fms | pcache hit %llu miss %llu saved %llu %lluKB",
             tm.tm_hour, tm.tm_min, tm.tm_sec, (double)(now - l) / 1e9,
             (unsigned long long)d[NVS_FC_REQ], nvs_ms(d[NVS_FC_REQ_NS]), (unsigned long long)d[NVS_FC_MEMO],
             (unsigned long long)d[NVS_FC_DISK], nvs_ms(d[NVS_FC_DISK_NS]), (unsigned long long)d[NVS_FC_MISS], nvs_ms(d[NVS_FC_MISS_NS]),
             (unsigned long long)d[NVS_FC_BYPASS],
             (unsigned long long)d[NVS_XLATE_FC], nvs_ms(d[NVS_XLATE_FC_NS]), (unsigned long long)d[NVS_VARIANT], nvs_ms(d[NVS_VARIANT_NS]),
             (unsigned long long)d[NVS_XLIB], nvs_ms(d[NVS_XLIB_NS]),
             (unsigned long long)d[NVS_RPIPE], nvs_ms(d[NVS_RPIPE_NS]), (unsigned long long)d[NVS_VKGP], nvs_ms(d[NVS_VKGP_NS]),
             (unsigned long long)d[NVS_CPIPE], nvs_ms(d[NVS_CPIPE_NS]), (unsigned long long)d[NVS_VKCP], nvs_ms(d[NVS_VKCP_NS]),
             (unsigned long long)d[NVS_SYNCIN], (unsigned long long)(d[NVS_SYNCIN_B] >> 10),
             (unsigned long long)d[NVS_SYNCOUT], (unsigned long long)(d[NVS_SYNCOUT_B] >> 10),
             (unsigned long long)d[NVS_SUBMIT],
             (unsigned long long)d[NVS_IMPORT_OK], (unsigned long long)(d[NVS_IMPORT_OK_B] >> 10),
             (unsigned long long)d[NVS_IMPORT_NO], (unsigned long long)(d[NVS_IMPORT_NO_B] >> 10),
             (unsigned long long)d[NVS_COPYBUF], (unsigned long long)(d[NVS_COPYBUF_B] >> 10),
             (unsigned long long)d[NVS_STEX], nvs_ms(d[NVS_STEX_NS]), (unsigned long long)d[NVS_SKEEP], nvs_ms(d[NVS_SKEEP_NS]),
             atomic_load_explicit(&g_surface_keep_n, memory_order_relaxed),
             (unsigned long long)d[NVS_LOW_MEMO], (unsigned long long)d[NVS_LOW_DISK], nvs_ms(d[NVS_LOW_DISK_NS]),
             (unsigned long long)d[NVS_LOW_MISS], nvs_ms(d[NVS_LOW_MISS_NS]),
             (unsigned long long)d[NVS_PC_HIT], (unsigned long long)d[NVS_PC_MISS],
             (unsigned long long)d[NVS_PC_SAVE], (unsigned long long)(d[NVS_PC_SAVE_B] >> 10));
}
// a host-pointer import refused: counted; the first 32 described with the VM system's view of that memory
static void nvmtl_stats_refused(const void *ptr, size_t size, const char *where) {
    nvs_add(NVS_IMPORT_NO, 1); nvs_add(NVS_IMPORT_NO_B, size);
    static _Atomic int told;
    if (!nvmtl_stats_on() || atomic_fetch_add(&told, 1) >= 32) return;
    mach_vm_address_t a = (mach_vm_address_t)(uintptr_t)ptr; mach_vm_size_t sz = 0; mach_port_t obj = MACH_PORT_NULL;
    vm_region_basic_info_data_64_t bi; mach_msg_type_number_t n = VM_REGION_BASIC_INFO_COUNT_64;
    kern_return_t kr = mach_vm_region(mach_task_self(), &a, &sz, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&bi, &n, &obj);
    vm_region_extended_info_data_t ei; mach_msg_type_number_t n2 = VM_REGION_EXTENDED_INFO_COUNT; mach_vm_address_t a2 = (mach_vm_address_t)(uintptr_t)ptr;
    mach_vm_size_t sz2 = 0; mach_port_t obj2 = MACH_PORT_NULL;
    kern_return_t kr2 = mach_vm_region(mach_task_self(), &a2, &sz2, VM_REGION_EXTENDED_INFO, (vm_region_info_t)&ei, &n2, &obj2);
    nvs_emit("import refused (%s): %p %zu bytes | region %s 0x%llx+%llu prot %c%c%c max %c%c%c shared %d wired %u | tag %u share_mode %u pages resident %u",
             where, ptr, size, kr ? "?" : "at", (unsigned long long)a, (unsigned long long)sz,
             kr ? '?' : (bi.protection & VM_PROT_READ ? 'r' : '-'), kr ? '?' : (bi.protection & VM_PROT_WRITE ? 'w' : '-'),
             kr ? '?' : (bi.protection & VM_PROT_EXECUTE ? 'x' : '-'),
             kr ? '?' : (bi.max_protection & VM_PROT_READ ? 'r' : '-'), kr ? '?' : (bi.max_protection & VM_PROT_WRITE ? 'w' : '-'),
             kr ? '?' : (bi.max_protection & VM_PROT_EXECUTE ? 'x' : '-'), kr ? -1 : (int)bi.shared, kr ? 0u : (unsigned)bi.user_wired_count,
             kr2 ? 0u : (unsigned)ei.user_tag, kr2 ? 0u : (unsigned)ei.share_mode, kr2 ? 0u : (unsigned)ei.pages_resident);
}
