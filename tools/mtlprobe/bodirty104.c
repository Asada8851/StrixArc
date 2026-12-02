#include <IOKit/IOKitLib.h>
#include <assert.h>
#include <sys/types.h>
#ifndef BO104_HOST_TEST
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
#include "PhxNativeABI.h"

static volatile sig_atomic_t stopped;
static io_connect_t conn;
static uint64_t live;
static mach_vm_address_t address;
static mach_vm_size_t mapped_size;
static uint64_t live_size;
static int armed;
static void on_signal(int s) { stopped=s; }
static int get_int(const char *key,int *v) {
    size_t n=sizeof(*v); return sysctlbyname(key,v,&n,NULL,0)||n!=sizeof(*v);
}
static int put_int(const char *key,int v) { return sysctlbyname(key,NULL,NULL,&v,sizeof(v)); }
static void restore(void) {
    if(!armed)return;
    int a=put_int("debug.phxbo_profile_mode",0),b=put_int("debug.phxbo_profile_pid",0),m=-1,p=-1;
    int e=get_int("debug.phxbo_profile_mode",&m)|get_int("debug.phxbo_profile_pid",&p);
    printf("profile_restore mode=%d pid=%d ok=%d\n",m,p,!a&&!b&&!e&&m==0&&p==0);
}
static int audit_on(void) {
    int p=-1,m=-1;
    // The parent can revoke the PID filter on cancellation; never claim it again inside the loop.
    if(stopped||get_int("debug.phxbo_profile_pid",&p)||p!=getpid()||get_int("debug.phxbo_profile_mode",&m)||m!=0)return 1;
    if(put_int("debug.phxbo_profile_mode",3))return 1;
    if(stopped||get_int("debug.phxbo_profile_pid",&p)||p!=getpid()) { put_int("debug.phxbo_profile_mode",0); return 1; }
    return 0;
}
static char *snapshot(void) {
    for(unsigned attempt=0;attempt<5;attempt++) {
        size_t n=0;
        if(sysctlbyname("debug.phxbo_profile",NULL,&n,NULL,0)||!n||n>524000)return NULL;
        n+=128;char *s=calloc(1,n+1);if(!s)return NULL;
        if(!sysctlbyname("debug.phxbo_profile",s,&n,NULL,0)) {
            s[n]=0;
            if(!strncmp(s,"version=2 ",10)&&strstr(s,"\nSNAPSHOT consistent=1 "))return s;
        }
        free(s);
    }
    return NULL;
}
static uint64_t field(const char *text,const char *prefix,const char *key) {
    for(const char *line=text;*line;) {
        const char *end=strchr(line,'\n');if(!end)end=line+strlen(line);
        if(!strncmp(line,prefix,strlen(prefix))) {
            char token[80];snprintf(token,sizeof token," %s=",key);const char *v=strstr(line,token);
            return v&&v<end?strtoull(v+strlen(token),NULL,10):0;
        }
        line=*end?end+1:end;
    }
    return 0; // absent BEFORE row means zero; required AFTER counts are explicitly checked
}
static int create_bo(uint64_t size,int gtt) {
    struct phxn_gem_create_in in={size,4096,gtt?PHX_AMDGPU_GEM_DOMAIN_GTT:PHX_AMDGPU_GEM_DOMAIN_VRAM,0};
    uint64_t out[4]={0};uint32_t n=4;
    kern_return_t r=IOConnectCallMethod(conn,PHXN_SEL_BOCREATE,NULL,0,&in,sizeof in,out,&n,NULL,NULL);
    if(r||n!=4||!out[0]||out[0]>=PHXN_MAX_BOS||out[1]!=size||!(out[3]&PHXN_PLACED_ZEROED)) {
        printf("FAIL create kr=0x%x count=%u\n",r,n);return 1;
    }
    live=out[0];live_size=size;return 0;
}
static int map_bo(void) {
    mach_vm_size_t n=0;mach_vm_address_t a=0;
    kern_return_t r=IOConnectMapMemory64(conn,(uint32_t)live,mach_task_self(),&a,&n,kIOMapAnywhere);
    if(!r) { address=a;mapped_size=n; }
    if(r||!address||n<live_size) { printf("FAIL CPU map kr=0x%x\n",r);return 1; }
    return 0;
}
static int unmap_bo(void) {
    if(!address)return 0;
    kern_return_t r=IOConnectUnmapMemory64(conn,(uint32_t)live,mach_task_self(),address);
    if(r) { printf("FAIL CPU unmap kr=0x%x\n",r);return 1; }
    address=0;mapped_size=0;return 0;
}
static int free_bo(void) {
    if(!live)return 0;
    if(address) { puts("FAIL free attempted with live CPU mapping");return 1; }
    kern_return_t r=IOConnectCallScalarMethod(conn,PHXN_SEL_BOFREE,&live,1,NULL,NULL);
    if(r) { printf("FAIL free kr=0x%x\n",r);return 1; }
    live=0;live_size=0;return 0;
}
static int check_byte(uint8_t expected) {
    const volatile uint8_t *p=(const volatile uint8_t *)(uintptr_t)address;uint8_t any=0;
    for(uint64_t i=0;i<live_size;i++)any|=p[i]^expected;
    return any!=0;
}
static int delta(const char *a,const char *b,const char *prefix,const char *key,uint64_t *out) {
    uint64_t x=field(a,prefix,key),y=field(b,prefix,key);if(y<x)return 1;*out=y-x;return 0;
}
int main(int argc,char **argv) {
    setvbuf(stdout,NULL,_IOLBF,0);
    if(argc!=2||(strcmp(argv[1],"forward")&&strcmp(argv[1],"reverse"))||geteuid()!=0) {
        puts("usage: sudo bodirty104 forward|reverse");return 1;
    }
    int m=-1,p=-1;
    if(get_int("debug.phxbo_profile_mode",&m)||get_int("debug.phxbo_profile_pid",&p)||m||p) {
        puts("FAIL diagnostics already active; require mode=0 pid=0");return 1;
    }
    struct sigaction sa;memset(&sa,0,sizeof sa);sa.sa_handler=on_signal;sigemptyset(&sa.sa_mask);
    sigaction(SIGINT,&sa,NULL);sigaction(SIGTERM,&sa,NULL);sigaction(SIGHUP,&sa,NULL);sigaction(SIGALRM,&sa,NULL);
    io_service_t svc=IOServiceGetMatchingService(kIOMainPortDefault,IOServiceMatching("PhxBringup"));
    if(!svc) { puts("FAIL no PhxBringup");return 1; }
    kern_return_t kr=IOServiceOpen(svc,mach_task_self(),PHXN_UC_TYPE,&conn);IOObjectRelease(svc);
    if(kr) { printf("FAIL open kr=0x%x\n",kr);return 1; }
    unsigned completed=0;uint64_t total_reused=0,total_pages=0,total_nonzero=0;int result=1;
    uint64_t hi[2]={PHXN_ABI_VERSION,PHXN_HELLO_F_MINOR},ho[4]={0};uint32_t hn=4;
    kr=IOConnectCallScalarMethod(conn,PHXN_SEL_HELLO,hi,2,ho,&hn);
    if(kr||hn!=4||(ho[0]&0xffff)!=PHXN_ABI_VERSION||ho[1]!=56) { puts("FAIL build56 required");goto done; }
    if(atexit(restore))goto done;
    armed=1;
    if(stopped||put_int("debug.phxbo_profile_pid",getpid())||stopped)goto done;
    printf("bodirty104 build=56 pid=%d order=%s; CPU mappings only; no GPU VA mapping/submissions; original bzero retained\n",getpid(),argv[1]);
    const uint64_t sizes[]={16384,262144,1048576,4194304,9437184,16777216};
    int reverse=!strcmp(argv[1],"reverse");
    for(unsigned di=0;di<2&&!stopped;di++)for(unsigned si=0;si<6&&!stopped;si++)for(unsigned i=0;i<8&&!stopped;i++) {
        unsigned d=reverse?1-di:di,j=reverse?5-si:si;uint64_t size=sizes[j],pages=size/4096;
        const char *domain=d?"GTT":"VRAM",*kind=d?"gtt":"vram";
        uint8_t pattern=(i+di+si)%2?0xa5:0x5a;
        if(create_bo(size,d)||map_bo())goto done;
        if(check_byte(0)) { puts("FAIL seed postzero check (contents not logged)");goto done; }
        memset((void *)(uintptr_t)address,pattern,(size_t)size);
        if(check_byte(pattern)) { puts("FAIL seed dirty verification");goto done; }
        if(unmap_bo())goto done;
        char *before=snapshot();if(!before) { puts("FAIL before snapshot");goto done; }
        if(audit_on()) { free(before);puts("FAIL audit activation/cancelled");goto done; }
        // No snapshot, printf, CPU map or intervening allocation between dirty FREE and witness CREATE.
        if(free_bo()||create_bo(size,d)) { free(before);goto done; }
        if(put_int("debug.phxbo_profile_mode",0)) { free(before);goto done; }
        if(map_bo()||check_byte(0)) { free(before);puts("FAIL witness postzero check (contents not logged)");goto done; }
        if(unmap_bo()||free_bo()) { free(before);goto done; }
        char *after=snapshot();if(!after) { free(before);puts("FAIL after snapshot");goto done; }
        char cp[110],fp[110];snprintf(cp,sizeof cp,"mode=3 op=create kind=%s bin_max=%llu ",kind,(unsigned long long)size);
        snprintf(fp,sizeof fp,"mode=3 op=free kind=%s bin_max=%llu ",kind,(unsigned long long)size);
        uint64_t created,freed,audits,bytes,captured,dirty_pages,previous,reused,nonzero,audit_nonzero;
        int bad=delta(before,after,cp,"create_ok",&created)||delta(before,after,fp,"free_ok",&freed)||
            delta(before,after,cp,"audit_calls",&audits)||delta(before,after,cp,"audit_bytes",&bytes)||
            delta(before,after,fp,"dirty_captured",&captured)||delta(before,after,fp,"dirty_pages",&dirty_pages)||
            delta(before,after,cp,"previous_pages",&previous)||delta(before,after,cp,"reused_pages",&reused)||
            delta(before,after,cp,"reused_nonzero",&nonzero)||delta(before,after,cp,"audit_nonzero",&audit_nonzero);
        if(!bad)bad=created!=1||freed!=1||audits!=1||bytes!=size||captured!=1||dirty_pages!=pages||previous!=pages||reused>pages||nonzero>reused||audit_nonzero>1;
        if(field(before,"version=2 ","pid")!=(uint64_t)getpid()||field(after,"version=2 ","pid")!=(uint64_t)getpid()||
           field(before,"version=2 ","mode")||field(after,"version=2 ","mode")||
           field(before,"version=2 ","dropped")!=field(after,"version=2 ","dropped"))bad=1;
        for(unsigned op=0;op<2&&!bad;op++) {
            const char *prefix=op?fp:cp;
            const char *errors[]={op?"free_err":"create_err","dirty_rejected","identity_errors","dirty_skipped"};
            for(unsigned e=0;e<4;e++) { uint64_t value;if(delta(before,after,prefix,errors[e],&value)||value)bad=1; }
        }
        printf("KERNEL_BEGIN which=before domain=%s bytes=%llu i=%u\n%sKERNEL_END\n",domain,(unsigned long long)size,i,before);
        printf("KERNEL_BEGIN which=after domain=%s bytes=%llu i=%u\n%sKERNEL_END\n",domain,(unsigned long long)size,i,after);
        free(before);free(after);
        if(bad) { puts("FAIL diagnostic deltas; reuse evidence invalid");goto done; }
        printf("pair domain=%s bytes=%llu i=%u pattern=%s captured_pages=%llu previous_pages=%llu reused_pages=%llu reused_nonzero=%llu prezero_nonzero=%llu postzero_ok=1\n",
            domain,(unsigned long long)size,i,pattern==0xa5?"A5":"5A",(unsigned long long)dirty_pages,(unsigned long long)previous,
            (unsigned long long)reused,(unsigned long long)nonzero,(unsigned long long)audit_nonzero);
        completed++;total_reused+=reused;total_pages+=pages;total_nonzero+=nonzero;
    }
    result=stopped?128+stopped:0;
done:
    if(armed)put_int("debug.phxbo_profile_mode",0);
    if(address) { memset((void *)(uintptr_t)address,0,(size_t)(mapped_size<live_size?mapped_size:live_size));unmap_bo(); }
    if(!address)free_bo();
    kr=IOServiceClose(conn);
    if(stopped)result=128+stopped;
    printf("DONE pairs=%u expected=96 reused_pages=%llu candidate_pages=%llu reused_nonzero=%llu result=%d close_kr=0x%x stopped=%d\n",
        completed,(unsigned long long)total_reused,(unsigned long long)total_pages,(unsigned long long)total_nonzero,result,kr,stopped);
    return kr?2:result;
}
