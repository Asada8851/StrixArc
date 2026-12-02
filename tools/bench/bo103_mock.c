/* Test-only diagnostic sysctl / HELLO shim for boalloc103 against the existing phxmock transport. */
#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "PhxNativeABI.h"
static int mode, pid;
static uint64_t counts[3][2][6][2];
static const uint64_t sizes[]={16384,262144,1048576,4194304,9437184,16777216};
static unsigned domain, size_index;
extern kern_return_t __real_IOConnectCallMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,const void*,size_t,uint64_t*,uint32_t*,void*,size_t*);
extern kern_return_t __real_IOConnectCallScalarMethod(io_connect_t,uint32_t,const uint64_t*,uint32_t,uint64_t*,uint32_t*);
extern kern_return_t __real_IOConnectCallStructMethod(io_connect_t,uint32_t,const void*,size_t,void*,size_t*);
uid_t __wrap_geteuid(void) { return 0; }
int sysctlbyname(const char *name,void *old,size_t *len,void *input,size_t insize) {
    if(!strcmp(name,"debug.phxbo_profile")) {
        char b[16384];int n=snprintf(b,sizeof b,"version=1 pid=%d mode=%d dropped=0 snapshot=non_atomic times=ns\n",pid,mode);
        for(unsigned m=1;m<=2;m++) for(unsigned d=0;d<2;d++) for(unsigned s=0;s<6;s++) for(unsigned op=0;op<2;op++) {
            uint64_t c=counts[m][d][s][op]; if(!c)continue;
            n+=snprintf(b+n,sizeof b-n,"mode=%u op=%s kind=%s bin_max=%llu create_ok=%llu create_err=0 free_ok=%llu free_err=0 audit_calls=%llu\n",m,op?"free":"create",d?"gtt":"vram",(unsigned long long)sizes[s],(unsigned long long)(op?0:c),(unsigned long long)(op?c:0),(unsigned long long)(m==2&&!op?c:0));
        }
        n+=snprintf(b+n,sizeof b-n,"SNAPSHOT consistent=%d seq_begin=0 seq_end=0 active_before=0 active_after=0\n",!getenv("BO103_UNSTABLE"));
        if(!old){*len=n+1;return 0;} if(*len<(size_t)n+1)return -1;memcpy(old,b,n+1);*len=n+1;return 0;
    }
    int *v=!strcmp(name,"debug.phxbo_profile_mode")?&mode:!strcmp(name,"debug.phxbo_profile_pid")?&pid:NULL;
    if(!v)return -1;
    if(input){assert(insize==sizeof(int));*v=*(int*)input;return 0;}
    if(getenv("BO103_BUSY")&&v==&mode&&pid==0){*(int*)old=1;*len=sizeof(int);return 0;}
    assert(old&&len&&*len==sizeof(int));*(int*)old=*v;*len=sizeof(int);return 0;
}
kern_return_t __wrap_IOConnectCallMethod(io_connect_t c,uint32_t s,const uint64_t *i,uint32_t n,const void *st,size_t sz,uint64_t *o,uint32_t *on,void *ot,size_t *otn) {
    kern_return_t r=__real_IOConnectCallMethod(c,s,i,n,st,sz,o,on,ot,otn);
    if(!r&&s==PHXN_SEL_BOCREATE) {
        const struct phxn_gem_create_in *a=st;domain=a->domains==PHX_AMDGPU_GEM_DOMAIN_GTT;
        for(size_index=0;size_index<6&&sizes[size_index]!=a->bo_size;size_index++){} assert(size_index<6);
        if(mode&&pid==getpid()&&!getenv("BO103_PROFILE_MISS"))counts[mode][domain][size_index][0]++;
    }
    return r;
}
kern_return_t __wrap_IOConnectCallScalarMethod(io_connect_t c,uint32_t s,const uint64_t *i,uint32_t n,uint64_t *o,uint32_t *on) {
    kern_return_t r=__real_IOConnectCallScalarMethod(c,s,i,n,o,on);
    if(!r&&s==PHXN_SEL_HELLO&&!getenv("BO103_OLD_BUILD"))o[1]=55;
    if(!r&&s==PHXN_SEL_BOFREE&&mode&&pid==getpid()&&!getenv("BO103_PROFILE_MISS"))counts[mode][domain][size_index][1]++;
    return r;
}
kern_return_t __wrap_IOConnectCallStructMethod(io_connect_t c,uint32_t s,const void *i,size_t n,void *o,size_t *on) {
    if(s==PHXN_SEL_GEMVA&&getenv("BO103_FAIL_MAP"))return kIOReturnNoMemory;
    return __real_IOConnectCallStructMethod(c,s,i,n,o,on);
}
