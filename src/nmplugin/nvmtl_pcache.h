// nvmtl_pcache.h: what the plugin keeps between starts of a process, so a pipeline is compiled once rather than at every
// boot (W2b). Each of WindowServer's render pipelines cost ~290 ms at every start (round 63): ~145 ms in RADV's compile,
// ~135 ms in the translator's three passes over each shader. Mesa's own disk cache never helps WindowServer: it turns
// itself off when the effective uid differs from the real one (WindowServer: uid 0, euid 88; round 64).
//  1. Pipelines: one VkPipelineCache per process, filled from a file at start and written back (whole, through a temporary
//     file and a rename) at most every 30 s while it has new pipelines. RADV keys the cache with its own UUID and the
//     plugin adds the driver file's size and time, so another RADV build starts empty. If the process dies within a
//     minute of a start that loaded the file, the next start drops it (a marker file stands for that minute).
//  2. Lowered shaders (the translator's buffer-address passes): one file per shader in the translated-shader folder, the
//     lowering's info words and its SPIR-V, keyed by everything the output depends on (nvmtl_vk.c builds the key).
// P1 (round 80): both are on in WindowServer only (the process they were made for; NVMTL_PCACHE=1 adds any other), and
// both keys carry a hash of every setting the output can depend on - the plugin's, the translator's and RADV's
// environment switches, nvrm610.conf's included (the plugin loads it into the environment first) - so a changed switch
// starts empty instead of reusing what other settings produced. A lowered shader read back is also walked as SPIR-V
// (header, then instructions that end exactly at the end) before it is used.
// Off: NVMTL_PCACHE=0 or the file /Users/Shared/gpu/nvmtl-no-pcache (both caches). Plain C with Vulkan types:
// tests/test_nvmtl_pcache.c builds it on Linux.
// Part of the single translation unit NVMTLDevice.m builds (included by nvmtl_vk.c, after nvmtl_stats.h).
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef NVPC_SPAWN   // the save runs off the submitting thread
#define NVPC_SPAWN(fn) dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), NULL, (fn))
#endif
#define NVPC_KILL_FILE "/Users/Shared/gpu/nvmtl-no-pcache"
#define NVPC_MAX_BYTES (96u << 20)                     // a cache past this is dropped, the next start begins empty
#define NVPC_SAVE_EVERY_NS (30ull * 1000000000ull)
#define NVPC_TRUST_AFTER_NS (60ull * 1000000000ull)    // the crash marker goes after this long

// FNV-1a over a payload: tells a torn or damaged file from a good one (the files are only ever ours)
static uint64_t nvpc_fnv(const void *p, size_t n) {
    const uint8_t *b = (const uint8_t *)p; uint64_t h = 0xcbf29ce484222325ull;
    for (size_t i = 0; i < n; i++) { h ^= b[i]; h *= 0x100000001b3ull; }
    return h;
}

// on in WindowServer, or wherever NVMTL_PCACHE=1 (environment or nvrm610.conf); off with NVMTL_PCACHE=0 or the kill file.
// (After the hangs of 2026-11-02 they were off everywhere; the caches of that night all checked valid - R0 - and the
// keys now cover the switches, P1.)
static int nvpc_wanted(const char *prog) {
    const char *e = getenv("NVMTL_PCACHE");
    if ((e && *e == '0') || access(NVPC_KILL_FILE, F_OK) == 0) return 0;
    return (e && *e == '1') || (prog && !strcmp(prog, "WindowServer"));
}

