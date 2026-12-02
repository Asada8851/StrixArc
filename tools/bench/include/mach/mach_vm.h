/* Host test bench (Linux): the VM calls hostimport_probe makes, on mmap/mprotect, mach_vm_region read from
 * /proc/self/maps (protection only; Linux has no maximum protection: it is reported equal). */
#ifndef BENCH_MACH_VM_H
#define BENCH_MACH_VM_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
typedef uint64_t mach_vm_address_t, mach_vm_size_t; typedef uintptr_t vm_address_t; typedef unsigned mach_msg_type_number_t;
typedef int *vm_region_info_t; typedef int vm_prot_t;
#define MACH_PORT_NULL 0
#define VM_PROT_READ 1
#define VM_PROT_WRITE 2
#define VM_PROT_EXECUTE 4
#define VM_FLAGS_ANYWHERE 1
#ifndef TRUE
#define TRUE 1
#define FALSE 0
#endif
#define VM_REGION_BASIC_INFO_64 9
typedef struct { vm_prot_t protection, max_protection; unsigned inheritance; int shared; } vm_region_basic_info_data_64_t;
#define VM_REGION_BASIC_INFO_COUNT_64 4
static inline int mach_vm_region(unsigned t, mach_vm_address_t *a, mach_vm_size_t *s, int f, vm_region_info_t i,
                                 mach_msg_type_number_t *n, unsigned *o)
{
   (void)t; (void)f; (void)n; (void)o;
   FILE *m = fopen("/proc/self/maps", "r"); char l[512]; vm_region_basic_info_data_64_t *b = (void *)i;
   while (m && fgets(l, sizeof l, m)) {
      unsigned long lo, hi; char p[5];
      if (sscanf(l, "%lx-%lx %4s", &lo, &hi, p) == 3 && *a >= lo && *a < hi) {
         b->protection = (p[0] == 'r') | (p[1] == 'w') << 1 | (p[2] == 'x') << 2; b->max_protection = b->protection;
         b->shared = p[3] == 's'; *a = lo; *s = hi - lo; fclose(m); return 0; }
   }
   if (m) fclose(m);
   return 1;
}
static inline int vm_allocate(unsigned t, vm_address_t *a, size_t s, int f)
{ (void)t; (void)f; void *p = mmap(NULL, s, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0); if (p == MAP_FAILED) return 1; *a = (vm_address_t)p; return 0; }
static inline int vm_protect(unsigned t, vm_address_t a, size_t s, int setmax, vm_prot_t p)
{ (void)t; (void)setmax; return mprotect((void *)a, s, (p & 1 ? PROT_READ : 0) | (p & 2 ? PROT_WRITE : 0)); }
static inline const char *mach_error_string(int kr) { (void)kr; return "bench"; }
#endif
