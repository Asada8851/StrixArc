// surfkeep_test: the plugin's IOSurface wrapper tables (src/nmplugin/nvmtl_surface_keep.h) on the Mac, with real
// IOSurfaces and a stand-in NVMTLTexture that has the ivars the header reads. Foundation's hashing is what is under test,
// so this runs on macOS (go.sh runs it before installing a plugin build; exit status 0 = passed):
//  - keys: equal for equal wrappers, different when any field differs, and spread (an NSArray key hashed to its count);
//  - the weak cache finds an entry by an equal key built afresh;
//  - the keep table: an entry stays while the application holds its surface, goes at the next insert once only the
//    backings hold it (both entries of a surface with two planes), a wrapper with no surface goes, the same key replaces;
//  - the cost of an insert with 1000 live surfaces, against the NSArray-keyed table it replaces.
#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceRef.h>
#import <objc/runtime.h>
#include <stdatomic.h>
#include <mach/mach_time.h>

typedef NSUInteger MTLPixelFormat;
typedef NSUInteger MTLResourceOptions;
typedef struct { uint32_t w, h, bpp; } nvk_image;
@interface NVMTLTexture : NSObject { @public nvk_image _i; IOSurfaceRef _surf; BOOL _surfOwned; BOOL _hostOn; }
@end
@implementation NVMTLTexture
- (void)dealloc { if (_surf && _surfOwned) CFRelease(_surf); }
@end
static unsigned g_logged;
static void nvlog(const char *fmt, ...) { (void)fmt; g_logged++; }
static _Atomic unsigned long g_surface_keep_n;
#define NVS_TIME(k) (void)0
#include "nvmtl_surface_keep.h"

static int fails;
// the condition in a pool of its own: a lookup's autoreleased result must not keep a backing alive past the check
#define CHECK(what, cond) do { BOOL ok_; @autoreleasepool { ok_ = (cond); } \
    if (ok_) printf("PASS: %s\n", what); else { printf("FAIL: %s\n", what); fails++; } } while (0)

static IOSurfaceRef surface(int w, int h) {
    return IOSurfaceCreate((__bridge CFDictionaryRef)@{ (id)kIOSurfaceWidth: @(w), (id)kIOSurfaceHeight: @(h),
                                                       (id)kIOSurfaceBytesPerElement: @4, (id)kIOSurfacePixelFormat: @((uint32_t)'BGRA') });
}
// a backing for one plane of `s`: retains the surface as the plugin's wrappers do
static NVMTLTexture *backing(IOSurfaceRef s, uint32_t w, uint32_t h, BOOL host) {
    NVMTLTexture *t = [NVMTLTexture new];
    t->_i = (nvk_image){ w, h, 4 }; t->_hostOn = host;
    if (s) { t->_surf = (IOSurfaceRef)CFRetain(s); t->_surfOwned = YES; }
    return t;
}
static NSDictionary *keepTable(id dev) { return objc_getAssociatedObject(dev, &nvmtl_surface_keep_key); }
static double ms(uint64_t t) { static mach_timebase_info_data_t tb; if (!tb.denom) mach_timebase_info(&tb); return (double)t * tb.numer / tb.denom / 1e6; }

// the table this replaces (NVMTLDevice.m before W2a): NSArray keys, three walks with a lookup per entry
static void old_keep(NSMutableDictionary *keep, NSArray *key, NVMTLTexture *t) {
    CFMutableDictionaryRef held = CFDictionaryCreateMutable(NULL, 0, NULL, NULL);
    for (NSArray *k in keep) { NVMTLTexture *b = keep[k];
        if (b->_surf && b->_surfOwned) CFDictionarySetValue(held, b->_surf, (const void *)((uintptr_t)CFDictionaryGetValue(held, b->_surf) + 1)); }
    for (NSArray *k in keep.allKeys) { NVMTLTexture *b = keep[k];
        const CFIndex mine = b->_surf ? (CFIndex)(uintptr_t)CFDictionaryGetValue(held, b->_surf) : 0;
        if (!b->_surf || CFGetRetainCount(b->_surf) <= (mine > 1 ? mine : 1)) [keep removeObjectForKey:k]; }
    CFRelease(held);
    keep[key] = t;
    unsigned long long priv = 0; unsigned host = 0;
    for (NSArray *k in keep) { NVMTLTexture *b = keep[k]; if (b->_hostOn) host++; else priv += (unsigned long long)b->_i.w * b->_i.h * 4; }
    (void)priv; (void)host;
}