// the settings the caches' output depends on: every environment variable of the plugin (NVMTL_, NVK_, NVRM_ - the
// translator reads NVMTL_ ones too) and of RADV / Mesa (RADV_, ACO_, MESA_, NIR_, AMD_), name and value, in name order;
// the caches' own on/off switches are left out. Hashed once per process. (A bundle has no `environ` of its own on macOS -
// environ(7): only a linked program does - so the plugin asks _NSGetEnviron; the Linux test reads environ.)
#ifdef __APPLE__
#include <crt_externs.h>
#define NVPC_ENVIRON (*_NSGetEnviron())
#else
extern char **environ;
#define NVPC_ENVIRON environ
#endif
static int nvpc_env_cmp(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }
static uint64_t nvpc_env_hash_of(char *const *env) {
    static const char *const pre[] = { "NVMTL_", "NVK_", "NVRM_", "RADV_", "ACO_", "MESA_", "NIR_", "AMD_" };
    size_t n = 0, k = 0;
    for (char *const *e = env; e && *e; e++) n++;
    const char **v = (const char **)malloc((n ? n : 1) * sizeof *v);
    if (!v) return 0;
    for (char *const *e = env; e && *e; e++) {
        if (!strncmp(*e, "NVMTL_PCACHE=", 13) || !strncmp(*e, "NVMTL_LOWCACHE_OFF=", 19)) continue;
        for (size_t i = 0; i < sizeof pre / sizeof pre[0]; i++)
            if (!strncmp(*e, pre[i], strlen(pre[i]))) { v[k++] = *e; break; }
    }
    qsort(v, k, sizeof *v, nvpc_env_cmp);
    uint64_t h = 0xcbf29ce484222325ull;
    for (size_t i = 0; i < k; i++) { h ^= nvpc_fnv(v[i], strlen(v[i]) + 1); h *= 0x100000001b3ull; }
    free(v);
    return h;
}
static uint64_t nvpc_env_hash(void) {
    static _Atomic uint64_t h; static _Atomic int done;
    if (!atomic_load(&done)) { atomic_store(&h, nvpc_env_hash_of(NVPC_ENVIRON)); atomic_store(&done, 1); }
    return atomic_load(&h);
}

// ---- 1. the pipeline cache file: a header, then what vkGetPipelineCacheData gave
struct nvpc_hdr { char magic[8]; uint32_t version, hdr_size; uint64_t icd_size; int64_t icd_mtime; uint64_t env, len, sum; };
static PFN_vkCreatePipelineCache pvkCreatePipelineCache;
static PFN_vkGetPipelineCacheData pvkGetPipelineCacheData;
static struct {
    int state;                          // 0 not set up, 1 on, -1 off
    VkDevice dev; VkPipelineCache cache;
    char path[PATH_MAX], mark[PATH_MAX + 16];
    uint64_t icd_size, env; int64_t icd_mtime, t0;
    size_t loaded;
    _Atomic int dirty, saving, marked, full;
    _Atomic uint64_t saved_at;
} g_pc;

// the file's payload if it is whole and made for this driver file; else NULL, with the reason
static void *nvpc_read(const char *path, uint64_t icd_size, int64_t icd_mtime, uint64_t env, size_t *len, const char **why) {
    *len = 0; *why = "no file";
    FILE *f = fopen(path, "rb"); if (!f) return NULL;
    struct nvpc_hdr h; void *d = NULL;
    if (fread(&h, sizeof h, 1, f) != 1 || memcmp(h.magic, "NVPCACHE", 8) || h.version != 2 || h.hdr_size != sizeof h) *why = "not a pipeline cache of this format";
    else if (h.icd_size != icd_size || h.icd_mtime != icd_mtime) *why = "made with another RADV";
    else if (h.env != env) *why = "made with other settings";
    else if (!h.len || h.len > NVPC_MAX_BYTES) *why = "size out of range";
    else if (!(d = malloc(h.len)) || fread(d, 1, h.len, f) != h.len || nvpc_fnv(d, h.len) != h.sum) { *why = "cut short or damaged"; free(d); d = NULL; }
    else { *len = h.len; *why = NULL; }
    fclose(f);
    return d;
}
static int nvpc_write(const char *path, const void *data, size_t len, uint64_t icd_size, int64_t icd_mtime, uint64_t env) {
    char tmp[PATH_MAX + 32]; snprintf(tmp, sizeof tmp, "%s.tmp.%d", path, (int)getpid());
    struct nvpc_hdr h = { .version = 2, .hdr_size = sizeof h, .icd_size = icd_size, .icd_mtime = icd_mtime, .env = env, .len = len, .sum = nvpc_fnv(data, len) };
    memcpy(h.magic, "NVPCACHE", 8);
    const int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) return -1;
    int ok = write(fd, &h, sizeof h) == (ssize_t)sizeof h;
    for (size_t off = 0; ok && off < len; ) { const ssize_t k = write(fd, (const char *)data + off, len - off); if (k <= 0) ok = 0; else off += (size_t)k; }
    if (close(fd) != 0) ok = 0;
    if (!ok || rename(tmp, path) != 0) { unlink(tmp); return -1; }
    return 0;
}

