/* Transport model only. Real clear/check/handler bodies have separate ASan/UBSan tests. */
#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "PhxNativeABI.h"
static int mode,pid,check,mapped;
static unsigned domain,bin;
static uint64_t size;
static uint8_t *data;
static const uint64_t sizes[]={1048576,4194304,9437184,16777216};
enum {OK,BYTES,CHECKED,SKIPPED,FALLBACK,LEGACY,WRITTEN,FIELDS};
static uint64_t stats[2][4][2][FIELDS];
extern kern_return_t __real_IOConnectCallMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,const void*,size_t,uint64_t*,uint32_t*,void*,size_t*);
extern kern_return_t __real_IOConnectCallScalarMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,uint64_t*,uint32_t*);
extern kern_return_t __real_IOConnectMapMemory64(io_connect_t,uint32_t,task_t,mach_vm_address_t*,mach_vm_size_t*,uint32_t);
extern kern_return_t __real_IOConnectUnmapMemory64(io_connect_t,uint32_t,task_t,mach_vm_address_t);
uid_t __wrap_geteuid(void) { return 0; }
int sysctlbyname(const char *key,void *old,size_t *len,void *input,size_t insize) {
    if(!strcmp(key,"kern.version")) {
        const char *s=getenv("BO105_KERNEL_BAD")?"unsupported":"Darwin Kernel Version test: root:xnu-11417.140.69.712.69~1/RELEASE_X86_64\n";
        if(!old){*len=strlen(s)+1;return 0;}if(*len<strlen(s)+1)return -1;strcpy(old,s);*len=strlen(s)+1;return 0;
    }
    if(!strcmp(key,"debug.phxbo_profile")) {
        char b[32768];int n=snprintf(b,sizeof b,"version=3 pid=%d mode=%d dropped=%d snapshot=non_atomic times=ns\n",pid,mode,getenv("BO105_DROPPED")&&stats[domain][bin][0][OK]>0?1:0);
        for(unsigned d=0;d<2;d++)for(unsigned s=0;s<4;s++)for(unsigned op=0;op<2;op++) {
            uint64_t *v=stats[d][s][op];if(!v[OK])continue;
            n+=snprintf(b+n,sizeof b-n,"mode=1 op=%s kind=%s bin_max=%llu create_ok=%llu create_err=0 create_bytes=%llu free_ok=%llu free_err=0 free_bytes=%llu dirty_rejected=0 identity_errors=0 dirty_skipped=0 zero_checked=%llu zero_skipped=%llu zero_fallback=%llu zero_legacy=%llu zero_written_bytes=%llu zero_check_ns=%llu zero_write_ns=%llu body_ns=%llu factory_ns=%llu zero_ns=%llu release_ns=%llu\n",
                op?"free":"create",d?"gtt":"vram",(unsigned long long)sizes[s],(unsigned long long)(op?0:v[OK]),(unsigned long long)(op?0:v[BYTES]),
                (unsigned long long)(op?v[OK]:0),(unsigned long long)(op?v[BYTES]:0),(unsigned long long)v[CHECKED],(unsigned long long)v[SKIPPED],
                (unsigned long long)v[FALLBACK],(unsigned long long)(v[LEGACY]+(getenv("BO105_BAD_COUNTS")?1:0)),(unsigned long long)v[WRITTEN],
                (unsigned long long)(v[CHECKED]*10),(unsigned long long)((v[FALLBACK]+v[LEGACY])*20),(unsigned long long)(v[OK]*50),
                (unsigned long long)(op?0:v[OK]*20),(unsigned long long)(op?0:v[OK]*30),(unsigned long long)(op?v[OK]*40:0));
        }
        n+=snprintf(b+n,sizeof b-n,"SNAPSHOT consistent=%d seq_begin=0 seq_end=0 active_before=0 active_after=0\n",!getenv("BO105_UNSTABLE"));
        if(!old){*len=n+1;return 0;}if(*len<(size_t)n+1)return -1;memcpy(old,b,n+1);*len=n+1;return 0;
    }
    int *v=!strcmp(key,"debug.phxbo_profile_mode")?&mode:!strcmp(key,"debug.phxbo_profile_pid")?&pid:!strcmp(key,"debug.phxbo_zero_check")?&check:NULL;
    if(!v)return -1;
    if(input){assert(insize==sizeof(int));*v=*(int*)input;return 0;}
    assert(old&&len&&*len==sizeof(int));
    *(int*)old=(v==&mode&&getenv("BO105_BUSY")&&pid==0)?1:(v==&pid&&getenv("BO105_REVOKE")&&pid?0:*v);
    *len=sizeof(int);return 0;
}
kern_return_t __wrap_IOConnectCallMethod(io_connect_t c,uint32_t sel,const uint64_t *i,uint32_t n,const void *st,size_t sz,uint64_t *o,uint32_t *on,void *ot,size_t *otn) {
    if(sel==PHXN_SEL_BOCREATE&&getenv("BO105_FAIL_CREATE"))return kIOReturnNoMemory;
    kern_return_t r=__real_IOConnectCallMethod(c,sel,i,n,st,sz,o,on,ot,otn);
    if(!r&&sel==PHXN_SEL_BOCREATE) {
        const struct phxn_gem_create_in *a=st;assert(!mapped&&mode==1&&pid==getpid());size=a->bo_size;
        domain=a->domains==PHX_AMDGPU_GEM_DOMAIN_GTT;
        for(bin=0;bin<4&&sizes[bin]!=size;bin++){}assert(bin<4);
        uint64_t *v=stats[domain][bin][0];v[OK]++;v[BYTES]+=size;
        if(check==1&&size>=4194304) {
            v[CHECKED]++;
            if(getenv("BO105_FACTORY_NONZERO")){v[FALLBACK]++;v[WRITTEN]+=size;}else v[SKIPPED]++;
        } else {v[LEGACY]++;v[WRITTEN]+=size;}
    }
    return r;
}
kern_return_t __wrap_IOConnectCallScalarMethod(io_connect_t c,uint32_t sel,const uint64_t *i,uint32_t n,uint64_t *o,uint32_t *on) {
    if(sel==PHXN_SEL_BOFREE) {
        assert(!mapped);
        if(getenv("BO105_FAIL_FREE"))return kIOReturnNoMemory;
        if(data&&!getenv("BO105_POSTZERO_BAD")) { assert(data[0]==0xa5||data[0]==0x5a);for(uint64_t j=0;j<size;j++)assert(data[j]==data[0]); }
        stats[domain][bin][1][OK]++;stats[domain][bin][1][BYTES]+=size;
    }
    kern_return_t r=__real_IOConnectCallScalarMethod(c,sel,i,n,o,on);
    if(!r&&sel==PHXN_SEL_HELLO&&!getenv("BO105_OLD_BUILD"))o[1]=58;
    if(!r&&sel==PHXN_SEL_BOFREE)data=NULL;
    return r;
}
kern_return_t __wrap_IOConnectMapMemory64(io_connect_t c,uint32_t h,task_t t,mach_vm_address_t *a,mach_vm_size_t *n,uint32_t f) {
    if(getenv("BO105_FAIL_MAP"))return kIOReturnNoMemory;
    kern_return_t r=__real_IOConnectMapMemory64(c,h,t,a,n,f);
    if(!r){assert(!mapped);mapped=1;data=(uint8_t*)(uintptr_t)*a;if(getenv("BO105_POSTZERO_BAD"))data[*n-1]=1;}
    return r;
}
kern_return_t __wrap_IOConnectUnmapMemory64(io_connect_t c,uint32_t h,task_t t,mach_vm_address_t a) {
    if(getenv("BO105_FAIL_UNMAP"))return kIOReturnNoMemory;
    kern_return_t r=__real_IOConnectUnmapMemory64(c,h,t,a);if(!r){assert(mapped);mapped=0;}return r;
}
