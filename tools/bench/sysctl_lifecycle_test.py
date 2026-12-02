#!/usr/bin/env python3
"""Extract actual lazy registration/stop blocks; compare every declared debug OID, run with stubs."""
from pathlib import Path
import argparse
import re
import subprocess
import tempfile

p=argparse.ArgumentParser()
p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[2]/'src/phxbringup/PhxBringup.cpp')
args=p.parse_args()
s=args.source.read_text()
declared=re.findall(r'SYSCTL_\w+\(_debug,\s*OID_AUTO,\s*(\w+)',s)
assert len(declared)==len(set(declared)), 'duplicate declarations'

def block(start):
    brace=s.index('{',start);depth=1;end=brace+1
    while depth:
        depth+=(s[end]=='{')-(s[end]=='}');end+=1
    return s[start:end]

register=block(s.index('if (!gSysctlUp && OSCompareAndSwap'))
stop_start=s.index('void PhxBringup::stop(')
unregister=block(s.index('if (gSysctlUp)',stop_start))
registered=re.findall(r'sysctl_register_oid\(&sysctl__debug_(\w+)\)',register)
unregistered=re.findall(r'sysctl_unregister_oid\(&sysctl__debug_(\w+)\)',unregister)
for name,entries in [('register',registered),('unregister',unregistered)]:
    assert len(entries)==len(set(entries)), ('duplicate',name)
    assert set(entries)==set(declared), (name,'missing',sorted(set(declared)-set(entries)),'extra',sorted(set(entries)-set(declared)))
prefix=r'''
#include <cassert>
#include <set>
struct Oid { unsigned id; };
static int gSysctlUp;
static std::set<unsigned> live;
static unsigned registrations, removals;
static bool OSCompareAndSwap(int old,int val,int *p) { if(*p!=old)return false;*p=val;return true; }
static void sysctl_register_oid(Oid *p) { assert(live.insert(p->id).second);registrations++; }
static void sysctl_unregister_oid(Oid *p) { assert(live.erase(p->id)==1);removals++; }
'''
declarations='\n'.join(f'static Oid sysctl__debug_{name}{{{i}}};' for i,name in enumerate(declared))
test=f'''
int main() {{
    stop(); assert(live.empty() && !registrations && !removals);
    open(); assert(live.size()=={len(declared)} && registrations=={len(declared)});
    open(); assert(registrations=={len(declared)});
    stop(); assert(live.empty() && !gSysctlUp && removals=={len(declared)});
    stop(); assert(removals=={len(declared)});
    open(); assert(live.size()=={len(declared)} && registrations=={2*len(declared)});
    stop(); assert(live.empty() && removals=={2*len(declared)});
}}
'''
with tempfile.TemporaryDirectory(prefix='sysctl-lifecycle-',dir='/tmp/opencode') as d:
    source=Path(d)/'test.cpp';exe=Path(d)/'test'
    source.write_text(prefix+declarations+'\nstatic void open() { '+register+' }\nstatic void stop() { '+unregister+' }\n'+test)
    subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',str(source),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print(f'PASS {len(declared)} declared debug OIDs: complete lazy registration, no duplicate open, paired stop/reopen (models)')
