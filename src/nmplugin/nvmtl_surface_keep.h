// nvmtl_surface_keep.h: the device's tables of IOSurface wrappers - the weak cache that lets wrappers of one surface share
// one image, and the keep table that holds each backing as long as the application holds its surface.
// Part of the single translation unit NVMTLDevice.m builds (needs NVMTLTexture's ivars, nvlog and nvmtl_stats.h); the
// Mac-side test tests/surfkeep/surfkeep_test.m includes it with stand-ins for those.

// A wrapper's key: the surface's ID and plane and the view's shape, as bytes. NSData hashes its bytes; an NSArray hashes
// to its element count, so with the 7-number arrays used before every key collided, each lookup walked the whole table
// comparing NSNumbers, and an insert into the keep table (three walks with a lookup per entry) was quadratic - half of
// WindowServer's main thread with a few hundred surfaces (round 63, nvmtl_surface_keep under newTextureWithDescriptor).
struct nvmtl_surface_key_bytes { uint64_t id, plane, w, h, fmt, ropt, fbo; };
static NSData *nvmtl_surface_key(IOSurfaceRef surf, NSUInteger plane, size_t w, size_t h, MTLPixelFormat fmt,
                                 MTLResourceOptions ropt, BOOL fbo) {
    const struct nvmtl_surface_key_bytes k = { IOSurfaceGetID(surf), plane, w, h, (uint64_t)fmt, (uint64_t)ropt, fbo ? 1u : 0u };
    return [NSData dataWithBytes:&k length:sizeof k];
}

static char nvmtl_surface_cache_key, nvmtl_surface_keep_key;
// A surface's backing (a private image, or the surface's own pages imported for the GPU) lives as long as the application
// keeps the surface, not just as long as one of its wrappers: CoreImage makes a new MTLTexture for every pass over a
// pooled IOSurface and lets the previous one go first, and with only the weak cache entry the next pass would get a fresh
// image uploaded from the surface's memory rather than the image the previous pass wrote. CoreAnimation's flatten cache
// does the same every frame, and each new wrapper imported 0.5-4 MB again (wired, GPU-mapped, unmapped, freed: ~2.5 per
// frame, a sixth of WindowServer's frame time, 2026-10-21). The backing holds the surface, so its ID cannot be reused
// while the entry stands; entries whose surface only the backing still holds are dropped at the next insert.
// Called under @synchronized(device).
// "Only the backing holds it" counts the backings: a multi-plane surface has one entry per plane, each retaining the
// surface, so with `<= 1` a video frame's surface (2 planes) was never dropped - every decoder pool's surfaces and their
// private images stayed in WindowServer for good (1.1 GB after six clips, then no GPU memory left: 2026-10-27).
// Two walks over the table, no lookups inside them: one counts the backings per surface, one finds the entries to drop
// and sums what stays for the log line.
static void nvmtl_surface_keep(id dev, NSData *key, NVMTLTexture *t) {
    NVS_TIME(NVS_SKEEP);
    NSMutableDictionary<NSData *, NVMTLTexture *> *keep = objc_getAssociatedObject(dev, &nvmtl_surface_keep_key);
    if (!keep) { keep = [NSMutableDictionary new]; objc_setAssociatedObject(dev, &nvmtl_surface_keep_key, keep, OBJC_ASSOCIATION_RETAIN_NONATOMIC); }
    CFMutableDictionaryRef held = CFDictionaryCreateMutable(NULL, 0, NULL, NULL);   // surface -> entries retaining it
    [keep enumerateKeysAndObjectsUsingBlock:^(NSData *k, NVMTLTexture *b, BOOL *stop) {
        (void)k; (void)stop;
        if (b->_surf && b->_surfOwned) CFDictionarySetValue(held, b->_surf, (const void *)((uintptr_t)CFDictionaryGetValue(held, b->_surf) + 1));
    }];
    NVMTLTexture *replaced = keep[key];   // the entry `t` takes the place of: not counted in what stays
    NSMutableArray<NSData *> *gone = [NSMutableArray new];
    __block unsigned long long priv = 0; __block unsigned host = 0;
    [keep enumerateKeysAndObjectsUsingBlock:^(NSData *k, NVMTLTexture *b, BOOL *stop) {
        (void)stop;
        const CFIndex mine = b->_surf ? (CFIndex)(uintptr_t)CFDictionaryGetValue(held, b->_surf) : 0;
        if (!b->_surf || CFGetRetainCount(b->_surf) <= (mine > 1 ? mine : 1)) { [gone addObject:k]; return; }
        if (b == replaced) return;
        if (b->_hostOn) host++; else priv += (unsigned long long)b->_i.w * b->_i.h * (b->_i.bpp ? b->_i.bpp : 4);
    }];
    CFRelease(held);
    [keep removeObjectsForKeys:gone];
    const unsigned dropped = (unsigned)gone.count;
    keep[key] = t;
    if (t->_hostOn) host++; else priv += (unsigned long long)t->_i.w * t->_i.h * (t->_i.bpp ? t->_i.bpp : 4);
    // logged when it moved: 32 entries or 64 MB of private images since the last line (and the first 16, every 1000th)
    static unsigned long long inserts, droppedAll, lastPriv; static unsigned said; static unsigned long lastN;
    droppedAll += dropped; inserts++;
    const unsigned long n = (unsigned long)keep.count;
    atomic_store_explicit(&g_surface_keep_n, n, memory_order_relaxed);
    if (said < 16 || inserts % 1000 == 0 || (n > lastN ? n - lastN : lastN - n) >= 32
        || (priv > lastPriv ? priv - lastPriv : lastPriv - priv) >= (64ull << 20)) {
        said++; lastN = n; lastPriv = priv;
        nvlog("surface keep: %lu entries (%u on their surface's pages, private images %llu MB), %u dropped now, %llu inserts, %llu dropped in all",
              n, host, priv >> 20, dropped, inserts, droppedAll);
    }
}
