/* Linux stand-in for <mach/mach_vm.h>: just what nvmtl_stats.h uses, for tests/test_nvmtl_stats.c */
#pragma once
#include <stdint.h>
typedef int kern_return_t; typedef unsigned mach_port_t; typedef uint64_t mach_vm_address_t, mach_vm_size_t;
typedef unsigned mach_msg_type_number_t; typedef int *vm_region_info_t; typedef int vm_prot_t;
#define MACH_PORT_NULL 0
#define VM_PROT_READ 1
#define VM_PROT_WRITE 2
#define VM_PROT_EXECUTE 4
#define VM_REGION_BASIC_INFO_64 9
#define VM_REGION_EXTENDED_INFO 13
typedef struct { vm_prot_t protection, max_protection; unsigned inheritance; int shared, reserved; uint64_t offset;
                 int behavior; unsigned short user_wired_count; } vm_region_basic_info_data_64_t;
typedef struct { vm_prot_t protection; unsigned user_tag, pages_resident, pages_shared_now_private, pages_swapped_out,
                 pages_dirtied, ref_count, shadow_depth; unsigned char external_pager, share_mode; unsigned pages_reusable; } vm_region_extended_info_data_t;
#define VM_REGION_BASIC_INFO_COUNT_64 ((mach_msg_type_number_t)(sizeof(vm_region_basic_info_data_64_t) / sizeof(int)))
#define VM_REGION_EXTENDED_INFO_COUNT ((mach_msg_type_number_t)(sizeof(vm_region_extended_info_data_t) / sizeof(int)))
mach_port_t mach_task_self(void);
kern_return_t mach_vm_region(mach_port_t, mach_vm_address_t *, mach_vm_size_t *, int, vm_region_info_t, mach_msg_type_number_t *, mach_port_t *);
