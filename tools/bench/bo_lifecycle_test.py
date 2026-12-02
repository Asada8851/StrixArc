#!/usr/bin/env python3
"""Model the current native BO handler bodies; no IOKit, GPU access or timing claims."""
from pathlib import Path
import os
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "src/phxbringup/PhxBringup.cpp").read_text()


def body(signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


prefix = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <vector>
#include <cstdlib>
#include "PhxNativeABI.h"
static uint64_t fakeTicks;
static uint64_t mach_absolute_time() { return ++fakeTicks; }
#define PHX_BO_PERF_NOW() mach_absolute_time()
#include "PhxBoPerf.h"
#include "PhxBoDirty.h"
#include "PhxBoClear.h"
using IOByteCount=uint64_t;
using addr64_t=uint64_t;
constexpr int kIOMemoryMapperNone=0;
static int physicalMode, physicalFailure=-1;
static bool failIdentityAlloc;
static void *IOMallocZero(size_t n) { return failIdentityAlloc?nullptr:calloc(1,n); }
static void IOFree(void *p,size_t) { free(p); }
using SInt64=int64_t;
static int gBoProfileMode=0,gBoProfilePid=0,gBoZeroCheck=0;
static int proc_selfpid() { return 17; }
static SInt64 OSAddAtomic64(SInt64 n,SInt64 *v) { SInt64 old=*v; *v+=n; return old; }
__STATS__
static bool held;
static void IOLockLock(int) { assert(!held); held=true; }
static void IOLockUnlock(int) { assert(held); held=false; }
using IOExternalMethodDispatch=int;
using OSObject=int;
using IOReturn=int;
constexpr IOReturn kIOReturnSuccess=0, kIOReturnBadArgument=1, kIOReturnUnsupported=2,
    kIOReturnNoMemory=3, kIOReturnNoResources=4, kIOReturnNotFound=5, kIOReturnNotReady=6;
constexpr uint64_t PAGE_SIZE=4096;
constexpr int kIODirectionInOut=3, kIOMemoryKernelUserShared=0x10000, kernel_task=0;
__LIMITS__
static unsigned factoryCalls, zeroCalls, releaseCalls, completeCalls, pointerCalls;
static uint64_t requestedSize, requestedAlignment;
static bool failFactory, initiallyZero;
static int64_t poisonByte=-1;
static std::vector<int> events;
struct IOBufferMemoryDescriptor {
    std::vector<uint8_t> bytes;
    std::vector<uint64_t> physical;
    explicit IOBufferMemoryDescriptor(size_t n):bytes(n,initiallyZero?0:0xa5),physical((n+4095)/4096) {
        if(poisonByte>=0 && uint64_t(poisonByte)<n)bytes[poisonByte]=0x80;
        for(unsigned i=0;i<physical.size();i++)
            physical[i]=((physicalMode==1 || (physicalMode==2 && i%2))?0x20000000ull:0x10000000ull)+uint64_t(i)*4096;
        if(physicalMode==3) for(auto &p:physical) p=0x10000000;
    }
    uint64_t getPhysicalSegment(uint64_t off,IOByteCount *len,int mapper) {
        assert(mapper==kIOMemoryMapperNone && !(off&4095) && off<bytes.size()); *len=4096;
        return int(off/4096)==physicalFailure?0:physical[off/4096];
    }
    static IOBufferMemoryDescriptor *inTaskWithOptions(int task,int options,uint64_t size,uint64_t align) {
        assert(task==kernel_task && options==(kIODirectionInOut|kIOMemoryKernelUserShared));
        ++factoryCalls; events.push_back(1); requestedSize=size; requestedAlignment=align;
        return failFactory?nullptr:new IOBufferMemoryDescriptor(size);
    }
    void *getBytesNoCopy() { ++pointerCalls; return bytes.data(); }
    void complete() { ++completeCalls; events.push_back(3); }
    void release() { ++releaseCalls; events.push_back(4); delete this; }
};
static void tracked_bzero(void *p,size_t n) { ++zeroCalls; events.push_back(2); memset(p,0,n); }
#define bzero tracked_bzero
struct IOExternalMethodArguments {
    uint32_t scalarInputCount=0,scalarOutputCount=0;
    uint64_t scalarInput[4]={},scalarOutput[4]={};
    size_t structureInputSize=0,structureOutputSize=0;
    const void *structureInput=nullptr;
    void *structureInputDescriptor=nullptr,*structureOutputDescriptor=nullptr;
};
class IOAccelPhxNativeClient {
public:
    PhxBoPerfOp *boPerfOp=nullptr;
    PhxBoDirtyState *boDirtyState=nullptr;
    int lock=0;
    bool hello=true;
    struct Bo { IOBufferMemoryDescriptor *md=nullptr; uint64_t size=0; uint32_t domain=0,bits=0;
        uint8_t *kva=nullptr; bool host=false,readOnly=false; };
    struct Map { bool used=false; uint32_t handle=0; uint64_t va=0,size=0,off=0; uint32_t flags=0; };
    Bo *bos=new Bo[PHXN_MAX_BOS]{};
    Map *maps=new Map[kMaxMaps]{};
    uint64_t visUsed=0,hiUsed=0,gttUsed=0,hostUsed=0;
    ~IOAccelPhxNativeClient() { if(boDirtyState) { boDirtyState->reset(0); IOFree(boDirtyState,sizeof(*boDirtyState)); } delete[] bos; delete[] maps; }
    Bo *findBo(uint32_t);
    IOReturn doBoCreate(IOExternalMethodArguments*);
    IOReturn doBoFree(IOExternalMethodArguments*);
    void boRelease(Bo&);
    void boDirtyCapture(Bo&);
    void boDirtyAudit(IOBufferMemoryDescriptor*);
    IOReturn externalMethod(uint32_t,IOExternalMethodArguments*,IOExternalMethodDispatch*,OSObject*,void*);
__STUBS__
};
static void reset() {
    factoryCalls=zeroCalls=releaseCalls=completeCalls=pointerCalls=0;
    requestedSize=requestedAlignment=0; failFactory=initiallyZero=false; events.clear();
    physicalMode=0; physicalFailure=-1; failIdentityAlloc=false;
    gBoZeroCheck=0; poisonByte=-1;
}
static IOExternalMethodArguments createArgs(phxn_gem_create_in &in) {
    IOExternalMethodArguments a; a.scalarOutputCount=4; a.structureInput=&in; a.structureInputSize=sizeof(in); return a;
}
static IOExternalMethodArguments freeArgs(uint64_t h) {
    IOExternalMethodArguments a; a.scalarInputCount=1; a.scalarInput[0]=h; return a;
}
'''
suffix = r'''
int main() {
    unsigned cases=0;
    for(bool zeroed:{false,true}) for(uint64_t size:{1ull,4096ull,65537ull,1048576ull,16777216ull})
      for(uint64_t alignment:{0ull,4096ull,65536ull,2097152ull})
       for(uint64_t domain:{uint64_t(PHX_AMDGPU_GEM_DOMAIN_VRAM),uint64_t(PHX_AMDGPU_GEM_DOMAIN_GTT)}) {
        reset(); initiallyZero=zeroed; IOAccelPhxNativeClient c;
        phxn_gem_create_in in{size,alignment,domain,0}; auto a=createArgs(in);
        assert(c.doBoCreate(&a)==kIOReturnSuccess && a.scalarOutput[0]==1);
        assert(requestedSize==((size+4095)&~4095ull) && requestedAlignment==PAGE_SIZE);
        assert(factoryCalls==1 && zeroCalls==1 && completeCalls==0 && releaseCalls==0);
        assert(events==std::vector<int>({1,2}));
        auto &b=c.bos[1]; assert(!b.host && !b.readOnly && b.kva==b.md->bytes.data());
        assert(b.bits&PHXN_PLACED_ZEROED);
        for(auto v:b.md->bytes) assert(v==0);
        assert((domain==PHX_AMDGPU_GEM_DOMAIN_GTT?c.gttUsed:c.visUsed)==requestedSize);
        // Software records only: this test has no GPU page tables or in-flight work.
        c.maps[0]={true,1,0x20000000,4096,0,0}; c.maps[4000]={true,1,0x30000000,4096,0,0};
        c.maps[5]={true,2,0x40000000,4096,0,0};
        auto f=freeArgs(1); assert(c.doBoFree(&f)==kIOReturnSuccess);
        assert(!c.maps[0].used && !c.maps[4000].used && c.maps[5].used);
        assert(!c.bos[1].md && c.visUsed==0 && c.gttUsed==0);
        assert(releaseCalls==1 && completeCalls==0 && events==std::vector<int>({1,2,4}));
        assert(c.doBoFree(&f)==kIOReturnNotFound && releaseCalls==1); ++cases;
    }
    for(int failure=0;failure<8;++failure) {
        reset(); IOAccelPhxNativeClient c;
        phxn_gem_create_in in{4096,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        int wanted=kIOReturnBadArgument;
        switch(failure) {
        case 0: in.bo_size=0; break;
        case 1: in.alignment=8193; break;
        case 2: in.alignment=4194304; break;
        case 3: in.domains=0; wanted=kIOReturnUnsupported; break;
        case 4: in.domain_flags=PHX_AMDGPU_GEM_CREATE_ENCRYPTED; wanted=kIOReturnUnsupported; break;
        case 5: a.scalarOutputCount=3; break;
        case 6: c.visUsed=kVisTotal; wanted=kIOReturnNoMemory; break;
        case 7: failFactory=true; wanted=kIOReturnNoMemory; break;
        }
        assert(c.doBoCreate(&a)==wanted);
        assert(zeroCalls==0 && releaseCalls==0 && !c.bos[1].md);
        assert(factoryCalls==unsigned(failure==7)); ++cases;
    }
    // HI placement remains accounting over the same descriptor allocator, not a distinct VRAM backend.
    reset(); {
        IOAccelPhxNativeClient c; c.visUsed=kVisTotal;
        phxn_gem_create_in in{4096,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,PHX_AMDGPU_GEM_CREATE_NO_CPU_ACCESS}; auto a=createArgs(in);
        assert(c.doBoCreate(&a)==kIOReturnSuccess && (a.scalarOutput[3]&PHXN_PLACED_HI_POOL));
        assert(c.hiUsed==4096 && requestedAlignment==4096);
        auto f=freeArgs(1); assert(c.doBoFree(&f)==kIOReturnSuccess && c.hiUsed==0); ++cases;
    }
    // Host imports have a different explicit teardown path.
    reset(); {
        IOAccelPhxNativeClient c; c.hostUsed=4096;
        c.bos[1]={new IOBufferMemoryDescriptor(4096),4096,2,0,nullptr,true,false};
        auto f=freeArgs(1); assert(c.doBoFree(&f)==kIOReturnSuccess && c.hostUsed==0);
        assert(completeCalls==1 && releaseCalls==1 && events==std::vector<int>({3,4})); ++cases;
    }
    // Exercise the real externalMethod PID gate, per-call pointer lifetime, stages and aggregation.
    for(int mode:{0,1,2,4}) for(int pid:{0,17,99}) for(bool zeroed:{false,true}) {
        reset(); initiallyZero=zeroed; memset(gBoProfile,0,sizeof(gBoProfile)); gBoProfileDropped=0;
        gBoProfileMode=mode; gBoProfilePid=pid; IOAccelPhxNativeClient c;
        phxn_gem_create_in in{65536,65536,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        assert(!c.boPerfOp && !held && zeroCalls==1);
        for(auto v:c.bos[1].md->bytes) assert(v==0);
        auto f=freeArgs(1);
        assert(c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        assert(!c.boPerfOp && !held && releaseCalls==1 && completeCalls==0);
        const bool active=(mode==1||mode==2)&&pid==17;
        uint64_t creates=0,frees=0;
        for(auto &m:gBoProfile) for(auto &op:m) for(auto &k:op) for(auto &b:k) { creates+=b[kBpCreate]; frees+=b[kBpFree]; }
        assert(creates==unsigned(active) && frees==unsigned(active));
        if(active) {
            auto &v=gBoProfile[mode-1][0][0][1];
            assert(v[kBpCreateBytes]==65536 && v[kBpAudit]==(mode==2));
            assert(v[kBpNonzero]==(mode==2&&!zeroed));
            if(mode==1) {
                assert(v[kBpFactory]>0 && v[kBpZero]>0 && v[kBpLock]>0);
                uint64_t sum=v[kBpTail]; for(unsigned i=kBpPre;i<=kBpRelease;i++) sum+=v[i];
                assert(sum==uint64_t(v[kBpBody]));
                assert(gBoProfile[0][1][0][1][kBpRelease]>0);
            } else assert(v[kBpBody]==0 && v[kBpFactory]==0 && v[kBpZero]==0);
        }
        ++cases;
    }
    // Invalid requests are counted without a factory call; changed filter drops stale publication.
    reset(); memset(gBoProfile,0,sizeof(gBoProfile)); {
        gBoProfileMode=1; gBoProfilePid=17; IOAccelPhxNativeClient c;
        phxn_gem_create_in in{0,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnBadArgument);
        assert(factoryCalls==0 && !c.boPerfOp && gBoProfile[0][0][3][0][kBpCreateErr]==1);
        PhxBoPerfOp old; old.mode=1; old.pid=99;
        boProfileNote(old,PHXN_SEL_BOCREATE,true); assert(gBoProfileDropped==1); ++cases;
    }
    {
        uint8_t memory[17]={}; PhxBoPerfOp op; op.mode=2; op.size=sizeof memory;
        op.audit(memory); assert(op.audited && !op.nonzero);
        memory[16]=1; op.audit(memory); assert(op.nonzero);
        op.mode=1; op.audit(nullptr); // timing mode must not dereference the pre-zero range
        ++cases;
    }
    reset(); memset(gBoProfile,0,sizeof(gBoProfile)); {
        gBoProfileMode=1; gBoProfilePid=17; IOAccelPhxNativeClient c; c.hostUsed=4096;
        c.bos[1]={new IOBufferMemoryDescriptor(4096),4096,2,0,nullptr,true,false};
        auto f=freeArgs(1);
        assert(c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        auto &v=gBoProfile[0][1][2][0];
        assert(v[kBpFree]==1 && v[kBpComplete]>0 && v[kBpRelease]>0);
        assert(events==std::vector<int>({3,4}) && !c.boPerfOp); ++cases;
    }
    // Dirty seeds: verify actual full, partial, absent and poisoned physical reuse before mandatory zero.
    for(int reuse:{0,1,2}) for(bool clean:{false,true}) {
        reset(); memset(gBoProfile,0,sizeof(gBoProfile)); gBoProfileMode=0; gBoProfilePid=17;
        IOAccelPhxNativeClient c; phxn_gem_create_in in{32768,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        memset(c.bos[1].kva,0x5a,32768);
        gBoProfileMode=3; auto f=freeArgs(1);
        assert(c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        assert(c.boDirtyState && c.boDirtyState->valid && c.boDirtyState->count==8);
        initiallyZero=clean; physicalMode=reuse;
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        auto &v=gBoProfile[2][0][0][1]; unsigned overlap=reuse==0?8:reuse==1?0:4;
        assert(v[kBpPreviousPages]==8 && v[kBpReusedPages]==overlap);
        assert(v[kBpAudit]==1 && v[kBpNonzero]==!clean && v[kBpReusedNonzero]==(clean?0:overlap));
        assert(v[kBpBody]==0 && !c.boDirtyState->valid);
        for(auto byte:c.bos[1].md->bytes) assert(byte==0);
        gBoProfileMode=0; c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr);
        gBoProfileMode=3; c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr);
        assert(v[kBpPreviousPages]==8 && v[kBpReusedPages]==overlap); // consumed candidate not counted twice
        gBoProfileMode=0; c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr); ++cases;
    }
    for(int fault:{0,1,2,3}) {
        reset(); memset(gBoProfile,0,sizeof(gBoProfile)); gBoProfileMode=0; gBoProfilePid=17;
        IOAccelPhxNativeClient c; phxn_gem_create_in in{32768,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        if(fault==3) physicalMode=3;
        c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr); memset(c.bos[1].kva,0xa5,32768);
        if(fault==0)c.bos[1].kva[32767]=0;
        if(fault==1)physicalFailure=3;
        if(fault==2)failIdentityAlloc=true;
        gBoProfileMode=3; auto f=freeArgs(1);
        assert(c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        auto &v=gBoProfile[2][1][0][1];
        assert(v[kBpFree]==1 && v[kBpFreeErr]==0 && v[kBpDirtyCaptured]==0);
        assert(fault==0?v[kBpDirtyRejected]==1:v[kBpIdentityErrors]==1);
        assert(!c.boDirtyState || !c.boDirtyState->valid); ++cases;
    }
    { PhxBoDirtyState state; state.reset(17); assert(state.insert(4096) && state.insert(8193ull*4096));
      assert(state.contains(4096) && state.contains(8193ull*4096) && !state.contains(16385ull*4096)); ++cases; }
    { PhxBoDirtyState state; state.reset(17);
      for(unsigned i=0;i<PhxBoDirtyState::kPages;i++) assert(state.insert((uint64_t(i)+1)*4096));
      assert(state.count==PhxBoDirtyState::kPages && !state.insert((uint64_t(state.count)+1)*4096));
      for(unsigned i=0;i<PhxBoDirtyState::kPages;i++) assert(state.contains((uint64_t(i)+1)*4096));
      state.reset(99); assert(!state.valid && state.count==0 && state.pid==99 && !state.contains(4096)); ++cases; }
    for(int fault:{0,1,2}) {
        reset(); memset(gBoProfile,0,sizeof(gBoProfile)); gBoProfileMode=0; gBoProfilePid=17;
        IOAccelPhxNativeClient c; phxn_gem_create_in in{32768,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,0}; auto a=createArgs(in);
        c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr); memset(c.bos[1].kva,0xa5,32768);
        gBoProfileMode=3; auto f=freeArgs(1); c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr);
        if(fault==0)physicalFailure=3;
        if(fault==1)c.boDirtyState->pid=99;
        if(fault==2)in.bo_size=PhxBoDirtyState::kMaxBytes+4096;
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        auto &v=gBoProfile[2][0][0][fault==2?6:1];
        assert(v[kBpIdentityErrors]==(fault==0) && v[kBpDirtySkipped]==(fault==2));
        assert(v[kBpPreviousPages]==(fault==1?0:8) && v[kBpReusedPages]==(fault==0?7:0));
        for(auto byte:c.bos[1].md->bytes)assert(byte==0);
        assert(!c.boDirtyState->valid); gBoProfileMode=0;
        c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr); ++cases;
    }
    // Every byte position, including word/block tails, must veto skipping a clear.
    { alignas(8) uint8_t bytes[8192]{};
      assert(phxBoAllZero(bytes,sizeof(bytes)));
      for(unsigned i=0;i<sizeof(bytes);i++) { bytes[i]=1; assert(!phxBoAllZero(bytes,sizeof(bytes))); bytes[i]=0; ++cases; }
      for(unsigned n:{8u,16u,24u,32u,40u})assert(phxBoAllZero(bytes,n));
      assert(!phxBoAllZero(nullptr,8) && !phxBoAllZero(bytes+1,8) && !phxBoAllZero(bytes,7) && !phxBoAllZero(bytes,0)); }
    for(uint64_t size:{1048576ull,4194304ull,9437184ull,16777216ull,16781312ull})
      for(int knob:{0,1,2}) for(int mode:{0,1,2,3}) for(int pid:{0,17,99}) for(bool clean:{false,true})
       for(uint64_t domain:{uint64_t(PHX_AMDGPU_GEM_DOMAIN_VRAM),uint64_t(PHX_AMDGPU_GEM_DOMAIN_GTT)}) {
        reset(); memset(gBoProfile,0,sizeof(gBoProfile)); initiallyZero=clean;
        gBoZeroCheck=knob; gBoProfileMode=mode; gBoProfilePid=pid;
        IOAccelPhxNativeClient c; phxn_gem_create_in in{size,4096,domain,0};auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess);
        bool check=knob==1 && mode==1 && pid==17 && size>=4194304 && size<=16777216;
        assert(zeroCalls==unsigned(!(check&&clean)));
        for(auto byte:c.bos[1].md->bytes)assert(byte==0);
        unsigned bin=0;while(bin<6&&size>kBoProfileBounds[bin])bin++;
        auto &v=gBoProfile[0][0][domain==PHX_AMDGPU_GEM_DOMAIN_GTT?1:0][bin];
        assert(v[kBpZeroChecked]==int(check) && v[kBpZeroSkipped]==int(check&&clean));
        assert(v[kBpZeroFallback]==int(check&&!clean));
        assert(v[kBpZeroLegacy]==int(mode==1&&pid==17&&!check));
        if(mode==1&&pid==17)assert(v[kBpZeroWrittenBytes]==(check&&clean?0:int64_t(size)));
        gBoProfileMode=0; auto f=freeArgs(1);c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr); ++cases;
    }
    for(uint64_t size:{4194304ull,16777216ull})for(uint64_t p:{uint64_t(0),uint64_t(7),uint64_t(31),uint64_t(32),uint64_t(4095),uint64_t(4096),size-1}) {
        reset();memset(gBoProfile,0,sizeof(gBoProfile));initiallyZero=true;poisonByte=p;
        gBoZeroCheck=1;gBoProfileMode=1;gBoProfilePid=17;
        IOAccelPhxNativeClient c;phxn_gem_create_in in{size,4096,PHX_AMDGPU_GEM_DOMAIN_GTT,0};auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==kIOReturnSuccess && zeroCalls==1);
        for(auto byte:c.bos[1].md->bytes)assert(byte==0);
        unsigned bin=size==4194304?3:5;auto &v=gBoProfile[0][0][1][bin];
        assert(v[kBpZeroFallback]==1 && v[kBpZeroSkipped]==0 && v[kBpZeroWrittenBytes]==int64_t(size));
        gBoProfileMode=0;auto f=freeArgs(1);c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr); ++cases;
    }
    for(bool fail:{false,true}) {
        reset();memset(gBoProfile,0,sizeof(gBoProfile));initiallyZero=true;
        gBoZeroCheck=1;gBoProfileMode=1;gBoProfilePid=17;failFactory=fail;
        IOAccelPhxNativeClient c;c.visUsed=kVisTotal;
        phxn_gem_create_in in{4194304,4096,PHX_AMDGPU_GEM_DOMAIN_VRAM,PHX_AMDGPU_GEM_CREATE_NO_CPU_ACCESS};auto a=createArgs(in);
        assert(c.externalMethod(PHXN_SEL_BOCREATE,&a,nullptr,nullptr,nullptr)==(fail?kIOReturnNoMemory:kIOReturnSuccess));
        assert(zeroCalls==unsigned(!fail) && gBoProfile[0][0][0][3][kBpZeroChecked]==0);
        if(!fail) { assert(c.bos[1].bits&PHXN_PLACED_HI_POOL);gBoProfileMode=0;auto f=freeArgs(1);c.externalMethod(PHXN_SEL_BOFREE,&f,nullptr,nullptr,nullptr); }
        ++cases;
    }
    assert(gBoProfileWriters==0);
    printf("PASS %u actual-handler cases: guaranteed zeroing (default unconditional; selected full-check/fallback), alignment, accounting, allocation failure and release ordering.\n",cases);
    puts("The factory/destructor are MODELS: no claim that real XNU does/does not auto-prepare, zero or unwire; no hardware timing or GPU lifetime validation.");
}
'''
limits = "\n".join(line for line in source.splitlines() if any(
    line.startswith("static constexpr " + type_name + " " + name + " =")
    for type_name, name in (("uint64_t", "kVisTotal"), ("uint64_t", "kHiTotal"),
                            ("uint64_t", "kGttCap"), ("uint64_t", "kGttMaxBo"), ("int", "kMaxMaps"))))
assert len(limits.splitlines()) == 5
parts = [body(sig) for sig in (
    "static bool shape(", "IOAccelPhxNativeClient::Bo *IOAccelPhxNativeClient::findBo(",
    "IOReturn IOAccelPhxNativeClient::doBoCreate(", "IOReturn IOAccelPhxNativeClient::doBoFree(",
    "void IOAccelPhxNativeClient::boDirtyCapture(", "void IOAccelPhxNativeClient::boDirtyAudit(",
    "void IOAccelPhxNativeClient::boRelease(",
)]
external = body("IOReturn IOAccelPhxNativeClient::externalMethod(")
names = sorted(set(re.findall(r"\b(do\w+)\(a\)", external)) - {"doBoCreate", "doBoFree"})
stubs = "\n".join(f"    IOReturn {name}(IOExternalMethodArguments*) {{ return kIOReturnBadArgument; }}" for name in names)
stats = source[source.index("enum {\n    kBpCreate"):source.index("static void boProfileNote(")]
prefix = prefix.replace("__STATS__", stats + body("static void boProfileNote("))
prefix = prefix.replace("__STUBS__", stubs)
with tempfile.TemporaryDirectory(prefix="bo-lifecycle-", dir="/tmp/opencode") as d:
    cpp, exe = Path(d) / "test.cpp", Path(d) / "test"
    cpp.write_text(prefix.replace("__LIMITS__", limits) + "\n".join(parts) + external + suffix)
    subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-I" + str(root / "src/phxbringup"), str(cpp), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
