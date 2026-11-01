/* Host test bench (Linux): no IOSurface here; hostimport_probe skips its IOSurface case (IOSurfaceCreate gives NULL). */
#ifndef BENCH_IOSURFACE_H
#define BENCH_IOSURFACE_H
#include <stddef.h>
typedef void *IOSurfaceRef, *CFStringRef, *CFNumberRef;   /* CFDictionaryRef: IOKitLib.h's */
#define kIOSurfaceWidth NULL
#define kIOSurfaceHeight NULL
#define kIOSurfaceBytesPerElement NULL
#define kCFNumberIntType 9
static const int kCFTypeDictionaryKeyCallBacks, kCFTypeDictionaryValueCallBacks;
static inline CFNumberRef CFNumberCreate(void *a, int t, const void *v) { (void)a; (void)t; (void)v; return NULL; }
static inline CFDictionaryRef CFDictionaryCreate(void *a, const void **k, const void **v, int n, const void *kc, const void *vc)
{ (void)a; (void)k; (void)v; (void)n; (void)kc; (void)vc; return NULL; }
static inline IOSurfaceRef IOSurfaceCreate(CFDictionaryRef p) { (void)p; return NULL; }
static inline int IOSurfaceLock(IOSurfaceRef s, int o, void *x) { (void)s; (void)o; (void)x; return 0; }
static inline int IOSurfaceUnlock(IOSurfaceRef s, int o, void *x) { (void)s; (void)o; (void)x; return 0; }
static inline void *IOSurfaceGetBaseAddress(IOSurfaceRef s) { (void)s; return NULL; }
static inline size_t IOSurfaceGetAllocSize(IOSurfaceRef s) { (void)s; return 0; }
#endif