// once, with the device made: the cache from the file (or empty); `dir` ends with a slash
static void nvmtl_pcache_setup(VkDevice dev, const char *dir, const char *prog, const char *icd, int on, int64_t now) {
    if (g_pc.state) return;
    g_pc.state = -1;
    if (!on || !dir || !pvkCreatePipelineCache || !pvkGetPipelineCacheData) return;
    struct stat st;
    if (stat(icd, &st) != 0) { nvlog("pcache: OFF - driver file %s: %s", icd, strerror(errno)); return; }
    g_pc.icd_size = (uint64_t)st.st_size; g_pc.icd_mtime = (int64_t)st.st_mtime; g_pc.env = nvpc_env_hash();
    if (snprintf(g_pc.path, sizeof g_pc.path, "%snvmtl-pcache-%s.bin", dir, prog ? prog : "x") >= (int)sizeof g_pc.path) return;
    snprintf(g_pc.mark, sizeof g_pc.mark, "%s.loading", g_pc.path);
    void *data = NULL; size_t len = 0; const char *why = NULL;
    if (access(g_pc.mark, F_OK) == 0) {
        nvlog("pcache: the last start died within a minute of loading %s - dropped, this start compiles again", g_pc.path);
        unlink(g_pc.path); unlink(g_pc.mark);
    } else {
        data = nvpc_read(g_pc.path, g_pc.icd_size, g_pc.icd_mtime, g_pc.env, &len, &why);
        if (!data && access(g_pc.path, F_OK) == 0) { nvlog("pcache: %s not used (%s) - removed", g_pc.path, why); unlink(g_pc.path); }
    }
    VkPipelineCacheCreateInfo ci = { VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO, NULL, 0, len, data };
    VkResult r = pvkCreatePipelineCache(dev, &ci, NULL, &g_pc.cache);
    if (r != VK_SUCCESS && data) {   // the driver refused the data: start empty
        nvlog("pcache: the driver refused %s (%d) - starting empty", g_pc.path, (int)r);
        ci.initialDataSize = 0; ci.pInitialData = NULL; len = 0;
        r = pvkCreatePipelineCache(dev, &ci, NULL, &g_pc.cache);
    }
    free(data);
    if (r != VK_SUCCESS) { nvlog("pcache: OFF - vkCreatePipelineCache %d", (int)r); return; }
    if (len) { const int fd = open(g_pc.mark, O_WRONLY | O_CREAT, 0600); if (fd >= 0) { close(fd); atomic_store(&g_pc.marked, 1); } }
    g_pc.dev = dev; g_pc.loaded = len; g_pc.t0 = now; atomic_store(&g_pc.saved_at, (uint64_t)now);
    g_pc.state = 1;
    nvlog("pcache: ON - %s, %zu KB loaded", g_pc.path, len >> 10);
}
static VkPipelineCache nvmtl_pcache_get(void) { return g_pc.state == 1 ? g_pc.cache : VK_NULL_HANDLE; }
// after a pipeline made with the cache: a hit, or a compile that the file should get
static void nvmtl_pcache_note(const VkPipelineCreationFeedback *fb) {
    if (!(fb->flags & VK_PIPELINE_CREATION_FEEDBACK_VALID_BIT)) return;
    if (fb->flags & VK_PIPELINE_CREATION_FEEDBACK_APPLICATION_PIPELINE_CACHE_HIT_BIT) nvs_add(NVS_PC_HIT, 1);
    else { nvs_add(NVS_PC_MISS, 1); atomic_store(&g_pc.dirty, 1); }
}
static void nvmtl_pcache_save_now(void *unused) {
    (void)unused;
    atomic_store(&g_pc.dirty, 0);   // a pipeline made from here on marks it again
    size_t n = 0; void *d = NULL;
    for (int tries = 0; tries < 3; tries++) {
        if (pvkGetPipelineCacheData(g_pc.dev, g_pc.cache, &n, NULL) != VK_SUCCESS || !n) break;
        if (n > NVPC_MAX_BYTES) {
            nvlog("pcache: %zu MB - past %u MB: %s removed, no more saves this start", n >> 20, NVPC_MAX_BYTES >> 20, g_pc.path);
            unlink(g_pc.path); atomic_store(&g_pc.full, 1); break;
        }
        free(d); d = malloc(n + 65536); size_t m = n + 65536;   // room for what is added between the two calls
        if (!d) break;
        const VkResult r = pvkGetPipelineCacheData(g_pc.dev, g_pc.cache, &m, d);
        if (r == VK_SUCCESS) { n = m; break; }
        free(d); d = NULL; if (r != VK_INCOMPLETE) break;
    }
    if (d) {
        if (nvpc_write(g_pc.path, d, n, g_pc.icd_size, g_pc.icd_mtime, g_pc.env) == 0) { nvs_add(NVS_PC_SAVE, 1); nvs_add(NVS_PC_SAVE_B, n); }
        else { nvlog("pcache: writing %s failed: %s", g_pc.path, strerror(errno)); atomic_store(&g_pc.dirty, 1); }
        free(d);
    }
    atomic_store(&g_pc.saving, 0);
}
// at every submission: the crash marker goes after a minute; a save when there is something new and 30 s have passed
static void nvmtl_pcache_tick(int64_t now) {
    if (g_pc.state != 1) return;
    if (atomic_load(&g_pc.marked) && now - g_pc.t0 >= (int64_t)NVPC_TRUST_AFTER_NS && atomic_exchange(&g_pc.marked, 0)) unlink(g_pc.mark);
    if (!atomic_load(&g_pc.dirty) || atomic_load(&g_pc.full) || now - (int64_t)atomic_load(&g_pc.saved_at) < (int64_t)NVPC_SAVE_EVERY_NS) return;
    int idle = 0;
    if (!atomic_compare_exchange_strong(&g_pc.saving, &idle, 1)) return;
    atomic_store(&g_pc.saved_at, (uint64_t)now);
    NVPC_SPAWN(nvmtl_pcache_save_now);
}

