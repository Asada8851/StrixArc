/* test_nvmtl_spirv_mask: nvmtl_spirv_mask.h on small hand-made modules, and with a folder argument on real shaders (*.spv, the
 * lowered ones with their cache header): how many have a mask, how many bindings. */
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <sys/stat.h>
#define NVMTL_ADDRESS_BINDING 192
#define NVMTL_ADDRESS_BINDING_NUMBER 640
#define NVMTL_STEX_BINDING_NUMBER 480
#define NVMTL_NSTEX 128
#include "../src/nmplugin/nvmtl_spirv_mask.h"

static uint32_t mod[64]; static size_t nm;
static void begin(void) { uint32_t h[5] = { 0x07230203u, 0x00010300u, 0, 100, 0 }; memcpy(mod, h, sizeof h); nm = 5; }
static void deco(uint32_t id, uint32_t set, uint32_t b) {
    mod[nm++] = (4u << 16) | 71; mod[nm++] = id; mod[nm++] = 34; mod[nm++] = set;
    mod[nm++] = (4u << 16) | 71; mod[nm++] = id; mod[nm++] = 33; mod[nm++] = b;
}
static long scanned, withmask, sumbits, maxbits;
static void scan(const char *dir) {
    DIR *d = opendir(dir); struct dirent *e; char path[1200];
    if (!d) return;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        snprintf(path, sizeof path, "%s/%s", dir, e->d_name);
        struct stat st; if (stat(path, &st)) continue;
        if (S_ISDIR(st.st_mode)) { scan(path); continue; }
        if (!strstr(e->d_name, ".spv") || !st.st_size) continue;
        FILE *f = fopen(path, "rb"); if (!f) continue;
        uint32_t *b = malloc((size_t)st.st_size + 4);
        size_t got = b ? fread(b, 1, (size_t)st.st_size, f) : 0; fclose(f);
        size_t at = (size_t)-1;
        for (size_t o = 0; o < 1024 && (o + 1) * 4 <= got; o++) if (b[o] == 0x07230203u) { at = o; break; }
        if (at != (size_t)-1) {
            uint64_t m[4]; scanned++;
            if (nvmtl_spirv_bmask(b + at, got - at * 4, m)) {
                long bits = 0; for (int k = 0; k < 4; k++) bits += __builtin_popcountll(m[k]);
                withmask++; sumbits += bits; if (bits > maxbits) maxbits = bits;
            }
        }
        free(b);
    }
    closedir(d);
}
int main(int argc, char **argv) {
    uint64_t m[4];
    begin(); deco(1, 0, 3); deco(2, 0, 40); deco(3, 0, 640);
    assert(nvmtl_spirv_bmask(mod, nm * 4, m) == 1 && m[0] == ((1ull << 3) | (1ull << 40)) && m[3] == (1ull << 0));
    printf("PASS: the stage's own buffer, texture and address table\n");
    begin(); deco(1, 0, 40); deco(2, 2, 0); deco(3, 3, 192); deco(4, 3, 193);
    assert(nvmtl_spirv_bmask(mod, nm * 4, m) == 1 && m[0] == (1ull << 40) && !m[1] && !m[2] && !m[3]);
    printf("PASS: the heap (set 2) and framebuffer fetch (set 3) are not the stage's: a mask, without them\n");
    begin(); deco(1, 0, 200);
    assert(nvmtl_spirv_bmask(mod, nm * 4, m) == 0);
    printf("PASS: a binding of the stage's own outside its bands: no mask\n");
    begin(); deco(1, 0, 481);
    assert(nvmtl_spirv_bmask(mod, nm * 4, m) == 1);
    printf("PASS: storage textures have their own band\n");
    assert(nvmtl_spirv_bmask(NULL, 0, m) == 0 && nvmtl_spirv_bmask(mod, 8, m) == 0);
    mod[0] = 1; assert(nvmtl_spirv_bmask(mod, nm * 4, m) == 0);
    printf("PASS: not SPIR-V: no mask\n");
    if (argc > 1) { scan(argv[1]); printf("%s: %ld shaders, %ld with a mask, %.1f bindings on average, %ld at most\n", argv[1], scanned, withmask, withmask ? (double)sumbits / (double)withmask : 0.0, maxbits); }
    printf("test_nvmtl_spirv_mask: all passed\n");
    return 0;
}
