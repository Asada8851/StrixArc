/* test_nvmtl_pcache: the plugin's caches kept between starts (src/nmplugin/nvmtl_pcache.h) on Linux, with a stand-in
 * driver whose pipeline cache is a byte blob: the first start saves only after 30 s and only when something was compiled;
 * the next start hands the saved bytes back to the driver and drops its crash marker after a minute; a start after one
 * that died within that minute, a file from another driver build, a damaged file, data the driver refuses, a cache past
 * the size cap, data that grows between the two size calls, and a failed write; a file made with other settings (P1);
 * who gets the caches; the settings hash; then the lowered-shader file format and its SPIR-V walk. */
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
#include <utime.h>
#include <vulkan/vulkan_core.h>
#include "mach/mach_vm.h"
#define CLOCK_UPTIME_RAW 0
static uint64_t clock_gettime_nsec_np(int c) { (void)c; return 0; }
static const char *getprogname(void) { return "test"; }
static const char *nvmtl_log_path(void) { return "/dev/null"; }
mach_port_t mach_task_self(void) { return 1; }
kern_return_t mach_vm_region(mach_port_t t, mach_vm_address_t *a, mach_vm_size_t *s, int f, vm_region_info_t i,
                             mach_msg_type_number_t *n, mach_port_t *o) { (void)t; (void)a; (void)s; (void)f; (void)i; (void)n; (void)o; return 1; }
#define NVMTL_RELEASE 1
#include "../src/nmplugin/nvmtl_stats.h"
static char g_log[1 << 14];
static void nvlog(const char *fmt, ...) {
    char b[600]; va_list a; va_start(a, fmt); vsnprintf(b, sizeof b, fmt, a); va_end(a);
    strncat(g_log, b, sizeof g_log - strlen(g_log) - 2); strcat(g_log, "\n");
}
#define NVPC_SPAWN(fn) (fn)(NULL)
#include "../src/nmplugin/nvmtl_pcache.h"

/* the stand-in driver: its cache is g_blob; what a start was given is kept in g_init */
static unsigned char g_blob[300000], g_init[300000];
static size_t g_blob_n, g_init_n, g_grow, g_report_n;
static int g_refuse_data, g_creates;
static VkResult fake_create(VkDevice d, const VkPipelineCacheCreateInfo *ci, const VkAllocationCallbacks *a, VkPipelineCache *out) {
    (void)d; (void)a; g_creates++;
    if (ci->initialDataSize && g_refuse_data) return VK_ERROR_INITIALIZATION_FAILED;
    g_init_n = ci->initialDataSize; if (g_init_n) memcpy(g_init, ci->pInitialData, g_init_n);
    *out = (VkPipelineCache)(uintptr_t)0x1234; return VK_SUCCESS;
}
static VkResult fake_data(VkDevice d, VkPipelineCache c, size_t *n, void *out) {
    (void)d; (void)c;
    if (!out) { *n = g_report_n ? g_report_n : g_blob_n; if (g_grow) { g_blob_n += g_grow; g_grow = 0; } return VK_SUCCESS; }
    if (*n < g_blob_n) { *n = 0; return VK_INCOMPLETE; }
    memcpy(out, g_blob, g_blob_n); *n = g_blob_n; return VK_SUCCESS;
}
static int count(const char *needle) { int k = 0; for (const char *p = g_log; (p = strstr(p, needle)); p++) k++; return k; }
static int exists(const char *p) { return access(p, F_OK) == 0; }
static const int64_t S = 1000000000;
static char dir[256], icd[300];
static void start(int64_t now) {
    memset(&g_pc, 0, sizeof g_pc);
    nvmtl_pcache_setup((VkDevice)(uintptr_t)1, dir, "WindowServer", icd, 1, now);
}
static VkPipelineCreationFeedback fb(int hit) {
    VkPipelineCreationFeedback f = { VK_PIPELINE_CREATION_FEEDBACK_VALID_BIT | (hit ? VK_PIPELINE_CREATION_FEEDBACK_APPLICATION_PIPELINE_CACHE_HIT_BIT : 0), 0 };
    return f;
}