// ---- 2. a lowered shader on disk: a header (the lowering's info words), then its SPIR-V
struct nvlw_hdr { uint32_t magic, version, info[4], len, pad; uint64_t sum; };
#define NVLW_MAGIC 0x574c564eu   // "NVLW"
static size_t nvlw_size(size_t spv_len) { return sizeof(struct nvlw_hdr) + spv_len; }
static void nvlw_pack(void *out, const uint32_t info[4], const void *spv, size_t n) {
    struct nvlw_hdr h = { NVLW_MAGIC, 1, { info[0], info[1], info[2], info[3] }, (uint32_t)n, 0, nvpc_fnv(spv, n) };
    memcpy(out, &h, sizeof h); memcpy((char *)out + sizeof h, spv, n);
}
// a SPIR-V module's structure: the 5-word header (magic, a 1.x version, an id bound, schema 0), then instructions whose
// word counts end exactly at the module's end. Not a validator: it tells a module from a damaged or foreign file that
// happened to pass the checksum, before RADV gets it.
static int nvlw_spirv_ok(const void *spv, size_t n) {
    if (n < 20 || n % 4) return 0;
    const uint32_t *w = (const uint32_t *)spv; const size_t nw = n / 4;
    if (w[0] != 0x07230203u || (w[1] >> 16) != 1 || w[3] == 0 || w[4] != 0) return 0;
    size_t i = 5;
    while (i < nw) { const uint32_t wc = w[i] >> 16; if (!wc || wc > nw - i) return 0; i += wc; }
    return i == nw;
}
// 0 and the SPIR-V inside `p` when the file is whole and a structurally sound module
static int nvlw_unpack(const void *p, size_t n, uint32_t info[4], const void **spv, size_t *spv_len) {
    struct nvlw_hdr h;
    if (n < sizeof h + 20) return -1;
    memcpy(&h, p, sizeof h);
    const uint8_t *s = (const uint8_t *)p + sizeof h; uint32_t m;
    if (h.magic != NVLW_MAGIC || h.version != 1 || h.len != n - sizeof h || h.len % 4) return -1;
    memcpy(&m, s, 4);
    if (m != 0x07230203u || nvpc_fnv(s, h.len) != h.sum || !nvlw_spirv_ok(s, h.len)) return -1;
    memcpy(info, h.info, sizeof h.info); *spv = s; *spv_len = h.len;
    return 0;
}
