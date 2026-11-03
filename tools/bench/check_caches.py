#!/usr/bin/env python3
"""check_caches.py: the Metal plugin's on-disk caches, checked on Linux - a folder caches_aside.sh moved aside (copied
to the stick), or any spvcache/aircache. After the GPU hung ~40 s after every login on 2026-11-02 whatever kext and
plugin ran, and moving the caches aside (with a rollback and a cold boot) ended it, the question is whether a cache
entry was damaged. Each file is read for what it is:
  SPIR-V (the translated shaders: spvcache *.spv)          -> spirv-val (Vulkan 1.3, scalar block layout)
  NVLW (W2b lowered shaders: <hash>.lower.<tag>.c3.spv)     -> header, length and FNV-1a, then spirv-val on the payload
  NVPCACHE (W2b pipeline files: nvmtl-pcache-<prog>.bin)    -> header, length and FNV-1a
  anything else                                             -> counted by kind (empty files are reported)
A file that fails is listed with the validator's first line; the summary groups failures by that line, so one damaged
file stands out from a rule every module breaks the same way.
  tools/bench/check_caches.py <folder> [--jobs N] [--spirv-val PATH] [--show N]
"""
import collections
import concurrent.futures
import os
import struct
import subprocess
import sys
import tempfile

SPV = 0x07230203
NVLW = 0x574c564e
FNV_OFF, FNV_PRIME = 0xcbf29ce484222325, 0x100000001b3


def fnv(b):
    h = FNV_OFF
    for x in b:
        h = ((h ^ x) * FNV_PRIME) & 0xffffffffffffffff
    return h


def spirv_val(tool, data):
    with tempfile.NamedTemporaryFile(suffix='.spv') as t:
        t.write(data)
        t.flush()
        r = subprocess.run([tool, '--target-env', 'vulkan1.3', '--scalar-block-layout', t.name],
                           capture_output=True, text=True)
    if r.returncode == 0:
        return None
    first = (r.stderr or r.stdout).strip().splitlines()
    return first[0] if first else f'spirv-val exit {r.returncode}'


def check(path, tool):
    """(kind, problem or None)"""
    try:
        b = open(path, 'rb').read()
    except OSError as e:
        return 'unreadable', str(e)
    if not b:
        return 'empty', 'empty file'
    if len(b) >= 4 and struct.unpack_from('<I', b)[0] == SPV:
        if len(b) % 4 or len(b) < 20:
            return 'spirv', f'length {len(b)} is not a whole SPIR-V module'
        return 'spirv', spirv_val(tool, b)
    if len(b) >= 4 and struct.unpack_from('<I', b)[0] == NVLW:
        if len(b) < 40:
            return 'nvlw', 'shorter than its header'
        magic, ver, i0, i1, i2, i3, n, pad, s = struct.unpack_from('<IIIIIIIIQ', b)
        body = b[40:]
        if ver != 1 or n != len(body):
            return 'nvlw', f'version {ver}, length {n} vs {len(body)} on disk'
        if fnv(body) != s:
            return 'nvlw', 'checksum does not match'
        return 'nvlw', spirv_val(tool, body)
    if b[:8] == b'NVPCACHE':
        if len(b) < 48:
            return 'pcache', 'shorter than its header'
        ver, hs, isz, imt, n, s = struct.unpack_from('<IIQqQQ', b, 8)
        body = b[hs:]
        if ver != 1 or hs != 48 or n != len(body):
            return 'pcache', f'version {ver}, header {hs}, length {n} vs {len(body)} on disk'
        return 'pcache', None if fnv(body) == s else 'checksum does not match'
    ext = os.path.splitext(path)[1].lower() or '(none)'
    return 'other' + ext, None


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith('-'):
        sys.exit(__doc__)
    root, jobs, tool, show = args[0], os.cpu_count() or 4, 'spirv-val', 40
    for i, a in enumerate(args):
        if a == '--jobs': jobs = int(args[i + 1])
        if a == '--spirv-val': tool = args[i + 1]
        if a == '--show': show = int(args[i + 1])
    files = [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs]
    kinds, bad, groups = collections.Counter(), [], collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex:
        for path, (kind, problem) in zip(files, ex.map(lambda p: check(p, tool), files)):
            kinds[kind] += 1
            if problem:
                bad.append((path, kind, problem))
                groups[(kind, problem.split(':', 2)[-1].strip()[:120])] += 1
    print(f'{len(files)} files under {root}')
    for k, n in sorted(kinds.items(), key=lambda x: -x[1]):
        print(f'  {n:6d}  {k}')
    print(f'{len(bad)} failed')
    for (kind, msg), n in groups.most_common(20):
        print(f'  {n:6d}  {kind}: {msg}')
    for path, kind, problem in bad[:show]:
        print(f'  {os.path.relpath(path, root)}  [{kind}]  {problem[:160]}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
