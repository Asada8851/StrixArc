#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <sys/types.h>
#ifndef BO105_HOST_TEST
#include <sys/sysctl.h>
#else
extern int sysctlbyname(const char *,void *,size_t *,void *,size_t);
#endif
#include <unistd.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "PhxNativeABI.h"

static volatile sig_atomic_t stopped;
static int armed;
static io_connect_t conn;
static uint64_t live,live_size;
static mach_vm_address_t address;
static void on_signal(int s) { stopped=s; }
static double now(void) { struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9; }
static int get_int(const char *k,int *v) { size_t n=sizeof(*v);return sysctlbyname(k,v,&n,NULL,0)||n!=sizeof(*v); }
static int put_int(const char *k,int v) { return sysctlbyname(k,NULL,NULL,&v,sizeof(v)); }
static int kernel_ok(void) {
    char s[4096];size_t n=sizeof(s)-1;
    if(sysctlbyname("kern.version",s,&n,NULL,0)||n>=sizeof(s))return 0;
    s[n]=0;
    const char *target="xnu-11417.140.69.712.69~1/RELEASE_X86_64",*p=strstr(s,target);
    return p&&(p[strlen(target)]==0||p[strlen(target)]=='\n');
}
static int defaults(void) {
    int m=-1,p=-1,z=-1;
    return !get_int("debug.phxbo_profile_mode",&m)&&!get_int("debug.phxbo_profile_pid",&p)&&
        !get_int("debug.phxbo_zero_check",&z)&&m==0&&p==0&&z==0;
}
static void restore(void) {
    if(!armed)return;
    int a=put_int("debug.phxbo_zero_check",0),b=put_int("debug.phxbo_profile_mode",0),c=put_int("debug.phxbo_profile_pid",0);
    printf("controls_restore zero=0 mode=0 pid=0 ok=%d\n",!a&&!b&&!c&&defaults());
}
static int lease(int check) {
    int m=-1,p=-1,z=-1;
    return stopped||get_int("debug.phxbo_profile_pid",&p)||p!=getpid()||get_int("debug.phxbo_profile_mode",&m)||m!=1||
        get_int("debug.phxbo_zero_check",&z)||z!=check;
}
static char *snapshot(void) {
    for(unsigned i=0;i<5;i++) {
        size_t n=0;if(sysctlbyname("debug.phxbo_profile",NULL,&n,NULL,0)||!n||n>524000)return NULL;
        n+=128;char *s=calloc(1,n+1);if(!s)return NULL;
        if(!sysctlbyname("debug.phxbo_profile",s,&n,NULL,0)) {
            s[n]=0;if(!strncmp(s,"version=3 ",10)&&strstr(s,"\nSNAPSHOT consistent=1 "))return s;
        }
        free(s);
    }
    return NULL;
}
static uint64_t field(const char *s,const char *prefix,const char *key,int required) {
    for(const char *p=s;*p;) {
        const char *end=strchr(p,'\n');if(!end)end=p+strlen(p);
        if(!strncmp(p,prefix,strlen(prefix))) {
            char token[80];snprintf(token,sizeof(token)," %s=",key);const char *q=strstr(p,token);
            if(q&&q<end)return strtoull(q+strlen(token),NULL,10);
            break;
        }
        p=*end?end+1:end;
    }
    return required?UINT64_MAX:0;
}
static uint64_t delta(const char *a,const char *b,const char *prefix,const char *key) {
    uint64_t x=field(a,prefix,key,0),y=field(b,prefix,key,1);
    return y==UINT64_MAX||y<x?UINT64_MAX:y-x;
}
static int verify(const char *a,const char *b,const char *kind,uint64_t size,int check) {
    for(unsigned op=0;op<2;op++) {
        char prefix[120];snprintf(prefix,sizeof(prefix),"mode=1 op=%s kind=%s bin_max=%llu ",op?"free":"create",kind,(unsigned long long)size);
        if(delta(a,b,prefix,op?"free_ok":"create_ok")!=10||delta(a,b,prefix,op?"free_bytes":"create_bytes")!=10*size)return 1;
        const char *errors[]={"create_err","free_err","dirty_rejected","identity_errors","dirty_skipped"};
        for(unsigned j=0;j<5;j++)if(delta(a,b,prefix,errors[j]))return 1;
        if(!op) {
            int eligible=check&&size>=4194304;
            uint64_t checked=delta(a,b,prefix,"zero_checked"),skipped=delta(a,b,prefix,"zero_skipped"),fallback=delta(a,b,prefix,"zero_fallback");
            if(checked!=(eligible?10u:0u)||skipped>checked||fallback>checked||skipped+fallback!=checked||
                delta(a,b,prefix,"zero_legacy")!=(eligible?0u:10u)||
                delta(a,b,prefix,"zero_written_bytes")!=(eligible?fallback:10)*size)return 1;
        }
    }
    return field(a,"version=3 ","pid",1)!=(uint64_t)getpid()||field(b,"version=3 ","pid",1)!=(uint64_t)getpid()||
        field(a,"version=3 ","mode",1)!=1||field(b,"version=3 ","mode",1)!=1||
        field(a,"version=3 ","dropped",1)!=field(b,"version=3 ","dropped",1);
}
static int unmap_bo(void) {
    if(!address)return 0;
    kern_return_t r=IOConnectUnmapMemory64(conn,(uint32_t)live,mach_task_self(),address);
    if(r)return 1;
    address=0;return 0;
}
static int free_bo(void) {
    if(!live)return 0;
    if(address)return 1;
    kern_return_t r=IOConnectCallScalarMethod(conn,PHXN_SEL_BOFREE,&live,1,NULL,NULL);
    if(r)return 1;
    live=live_size=0;return 0;
}
static int cpu_check_dirty(unsigned sample) {
    mach_vm_address_t a=0;mach_vm_size_t n=0;
    kern_return_t r=IOConnectMapMemory64(conn,(uint32_t)live,mach_task_self(),&a,&n,kIOMapAnywhere);
    if(r)return 1;
    address=a;
    if(!address||n!=live_size)return 1;
    const volatile uint8_t *p=(const volatile uint8_t *)(uintptr_t)address;uint8_t any=0;
    for(uint64_t i=0;i<live_size;i++)any|=p[i];
    if(any) { puts("FAIL post-clear zero check; no contents logged");return 1; }
    memset((void *)(uintptr_t)address,sample&1?0xa5:0x5a,(size_t)live_size);
    const uint8_t pattern=sample&1?0xa5:0x5a;any=0;
    for(uint64_t i=0;i<live_size;i++)any|=p[i]^pattern;
    return any||unmap_bo();
}
int main(int argc,char **argv) {
    setvbuf(stdout,NULL,_IOLBF,0);
    if(argc!=3||(strcmp(argv[1],"legacy")&&strcmp(argv[1],"check"))||(strcmp(argv[2],"forward")&&strcmp(argv[2],"reverse"))||geteuid()!=0) {
        puts("usage: sudo bozero105 legacy|check forward|reverse");return 1;
    }
    if(!kernel_ok()||!defaults()) { puts("FAIL require tested kernel and controls zero/mode/pid=0/0/0");return 1; }
    struct sigaction sa;memset(&sa,0,sizeof(sa));sa.sa_handler=on_signal;sigemptyset(&sa.sa_mask);
    sigaction(SIGINT,&sa,NULL);sigaction(SIGTERM,&sa,NULL);sigaction(SIGHUP,&sa,NULL);sigaction(SIGALRM,&sa,NULL);
    io_service_t svc=IOServiceGetMatchingService(kIOMainPortDefault,IOServiceMatching("PhxBringup"));if(!svc)return 1;
    kern_return_t r=IOServiceOpen(svc,mach_task_self(),PHXN_UC_TYPE,&conn);IOObjectRelease(svc);if(r)return 1;
    int result=1,check=!strcmp(argv[1],"check"),reverse=!strcmp(argv[2],"reverse");unsigned completed=0;
    uint64_t hi[2]={PHXN_ABI_VERSION,PHXN_HELLO_F_MINOR},ho[4]={0};uint32_t hn=4;
    r=IOConnectCallScalarMethod(conn,PHXN_SEL_HELLO,hi,2,ho,&hn);
    if(r||hn!=4||(ho[0]&0xffff)!=PHXN_ABI_VERSION||ho[1]!=58) { puts("FAIL build58 required");goto done; }
    if(atexit(restore))goto done;
    armed=1;
    if(stopped||put_int("debug.phxbo_profile_pid",getpid())||stopped||put_int("debug.phxbo_profile_mode",1)||stopped||
        put_int("debug.phxbo_zero_check",check)||lease(check))goto done;
    printf("bozero105 build=58 policy=%s pid=%d order=%s; CPU validation outside CREATE/FREE timers; no GPU VA/submissions/UI\n",argv[1],getpid(),argv[2]);
    const uint64_t sizes[]={1048576,4194304,9437184,16777216};
    for(unsigned di=0;di<2&&!stopped;di++)for(unsigned si=0;si<4&&!stopped;si++) {
        unsigned d=reverse?1-di:di,j=reverse?3-si:si;uint64_t size=sizes[j];
        const char *domain=d?"GTT":"VRAM",*kind=d?"gtt":"vram";
        char *before=snapshot();if(!before)goto done;
        printf("KERNEL_BEGIN which=before domain=%s bytes=%llu\n%sKERNEL_END\n",domain,(unsigned long long)size,before);
        for(unsigned i=0;i<10&&!stopped;i++) {
            if(lease(check)) { free(before);puts("FAIL controls lease revoked");goto done; }
            struct phxn_gem_create_in in={size,4096,d?PHX_AMDGPU_GEM_DOMAIN_GTT:PHX_AMDGPU_GEM_DOMAIN_VRAM,0};
            uint64_t out[4]={0};uint32_t n=4;double t0=now();
            r=IOConnectCallMethod(conn,PHXN_SEL_BOCREATE,NULL,0,&in,sizeof(in),out,&n,NULL,NULL);double create_ms=(now()-t0)*1000;
            if(r||n!=4||!out[0]||out[0]>=PHXN_MAX_BOS||out[1]!=size||!(out[3]&PHXN_PLACED_ZEROED)) { free(before);puts("FAIL create");goto done; }
            live=out[0];live_size=size;
            if(cpu_check_dirty(i)||lease(check)) { free(before);puts("FAIL CPU map/verify/unmap or lease");goto done; }
            double f0=now();if(free_bo()) { free(before);puts("FAIL free");goto done; }double free_ms=(now()-f0)*1000;
            printf("sample policy=%s order=%s domain=%s bytes=%llu i=%u warmup=%u create_ms=%.6f free_ms=%.6f calls_ms=%.6f postzero_ok=1 dirty_ok=1\n",
                argv[1],argv[2],domain,(unsigned long long)size,i,i<2,create_ms,free_ms,create_ms+free_ms);completed++;
        }
        char *after=snapshot();if(!after) { free(before);goto done; }
        printf("KERNEL_BEGIN which=after domain=%s bytes=%llu\n%sKERNEL_END\n",domain,(unsigned long long)size,after);
        int bad=verify(before,after,kind,size,check);free(before);free(after);
        if(bad||lease(check)) { puts("FAIL diagnostic deltas or lease");goto done; }
    }
    result=stopped?128+stopped:0;
done:
    if(armed)put_int("debug.phxbo_zero_check",0);
    if(address&&unmap_bo())result=1;
    if(!address&&free_bo())result=1;
    r=IOServiceClose(conn);if(stopped)result=128+stopped;
    printf("DONE samples=%u expected=80 result=%d close_kr=0x%x stopped=%d\n",completed,result,r,stopped);
    return r?2:result;
}
