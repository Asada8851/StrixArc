// hostimport_probe: which kinds of process memory PhxBringup takes as a host import (PHXN_SEL_BOIMPORTHOST: the kext
// wires the pages with IOMemoryDescriptor::withAddressRange + prepare(kIODirectionInOut) for the GPU to use in place).
// The Metal plugin imports the memory of newBufferWithBytesNoCopy this way; where the kext refuses, the plugin keeps a
// copy and copies the whole buffer at every submission - WindowServer had such buffers (W0, round 61). Each case: what
// the VM system says about the memory (protection / maximum protection, shared), then the kext's answer.
// Build: clang -O2 -I../../src/phxbringup -o hostimport_probe hostimport_probe.c -framework IOKit -framework IOSurface
//        -framework CoreFoundation
#include <IOKit/IOKitLib.h>
#include <assert.h>   /* static_assert in PhxNativeABI.h */
#include <IOSurface/IOSurfaceRef.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "PhxNativeABI.h"

static io_connect_t conn;
#define SZ (64u << 10)

static void region(const void *p, char *out, size_t n)
{
   mach_vm_address_t a = (mach_vm_address_t)(uintptr_t)p; mach_vm_size_t sz = 0; mach_port_t obj = MACH_PORT_NULL;
   vm_region_basic_info_data_64_t bi; mach_msg_type_number_t c = VM_REGION_BASIC_INFO_COUNT_64;
   if (mach_vm_region(mach_task_self(), &a, &sz, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&bi, &c, &obj)) { snprintf(out, n, "?"); return; }
   snprintf(out, n, "prot %c%c%c max %c%c%c shared %d", bi.protection & VM_PROT_READ ? 'r' : '-', bi.protection & VM_PROT_WRITE ? 'w' : '-',
            bi.protection & VM_PROT_EXECUTE ? 'x' : '-', bi.max_protection & VM_PROT_READ ? 'r' : '-',
            bi.max_protection & VM_PROT_WRITE ? 'w' : '-', bi.max_protection & VM_PROT_EXECUTE ? 'x' : '-', bi.shared);
}
static int refused;
static void probe(const char *what, void *p, size_t size)
{
   char r[96]; region(p, r, sizeof r);
   if (!p || p == MAP_FAILED) { printf("  %-34s could not set it up\n", what); return; }
   uint64_t in[4] = {(uint64_t)(uintptr_t)p, size, 0, 0}, out[4] = {0}; uint32_t on = 4;
   kern_return_t kr = IOConnectCallScalarMethod(conn, PHXN_SEL_BOIMPORTHOST, in, 4, out, &on);
   printf("  %-34s %-34s -> %s", what, r, kr ? "REFUSED" : "taken");
   if (kr) { printf(" 0x%x (%s)\n", kr, mach_error_string(kr)); refused++; return; }
   printf(" (handle %llu)\n", (unsigned long long)out[0]);
   uint64_t fin[1] = {out[0]}; IOConnectCallScalarMethod(conn, PHXN_SEL_BOFREE, fin, 1, NULL, NULL);
}

int main(void)
{
   io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("PhxBringup"));
   if (!svc || IOServiceOpen(svc, mach_task_self(), PHXN_UC_TYPE, &conn)) { printf("FAIL: cannot open PhxBringup\n"); return 1; }
   uint64_t hin[2] = {PHXN_ABI_VERSION, 0}, hout[4]; uint32_t hn = 4;
   if (IOConnectCallScalarMethod(conn, PHXN_SEL_HELLO, hin, 2, hout, &hn)) { printf("FAIL: HELLO\n"); return 1; }
   printf("hostimport_probe: %u KiB each\n", SZ >> 10);

   void *a = NULL; posix_memalign(&a, 4096, SZ); if (a) memset(a, 1, SZ);
   probe("malloc'd, written (rw)", a, SZ);
   void *b = mmap(NULL, SZ, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
   if (b != MAP_FAILED) { memset(b, 2, SZ); mprotect(b, SZ, PROT_READ); }
   probe("anonymous, written, then read-only", b, SZ);
   void *c = mmap(NULL, SZ, PROT_READ, MAP_ANON | MAP_PRIVATE, -1, 0);
   probe("anonymous read-only, never written", c, SZ);
   void *d = mmap(NULL, SZ, PROT_READ | PROT_WRITE, MAP_ANON | MAP_SHARED, -1, 0);
   if (d != MAP_FAILED) memset(d, 3, SZ);
   probe("shared anonymous (rw)", d, SZ);
   if (d != MAP_FAILED) mprotect(d, SZ, PROT_READ);
   probe("shared anonymous, then read-only", d, SZ);
   // read-only with the maximum protection lowered too: what memory mapped read-only from another task looks like
   vm_address_t e = 0;
   if (!vm_allocate(mach_task_self(), &e, SZ, VM_FLAGS_ANYWHERE)) { memset((void *)e, 4, SZ);
      vm_protect(mach_task_self(), e, SZ, TRUE, VM_PROT_READ); vm_protect(mach_task_self(), e, SZ, FALSE, VM_PROT_READ); }
   probe("vm_allocate, max protection r--", (void *)e, SZ);
   char path[] = "/tmp/hostimport_probe.XXXXXX"; int fd = mkstemp(path);
   if (fd >= 0) { unlink(path); char z[4096]; memset(z, 5, sizeof z); for (unsigned i = 0; i < SZ / 4096; i++) write(fd, z, sizeof z); }
   probe("file, shared read-only", fd >= 0 ? mmap(NULL, SZ, PROT_READ, MAP_SHARED, fd, 0) : NULL, SZ);
   probe("file, private read-only", fd >= 0 ? mmap(NULL, SZ, PROT_READ, MAP_PRIVATE, fd, 0) : NULL, SZ);
   probe("file, shared rw", fd >= 0 ? mmap(NULL, SZ, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0) : NULL, SZ);
   probe("this program's code (r-x)", (void *)((uintptr_t)&main & ~(uintptr_t)4095), 4096);
   // an IOSurface's memory, as WindowServer's composited frames (those imports work)
   int w = 256, h = 64, bpe = 4; CFStringRef k[3] = {kIOSurfaceWidth, kIOSurfaceHeight, kIOSurfaceBytesPerElement};
   CFNumberRef v[3] = {CFNumberCreate(NULL, kCFNumberIntType, &w), CFNumberCreate(NULL, kCFNumberIntType, &h), CFNumberCreate(NULL, kCFNumberIntType, &bpe)};
   CFDictionaryRef props = CFDictionaryCreate(NULL, (const void **)k, (const void **)v, 3, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
   IOSurfaceRef s = IOSurfaceCreate(props);
   if (s) { IOSurfaceLock(s, 0, NULL); probe("IOSurface, locked", IOSurfaceGetBaseAddress(s), (IOSurfaceGetAllocSize(s) + 4095) & ~(size_t)4095); IOSurfaceUnlock(s, 0, NULL); }
   void *u = malloc(SZ + 64); probe("malloc'd, not page-aligned", (char *)u + 16, SZ);
   printf("hostimport_probe: %d case(s) refused\n", refused);
   IOServiceClose(conn);
   return 0;
}
