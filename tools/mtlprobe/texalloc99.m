#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

int main(void) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) { fprintf(stderr, "STOP: no Metal device\n"); return 1; }
        printf("device=%s recycle_env=%s; allocation-only, no command queues or GPU submissions\n",
               device.name.UTF8String, getenv("NVMTL_TEX_RECYCLE") ?: "unset");
        puts("Buffers and images need not use identical placement/layout paths; compare as diagnostics, not equivalent work.");
        const NSUInteger edges[] = {64, 256, 512, 1024, 1536, 2048};
        for (unsigned pass = 0; pass < 2; pass++) {
            for (unsigned kind = 0; kind < 3; kind++) {
                for (unsigned s = 0; s < sizeof(edges)/sizeof(edges[0]); s++) {
                    NSUInteger base = edges[s];
                    for (unsigned i = 0; i < 12; i++) {
                        @autoreleasepool {
                            NSUInteger w = base + (pass ? i % 4 : 0), h = base;
                            NSUInteger bytes = w * h * 4;
                            double begin = now(), created, released;
                            __attribute__((objc_precise_lifetime)) id resource = nil;
                            if (kind == 0) {
                                MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:w height:h mipmapped:NO];
                                d.storageMode = MTLStorageModePrivate;
                                d.usage = MTLTextureUsageShaderRead | MTLTextureUsageRenderTarget;
                                resource = [device newTextureWithDescriptor:d];
                            } else {
                                resource = [device newBufferWithLength:bytes options:kind == 1 ? MTLResourceStorageModePrivate : MTLResourceStorageModeShared];
                            }
                            created = now();
                            if (!resource) {
                                printf("FAIL pass=%u kind=%u w=%lu h=%lu bytes=%lu create_ms=%.6f\n", pass, kind, (unsigned long)w, (unsigned long)h, (unsigned long)bytes, (created-begin)*1000);
                                return 2;
                            }
                            resource = nil;
                            released = now();
                            printf("sample pass=%u shape=%s kind=%s i=%u w=%lu h=%lu nominal_bytes=%lu create_ms=%.6f release_ms=%.6f begin_monotonic_s=%.9f end_monotonic_s=%.9f\n",
                                   pass, pass ? "varying" : "fixed", kind == 0 ? "texture_private" : kind == 1 ? "buffer_private" : "buffer_shared", i,
                                   (unsigned long)w, (unsigned long)h, (unsigned long)bytes,
                                   (created-begin)*1000, (released-created)*1000, begin, released);
                        }
                    }
                }
            }
        }
        puts("DONE; release_ms measures dropping the strong reference, not guaranteed physical memory reclamation.");
    }
    return 0;
}
