/* Test-only CPU-map/diagnostic transport model. Physical overlap is simulated here;
 * the real identity-audit bodies are tested independently by bo_lifecycle_test.py. */
#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "PhxNativeABI.h"
static int mode,pid,active_map,witness,previous;
static unsigned domain,size_index;
static uint8_t *data;
static uint64_t length;
static const uint64_t sizes[]={16384,262144,1048576,4194304,9437184,16777216};
enum {OK,BYTES,AUDIT,NONZERO,CAPTURED,PAGES,PREVIOUS,REUSED,REUSED_NONZERO,REJECT,IDENTITY,SKIP,FIELDS};
static uint64_t stats[2][6][2][FIELDS];
extern kern_return_t __real_IOConnectCallMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,const void*,size_t,uint64_t*,uint32_t*,void*,size_t*);
extern kern_return_t __real_IOConnectCallScalarMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,uint64_t*,uint32_t*);
extern kern_return_t __real_IOConnectMapMemory64(io_connect_t,uint32_t,task_t,mach_vm_address_t*,mach_vm_size_t*,uint32_t);
extern kern_return_t __real_IOConnectUnmapMemory64(io_connect_t,uint32_t,task_t,mach_vm_address_t);
uid_t __wrap_geteuid(void) { return 0; }
int sysctlbyname(const char *name,void *old,size_t *len,void *input,size_t insize) {
    if(!strcmp(name,"debug.phxbo_profile")) {
        char b[32768];int n=snprintf(b,sizeof b,"version=2 pid=%d mode=%d dropped=0 snapshot=non_atomic times=ns\n",pid,mode);
        for(unsigned d=0;d<2;d++)for(unsigned s=0;s<6;s++)for(unsigned op=0;op<2;op++) {
            uint64_t *v=stats[d][s][op];if(!v[OK])continue;
            n+=snprintf(b+n,sizeof b-n,"mode=3 op=%s kind=%s bin_max=%llu create_ok=%llu create_err=0 create_bytes=%llu free_ok=%llu free_err=0 free_bytes=%llu audit_calls=%llu audit_bytes=%llu audit_nonzero=%llu dirty_captured=%llu dirty_pages=%llu dirty_rejected=%llu identity_errors=%llu previous_pages=%llu reused_pages=%llu reused_nonzero=%llu dirty_skipped=%llu\n",
              op?"free":"create",d?"gtt":"vram",(unsigned long long)sizes[s],(unsigned long long)(op?0:v[OK]),(unsigned long long)(op?0:v[BYTES]),
              (unsigned long long)(op?v[OK]:0),(unsigned long long)(op?v[BYTES]:0),(unsigned long long)v[AUDIT],(unsigned long long)(v[AUDIT]*sizes[s]),
              (unsigned long long)v[NONZERO],(unsigned long long)v[CAPTURED],(unsigned long long)v[PAGES],(unsigned long long)v[REJECT],(unsigned long long)v[IDENTITY],
              (unsigned long long)v[PREVIOUS],(unsigned long long)v[REUSED],(unsigned long long)v[REUSED_NONZERO],(unsigned long long)v[SKIP]);
        }
        n+=snprintf(b+n,sizeof b-n,"SNAPSHOT consistent=%d seq_begin=0 seq_end=0 active_before=0 active_after=0\n",!getenv("DIRTY104_UNSTABLE"));
        if(!old){*len=n+1;return 0;}if(*len<(size_t)n+1)return -1;memcpy(old,b,n+1);*len=n+1;return 0;
    }
    int *v=!strcmp(name,"debug.phxbo_profile_mode")?&mode:!strcmp(name,"debug.phxbo_profile_pid")?&pid:NULL;
    if(!v)return -1;
    if(input){assert(insize==sizeof(int));*v=*(int*)input;return 0;}
    assert(old&&len&&*len==sizeof(int));
    *(int*)old=(v==&mode&&getenv("DIRTY104_BUSY")&&pid==0)?1:(v==&pid&&getenv("DIRTY104_REVOKE")?0:*v);*len=sizeof(int);return 0;
}
kern_return_t __wrap_IOConnectCallMethod(io_connect_t c,uint32_t sel,const uint64_t *i,uint32_t n,const void *st,size_t sz,uint64_t *o,uint32_t *on,void *ot,size_t *otn) {
    kern_return_t r=__real_IOConnectCallMethod(c,sel,i,n,st,sz,o,on,ot,otn);
    if(!r&&sel==PHXN_SEL_BOCREATE) {
        const struct phxn_gem_create_in *a=st;assert(!active_map);
        domain=a->domains==PHX_AMDGPU_GEM_DOMAIN_GTT;length=a->bo_size;
        for(size_index=0;size_index<6&&sizes[size_index]!=length;size_index++){}assert(size_index<6);
        witness=mode==3&&pid==getpid();
        if(witness) {
            uint64_t *v=stats[domain][size_index][0];v[OK]++;v[BYTES]+=length;v[AUDIT]++;
            uint64_t pages=length/4096,overlap=getenv("DIRTY104_NO_REUSE")?0:getenv("DIRTY104_PARTIAL")?pages/2:pages;
            v[PREVIOUS]+=previous?pages:0;v[REUSED]+=previous?overlap:0;
            if(getenv("DIRTY104_NONZERO")){v[NONZERO]++;v[REUSED_NONZERO]+=previous?overlap:0;}
            previous=0;
        }
    }
    return r;
}
kern_return_t __wrap_IOConnectCallScalarMethod(io_connect_t c,uint32_t sel,const uint64_t *i,uint32_t n,uint64_t *o,uint32_t *on) {
    if(sel==PHXN_SEL_BOFREE) {
        assert(!active_map);
        if(mode==3&&getenv("DIRTY104_FAIL_FREE"))return kIOReturnNoMemory;
        if(mode==3&&pid==getpid()) {
            assert(data&&(data[0]==0xa5||data[0]==0x5a));
            for(uint64_t j=0;j<length;j++)assert(data[j]==data[0]);
            uint64_t *v=stats[domain][size_index][1];v[OK]++;v[BYTES]+=length;
            if(getenv("DIRTY104_REJECT"))v[REJECT]++;
            else {v[CAPTURED]++;v[PAGES]+=length/4096;previous=1;}
        }
    }
    kern_return_t r=__real_IOConnectCallScalarMethod(c,sel,i,n,o,on);
    if(!r&&sel==PHXN_SEL_HELLO&&!getenv("DIRTY104_OLD_BUILD"))o[1]=56;
    if(!r&&sel==PHXN_SEL_BOFREE)data=NULL;
    return r;
}
kern_return_t __wrap_IOConnectMapMemory64(io_connect_t c,uint32_t h,task_t t,mach_vm_address_t *a,mach_vm_size_t *n,uint32_t f) {
    if(getenv("DIRTY104_FAIL_MAP"))return kIOReturnNoMemory;
    kern_return_t r=__real_IOConnectMapMemory64(c,h,t,a,n,f);
    if(!r){assert(!active_map);active_map=1;data=(uint8_t*)(uintptr_t)*a;if(witness&&getenv("DIRTY104_POSTZERO_BAD"))data[*n-1]=1;}
    return r;
}
kern_return_t __wrap_IOConnectUnmapMemory64(io_connect_t c,uint32_t h,task_t t,mach_vm_address_t a) {
    if(getenv("DIRTY104_FAIL_UNMAP"))return kIOReturnNoMemory;
    kern_return_t r=__real_IOConnectUnmapMemory64(c,h,t,a);if(!r){assert(active_map);active_map=0;}return r;
}