int main(void) {
    pvkCreatePipelineCache = fake_create; pvkGetPipelineCacheData = fake_data;
    snprintf(dir, sizeof dir, "/tmp/test_nvmtl_pcache.XXXXXX"); assert(mkdtemp(dir)); strcat(dir, "/");
    snprintf(icd, sizeof icd, "%slibvulkan_radeon.dylib", dir);
    FILE *f = fopen(icd, "w"); fputs("radv", f); fclose(f);
    char file[400], mark[420]; snprintf(file, sizeof file, "%snvmtl-pcache-WindowServer.bin", dir); snprintf(mark, sizeof mark, "%s.loading", file);
    for (size_t i = 0; i < 1000; i++) g_blob[i] = (unsigned char)(i * 7);
    g_blob_n = 1000;

    /* first start: nothing to load; a hit alone does not save, a compile saves at 30 s, not before */
    start(100 * S);
    assert(nvmtl_pcache_get() == (VkPipelineCache)(uintptr_t)0x1234 && g_init_n == 0 && !exists(mark));
    VkPipelineCreationFeedback h = fb(1), m = fb(0);
    nvmtl_pcache_note(&h); nvmtl_pcache_tick(140 * S);
    assert(!exists(file) && atomic_load(&g_nvs[NVS_PC_HIT]) == 1);
    nvmtl_pcache_note(&m); nvmtl_pcache_tick(141 * S);   /* a compile, 41 s after the start: saved */
    assert(exists(file) && atomic_load(&g_nvs[NVS_PC_SAVE]) == 1 && atomic_load(&g_nvs[NVS_PC_MISS]) == 1);
    nvmtl_pcache_note(&m); nvmtl_pcache_tick(150 * S);   /* dirty again, 9 s after the save: waits */
    assert(atomic_load(&g_nvs[NVS_PC_SAVE]) == 1);
    nvmtl_pcache_tick(172 * S);
    assert(atomic_load(&g_nvs[NVS_PC_SAVE]) == 2 && atomic_load(&g_nvs[NVS_PC_SAVE_B]) == 2000);
    printf("PASS: first start: saved after a compile, every 30 s at most, not for hits\n");

    /* next start: the driver gets the saved bytes; the marker stands for a minute */
    start(500 * S);
    assert(g_init_n == 1000 && !memcmp(g_init, g_blob, 1000) && g_pc.loaded == 1000 && exists(mark));
    nvmtl_pcache_tick(530 * S); assert(exists(mark));
    nvmtl_pcache_tick(561 * S); assert(!exists(mark));
    assert(count("pcache: ON") == 2);
    printf("PASS: next start: the saved pipelines handed to the driver, the crash marker gone after a minute\n");

    /* a start that dies within the minute: the next one drops the file */
    start(700 * S); assert(exists(mark));
    start(800 * S);
    assert(g_init_n == 0 && !exists(file) && !exists(mark) && count("died within a minute") == 1);
    printf("PASS: died within a minute of loading: the next start drops the file and compiles again\n");

    /* another driver build: the file is not used */
    start(900 * S); nvmtl_pcache_note(&m); nvmtl_pcache_tick(931 * S); assert(exists(file));
    struct utimbuf ut = { 1000, 1000 }; utime(icd, &ut);
    start(1000 * S);
    assert(g_init_n == 0 && !exists(file) && count("made with another RADV") == 1);
    printf("PASS: a file from another RADV: not used, removed\n");

    /* a damaged file */
    start(1100 * S); nvmtl_pcache_note(&m); nvmtl_pcache_tick(1131 * S); assert(exists(file));
    f = fopen(file, "r+b"); fseek(f, sizeof(struct nvpc_hdr) + 10, SEEK_SET); fputc(0x55 ^ g_blob[10], f); fclose(f);
    start(1200 * S);
    assert(g_init_n == 0 && !exists(file) && count("cut short or damaged") == 1);
    printf("PASS: a damaged file: not used, removed\n");

    /* P1: a file made with other settings (the environment hash in its header differs): not used, removed */
    start(1250 * S); nvmtl_pcache_note(&m); nvmtl_pcache_tick(1281 * S); assert(exists(file));
    { struct nvpc_hdr hh; f = fopen(file, "r+b"); assert(fread(&hh, sizeof hh, 1, f) == 1); hh.env ^= 1; fseek(f, 0, SEEK_SET);
      fwrite(&hh, sizeof hh, 1, f); fclose(f); }
    start(1290 * S);
    assert(g_init_n == 0 && !exists(file) && count("made with other settings") == 1);
    printf("PASS: a file made with other settings: not used, removed\n");

    /* the driver refuses the data: an empty cache instead */
    start(1300 * S); nvmtl_pcache_note(&m); nvmtl_pcache_tick(1331 * S);
    g_refuse_data = 1; g_creates = 0;
    start(1400 * S);
    assert(nvmtl_pcache_get() && g_creates == 2 && g_pc.loaded == 0 && count("refused") == 1);
    g_refuse_data = 0;
    printf("PASS: data the driver refuses: the start goes on with an empty cache\n");

    /* past the cap: the file goes, no more saves */
    start(1500 * S); nvmtl_pcache_note(&m); g_report_n = NVPC_MAX_BYTES + 1;
    const unsigned long long saves = atomic_load(&g_nvs[NVS_PC_SAVE]);
    nvmtl_pcache_tick(1531 * S);
    assert(!exists(file) && atomic_load(&g_pc.full) && atomic_load(&g_nvs[NVS_PC_SAVE]) == saves);
    nvmtl_pcache_note(&m); nvmtl_pcache_tick(1600 * S); assert(atomic_load(&g_nvs[NVS_PC_SAVE]) == saves);
    g_report_n = 0;
    printf("PASS: a cache past %u MB: file removed, no more saves this start\n", NVPC_MAX_BYTES >> 20);

    /* the cache grows between the size call and the data call */
    start(1700 * S); nvmtl_pcache_note(&m); g_grow = 70000; g_blob_n = 1000;
    nvmtl_pcache_tick(1731 * S);
    start(1800 * S); assert(g_init_n == 71000);
    printf("PASS: grown between the two calls: asked again, the whole cache saved\n");

    /* a failed write keeps it dirty for the next try */
    start(1900 * S); nvmtl_pcache_note(&m);
    snprintf(g_pc.path, sizeof g_pc.path, "%snope/x.bin", dir);
    nvmtl_pcache_tick(1931 * S);
    assert(count("writing") == 1 && atomic_load(&g_pc.dirty) && !atomic_load(&g_pc.saving));
    printf("PASS: a failed write: logged, tried again at the next save\n");

    /* who gets the caches: WindowServer, or anyone with NVMTL_PCACHE=1; nobody with NVMTL_PCACHE=0 */
    unsetenv("NVMTL_PCACHE"); assert(nvpc_wanted("WindowServer") && !nvpc_wanted("Dock") && !nvpc_wanted(NULL));
    setenv("NVMTL_PCACHE", "1", 1); assert(nvpc_wanted("Dock") && nvpc_wanted("WindowServer"));
    setenv("NVMTL_PCACHE", "0", 1); assert(!nvpc_wanted("WindowServer") && !nvpc_wanted("Dock"));
    unsetenv("NVMTL_PCACHE");
    printf("PASS: on in WindowServer by default, elsewhere with NVMTL_PCACHE=1, nowhere with NVMTL_PCACHE=0\n");

    /* the settings hash: order does not matter; a switch of the plugin, the translator or RADV changes it; unrelated
       variables and the caches' own switches do not */
    { char *a[] = { "NVMTL_FOO=1", "RADV_DEBUG=x", "HOME=/a", NULL }, *b[] = { "HOME=/b", "RADV_DEBUG=x", "NVMTL_FOO=1", "NVMTL_PCACHE=1", "NVMTL_LOWCACHE_OFF=1", NULL };
      char *c[] = { "NVMTL_FOO=2", "RADV_DEBUG=x", NULL }, *d[] = { "NVMTL_FOO=1", "RADV_DEBUG=y", NULL }, *e[] = { "NVMTL_FOO=1", "RADV_DEBUG=x", "ACO_DEBUG=z", NULL };
      const uint64_t ha = nvpc_env_hash_of(a);
      assert(ha == nvpc_env_hash_of(b) && ha != nvpc_env_hash_of(c) && ha != nvpc_env_hash_of(d) && ha != nvpc_env_hash_of(e)); }
    printf("PASS: settings hash: order-free, changes with NVMTL_/RADV_/ACO_ switches, not with HOME or the cache switches\n");

    /* switched off */
    memset(&g_pc, 0, sizeof g_pc); nvmtl_pcache_setup((VkDevice)(uintptr_t)1, dir, "x", icd, 0, 0);
    assert(nvmtl_pcache_get() == VK_NULL_HANDLE && g_pc.state == -1);
    printf("PASS: no cache handed out when off\n");

    /* the lowered-shader file */
    /* header, five OpCapability Shader, an OpNop: 16 words that walk to the end */
    uint32_t spv[16] = { 0x07230203u, 0x00010500u, 0, 40, 0, 0x00020011u, 1, 0x00020011u, 1, 0x00020011u, 1, 0x00020011u, 1,
                         0x00020011u, 1, 0x00010000u }, info[4] = { 1, 16, 0, 3 }, got[4];
    unsigned char buf[sizeof(struct nvlw_hdr) + sizeof spv]; const void *s; size_t sn;
    assert(nvlw_size(sizeof spv) == sizeof buf);
    nvlw_pack(buf, info, spv, sizeof spv);
    assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) == 0 && sn == sizeof spv && !memcmp(s, spv, sn) && !memcmp(got, info, sizeof got));
    assert(nvlw_unpack(buf, sizeof buf - 4, got, &s, &sn) != 0);                 /* cut short */
    buf[sizeof buf - 1] ^= 1; assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) != 0); buf[sizeof buf - 1] ^= 1;   /* damaged */
    /* checksummed but not a sound module: an instruction running past the end, a zero word count, an id bound of 0 */
    spv[15] = 0x00020000u; nvlw_pack(buf, info, spv, sizeof spv); assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) != 0);
    spv[15] = 0x00000000u; nvlw_pack(buf, info, spv, sizeof spv); assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) != 0);
    spv[15] = 0x00010000u; spv[3] = 0; nvlw_pack(buf, info, spv, sizeof spv); assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) != 0);
    spv[3] = 40; nvlw_pack(buf, info, spv, sizeof spv); assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) == 0);
    spv[0] = 0; nvlw_pack(buf, info, spv, sizeof spv); assert(nvlw_unpack(buf, sizeof buf, got, &s, &sn) != 0);   /* not SPIR-V */
    printf("PASS: lowered-shader file: round trip; cut short, damaged, not SPIR-V, past its end, zero-length op, bound 0 refused\n");
    char cmd[300]; snprintf(cmd, sizeof cmd, "rm -rf %s", dir); if (system(cmd)) {}
    printf("test_nvmtl_pcache: all passed\n");
    return 0;
}
