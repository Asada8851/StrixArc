#!/usr/bin/env python3
"""Host correctness test of the actual vmPte/vmMap/vmUnmap bodies, not GPU timing.

Extracts the current source to compile it with modeled tables, physical segments,
clflush and TLB/lock assertions. No Apple headers, hardware or kernel required.
"""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "src/phxbringup/PhxBringup.cpp").read_text()


def body(signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


prefix = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <map>
#include <memory>
#include <vector>
#include <random>
using IOReturn = int;
using IOByteCount = uint64_t;
using addr64_t = uint64_t;
constexpr int kIOReturnSuccess=0, kIOReturnNotReady=1, kIOReturnNoMemory=2, kIOReturnVMError=3;
constexpr int kIOMemoryMapperNone=0;
__PTE_CONSTANTS__
static int gVmPteBatch;
struct alignas(4096) Table { uint64_t cpu[512]={}, gpu[512]={}; };
struct Lock { bool held=false; };
static Lock lock;
static std::map<uint64_t, std::unique_ptr<Table>> tables;
static unsigned flushes, tlbs, segmentCalls, allocCalls;
static int failAlloc=-1;
static void visible() {
    assert(lock.held);
    for (auto &t:tables) assert(!memcmp(t.second->cpu,t.second->gpu,4096));
}
static void IOLockLock(Lock *l) { assert(!l->held); l->held=true; }
static void IOLockUnlock(Lock *l) { visible(); assert(l->held); l->held=false; }
static void flushLine(const volatile void *p) {
    assert(lock.held); ++flushes;
    uintptr_t line=reinterpret_cast<uintptr_t>(p)&~uintptr_t(63);
    bool found=false;
    for(auto &t:tables) {
        uintptr_t base=reinterpret_cast<uintptr_t>(t.second->cpu);
        if(line>=base && line<base+4096) {
            memcpy(reinterpret_cast<char*>(t.second->gpu)+(line-base),reinterpret_cast<void*>(line),64);
            found=true; break;
        }
    }
    assert(found);
}
struct IOMemoryDescriptor {
    uint64_t off=0;
    int fail=-1;
    addr64_t getPhysicalSegment(uint64_t pos, IOByteCount *len, int) {
        assert(lock.held && pos>=off && (pos-off)%4096==0);
        unsigned i=(pos-off)/4096; ++segmentCalls; *len=4096;
        // Deliberately physically noncontiguous BO pages.
        return int(i)==fail ? 0 : 0x10000000ull+uint64_t(i)*8192;
    }
};
struct VmCtx { uint64_t phys=4096; uint32_t used=1,pages=10000,hw=8; };
class PhxBringup {
public:
    VmCtx vm[1]; Lock *gpuLock=&lock;
    bool vmCtx(uint32_t handle) { return handle==1; }
    uint64_t *ptTable(VmCtx &,uint64_t phys) {
        auto t=tables.find(phys); return t==tables.end()?nullptr:t->second->cpu;
    }
    uint64_t ptTablePhys(VmCtx &,uint32_t i) {
        if(int(allocCalls++)==failAlloc) return 0;
        uint64_t phys=(uint64_t(i)+1)*4096;
        tables.emplace(phys,std::make_unique<Table>()); return phys;
    }
    void vmFlushTlb(uint32_t vmid) const { assert(vmid==8); visible(); ++tlbs; }
    uint64_t *vmPte(VmCtx &,uint64_t,bool);
    IOReturn vmMap(uint32_t,uint64_t,IOMemoryDescriptor*,uint64_t,uint64_t,bool);
    IOReturn vmUnmap(uint32_t,uint64_t,uint64_t);
};
'''
suffix = r'''
struct Result {
    std::vector<uint64_t> image; unsigned mapFlush,unmapFlush,seg,tlb,used; int ret;
};
static Result run(int batch,uint64_t va,unsigned n,int physicalFail,int allocationFail,
                  bool ro,bool bound,bool sparse,unsigned pageLimit=10000) {
    tables.clear(); tables.emplace(4096,std::make_unique<Table>());
    gVmPteBatch=batch; flushes=tlbs=segmentCalls=allocCalls=0; failAlloc=allocationFail;
    PhxBringup b; b.vm[0].hw=bound?8:0; b.vm[0].pages=pageLimit;
    IOMemoryDescriptor md; md.off=12288; md.fail=physicalFail;
    assert(b.vmMap(0,va,&md,md.off,n*4096ull,ro)==kIOReturnNotReady);
    assert(flushes==0 && segmentCalls==0);
    int r=b.vmMap(1,va,&md,md.off,n*4096ull,ro);
    unsigned written=0;
    for(unsigned i=0;i<n;++i) {
        uint64_t *p=b.vmPte(b.vm[0],va+uint64_t(i)*4096,false);
        if(p && *p) {
            uint64_t expected=(0x10000000ull+uint64_t(i)*8192)|(ro?kPteSysFlags&~kPteWrite:kPteSysFlags);
            assert(*p==expected); ++written;
        }
    }
    if(physicalFail>=0 && allocationFail<0 && pageLimit==10000)
        assert(written==unsigned(physicalFail) && r==kIOReturnVMError);
    if(physicalFail<0 && allocationFail<0 && pageLimit==10000)
        assert(written==n && r==kIOReturnSuccess);
    Result result; result.ret=r; result.mapFlush=flushes; result.seg=segmentCalls;
    result.used=b.vm[0].used;
    for(auto &t:tables) for(auto v:t.second->cpu) result.image.push_back(v);
    if(sparse) {
        // Punch discontiguous leaves first; full unmap still writes existing zero PTEs.
        for(unsigned i=0;i<n;i+=17) b.vmUnmap(1,va+uint64_t(i)*4096,4096);
    }
    unsigned before=flushes;
    // Includes missing leaf tables before/after the mapped interval, and directory boundaries.
    b.vmUnmap(1,va>=4096?va-4096:va,(n+2ull)*4096);
    result.unmapFlush=flushes-before; result.tlb=tlbs;
    for(unsigned i=0;i<n;++i) {
        auto p=b.vmPte(b.vm[0],va+uint64_t(i)*4096,false); assert(!p || !*p);
    }
    assert(!lock.held);
    return result;
}
static void compare(uint64_t va,unsigned n,int pf=-1,int af=-1,bool ro=false,bool bound=true,bool sparse=false,unsigned limit=10000) {
    auto a=run(0,va,n,pf,af,ro,bound,sparse,limit), b=run(1,va,n,pf,af,ro,bound,sparse,limit);
    assert(a.image==b.image && a.ret==b.ret && a.seg==b.seg && a.tlb==b.tlb && a.used==b.used);
    assert(b.mapFlush<=a.mapFlush && b.unmapFlush<=a.unmapFlush);
}
int main() {
    unsigned cases=0;
    for(auto va:{0x20000000ull,0x1ff000ull,0x3ffff000ull,0x7ffffff000ull})
      for(unsigned n:{0,1,2,7,8,9,511,512,513,1025,4096})
       for(bool ro:{false,true}) for(bool bound:{false,true}) {
        compare(va,n,-1,-1,ro,bound,true); ++cases;
       }
    for(int fail=0;fail<32;++fail) { compare(0x1ff000,40,fail); ++cases; }
    for(int fail:{511,512,513,1023}) { compare(0x20000000,1025,fail); ++cases; }
    for(int fail=0;fail<7;++fail) { compare(0x1ff000,1025,-1,fail); ++cases; }
    for(unsigned limit=1;limit<8;++limit) { compare(0x1ff000,1025,-1,-1,false,true,false,limit); ++cases; }
    std::mt19937 rng(101);
    for(int i=0;i<300;++i) {
        unsigned n=1+rng()%1025; uint64_t va=(uint64_t(rng()%0x1000000)+1)*4096;
        compare(va,n,(rng()%2)?int(rng()%n):-1,-1,rng()%2,rng()%2,rng()%2); ++cases;
    }
    auto a=run(0,0x20000000,4096,-1,-1,false,true,false);
    auto b=run(1,0x20000000,4096,-1,-1,false,true,false);
    // 2 upper directory entries + 8 leaf-table links, then 4096 entries / 512 leaf lines.
    assert(a.mapFlush-b.mapFlush==3584);
    printf("PASS %u paired cases; 16MiB MAP flushes %u -> %u (parents included).\n",cases,a.mapFlush,b.mapFlush);
    puts("Exact source loops; flush visibility before TLB/unlock, partial errors, sparse tables, RO flags, table boundaries, bound/unbound, zero size. Not a hardware test.");
}
'''
parts = [body(s) for s in (
    "static inline void flushPteLine(",
    "uint64_t *PhxBringup::vmPte(",
    "IOReturn PhxBringup::vmMap(",
    "IOReturn PhxBringup::vmUnmap(",
)]
constants = "\n".join(line for line in source.splitlines() if any(
    line.startswith("static constexpr uint64_t " + name + " =")
    for name in ("kPtAddrMask", "kPteSysFlags", "kPteWrite")))
assert len(constants.splitlines()) == 3
prefix = prefix.replace("__PTE_CONSTANTS__", constants)
with tempfile.TemporaryDirectory(prefix="pte-test-", dir="/tmp/opencode") as d:
    cpp = Path(d) / "test.cpp"
    cpp.write_text(prefix + "\n".join(parts) + suffix)
    exe = Path(d) / "test"
    subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-O1", "-g",
                    "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                    str(cpp), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