int main(void) { @autoreleasepool {
    // keys
    IOSurfaceRef a = surface(256, 128), b = surface(256, 128);
    NSData *k1 = nvmtl_surface_key(a, 0, 256, 128, 80, 0, NO), *k1b = nvmtl_surface_key(a, 0, 256, 128, 80, 0, NO);
    CHECK("equal wrappers: equal keys, equal hashes", [k1 isEqual:k1b] && k1.hash == k1b.hash);
    NSArray *other = @[ nvmtl_surface_key(b, 0, 256, 128, 80, 0, NO), nvmtl_surface_key(a, 1, 256, 128, 80, 0, NO),
                        nvmtl_surface_key(a, 0, 255, 128, 80, 0, NO), nvmtl_surface_key(a, 0, 256, 127, 80, 0, NO),
                        nvmtl_surface_key(a, 0, 256, 128, 81, 0, NO), nvmtl_surface_key(a, 0, 256, 128, 80, 16, NO),
                        nvmtl_surface_key(a, 0, 256, 128, 80, 0, YES) ];
    BOOL anyEqual = NO; for (NSData *k in other) anyEqual |= [k isEqual:k1];
    CHECK("any field different: a different key", !anyEqual);
    NSMutableSet *hashes = [NSMutableSet new];
    for (uint32_t id = 1; id <= 2000; id++) {
        const struct nvmtl_surface_key_bytes kb = { id, 0, 1024, 768, 80, 0, 0 };
        [hashes addObject:@([NSData dataWithBytes:&kb length:sizeof kb].hash)];
    }
    CHECK("2000 surfaces: their keys hash apart (an NSArray key: 1 hash)", hashes.count >= 1990);
    printf("   distinct hashes: %lu of 2000; NSArray key hash: %lu\n", (unsigned long)hashes.count,
           (unsigned long)@[@1, @2, @3, @4, @5, @6, @7].hash);

    // the weak cache (newTextureWithDescriptor:iosurface:plane:)
    NSMapTable *cache = [NSMapTable strongToWeakObjectsMapTable];
    NVMTLTexture *ta = backing(a, 256, 128, NO);
    [cache setObject:ta forKey:k1];
    CHECK("weak cache: found by an equal key built afresh", [cache objectForKey:nvmtl_surface_key(a, 0, 256, 128, 80, 0, NO)] == ta);

    // the keep table
    NSObject *dev = [NSObject new];
    @autoreleasepool { nvmtl_surface_keep(dev, k1, ta); }
    ta = nil;
    IOSurfaceRef c = surface(64, 64);
    @autoreleasepool { nvmtl_surface_keep(dev, nvmtl_surface_key(c, 0, 64, 64, 80, 0, NO), backing(c, 64, 64, YES)); }
    CHECK("an entry stays while the application holds its surface", keepTable(dev).count == 2 && keepTable(dev)[k1]);
    CFRelease(a); a = NULL;   // the application lets surface a go: only the backing holds it
    IOSurfaceRef d = surface(64, 64);
    @autoreleasepool { nvmtl_surface_keep(dev, nvmtl_surface_key(d, 0, 64, 64, 80, 0, NO), backing(d, 64, 64, NO)); }
    CHECK("...and goes at the next insert once only its backing holds it", keepTable(dev).count == 2 && !keepTable(dev)[k1]);
    CHECK("the weak cache entry went with it", [cache objectForKey:k1] == nil);
    IOSurfaceRef v = surface(128, 64);   // two entries on one surface, as for a 2-plane video frame
    @autoreleasepool {
        nvmtl_surface_keep(dev, nvmtl_surface_key(v, 0, 128, 64, 10, 0, NO), backing(v, 128, 64, NO));
        nvmtl_surface_keep(dev, nvmtl_surface_key(v, 1, 64, 32, 30, 0, NO), backing(v, 64, 32, NO));
    }
    CHECK("both planes stay while the application holds the surface", keepTable(dev).count == 4);
    CFRelease(v); v = NULL;
    IOSurfaceRef e = surface(64, 64);
    @autoreleasepool { nvmtl_surface_keep(dev, nvmtl_surface_key(e, 0, 64, 64, 80, 0, NO), backing(e, 64, 64, NO)); }
    CHECK("...and both go once only their two backings hold it", keepTable(dev).count == 3);
    NSData *ke = nvmtl_surface_key(e, 0, 64, 64, 80, 0, NO);
    NVMTLTexture *te2 = backing(e, 64, 64, NO);
    @autoreleasepool { nvmtl_surface_keep(dev, ke, te2); }
    CHECK("the same key replaces its entry", keepTable(dev).count == 3 && keepTable(dev)[ke] == te2);
    NVMTLTexture *nosurf = backing(NULL, 8, 8, NO);
    @autoreleasepool {
        nvmtl_surface_keep(dev, [@"x" dataUsingEncoding:NSUTF8StringEncoding], nosurf);
        nvmtl_surface_keep(dev, nvmtl_surface_key(c, 0, 32, 32, 80, 0, NO), backing(c, 32, 32, NO));
    }
    CHECK("a wrapper without a surface goes at the next insert", keepTable(dev).count == 4 && !keepTable(dev)[[@"x" dataUsingEncoding:NSUTF8StringEncoding]]);
    CHECK("the entry count for stats10, and the log line for the first inserts", atomic_load(&g_surface_keep_n) == 4 && g_logged >= 6);

    // cost with 1000 live surfaces (the application holds them all, so nothing is dropped); the old table is filled
    // directly and only its last 20 inserts are timed (each takes tens of ms there)
    enum { N = 1000, LAST = 20 };
    IOSurfaceRef live[N];
    for (int i = 0; i < N; i++) live[i] = surface(64, 64);
    NSObject *dev2 = [NSObject new]; NSMutableDictionary *old = [NSMutableDictionary new];
    uint64_t tNew = 0, tNewLast = 0, tOldLast = 0;
    for (int i = 0; i < N; i++) @autoreleasepool {
        NVMTLTexture *t = backing(live[i], 64, 64, NO), *t2 = backing(live[i], 64, 64, NO);
        NSArray *oldKey = @[@(IOSurfaceGetID(live[i])), @0, @64, @64, @80, @0, @NO];
        uint64_t t0 = mach_absolute_time();
        nvmtl_surface_keep(dev2, nvmtl_surface_key(live[i], 0, 64, 64, 80, 0, NO), t);
        uint64_t t1 = mach_absolute_time();
        tNew += t1 - t0;
        if (i < N - LAST) { old[oldKey] = t2; continue; }
        old_keep(old, oldKey, t2);
        tNewLast += t1 - t0; tOldLast += mach_absolute_time() - t1;
    }
    printf("   %d inserts with all surfaces live: this table %.1f ms in all, the last %d %.3f ms each; the NSArray-keyed one %.3f ms each\n",
           N, ms(tNew), LAST, ms(tNewLast) / LAST, ms(tOldLast) / LAST);
    CHECK("1000 live surfaces: all kept", keepTable(dev2).count == N && old.count == N);
    CHECK("an insert at 1000 entries under 1 ms", ms(tNewLast) / LAST < 1.0);
    CHECK("faster than the NSArray-keyed table by 10x or more", tNewLast * 10 <= tOldLast);
    for (int i = 0; i < N; i++) CFRelease(live[i]);
    CFRelease(b); CFRelease(c); CFRelease(d); CFRelease(e);
    printf("surfkeep_test: %s\n", fails ? "FAILED" : "PASS");
    return fails ? 1 : 0;
} }
