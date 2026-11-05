#!/usr/bin/env python3
"""sample_main.py: WindowServer's main thread in a `sample` report, in ms per frame, for comparing ws_perf's passes.

  sample_main.py <sample report> <frames in the sampled seconds> [--kids SYMBOL ...]
The idle wait is the main loop's own mach_msg; everything else is busy, split into the frames entered through our driver
(the first NVMTL / nvmtl / RADV frame on each stack, so nested calls count once) and the rest, the system's code. --kids
also prints a symbol's direct children (all its occurrences). The profiler slows the process down: compare the shares and
the passes taken the same way, not the absolute numbers. `sample` takes 5 s here (ws_perf.sh).
"""
import re
import sys
from collections import Counter

SECONDS = 5.0
OURS = re.compile(r'^([-+]\[NVMTL|nvmtl_|nvtp_|radv_|vk_|amdgpu_|ac_|acd_|nvlw|nvpc)')
THREAD = re.compile(r'^    (\d+) Thread_\d+(.*)$')
NODE = re.compile(r'^    ([+!:| ]*?)(\d+) (.+?)  \(in ')


def main():
    path, frames = sys.argv[1], float(sys.argv[2])
    want = sys.argv[sys.argv.index('--kids') + 1:] if '--kids' in sys.argv else []
    first, kids = Counter(), {w: Counter() for w in want}
    total = idle = 0
    inside, stack = False, []
    for ln in open(path, errors='replace'):
        if ln.startswith('Total number in stack'):
            break
        m = THREAD.match(ln)
        if m:
            inside, stack = 'ws_main_thread' in m.group(2), []
            if inside:
                total = int(m.group(1))
            continue
        m = NODE.match(ln) if inside else None
        if not m:
            continue
        depth, n, name = len(m.group(1)), int(m.group(2)), m.group(3)
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack and stack[-1][1] == 'CGXRunOneServicesPass' and name in ('mach_msg', 'mach_msg_overwrite'):
            idle += n
        if OURS.match(name) and not any(OURS.match(s[1]) for s in stack):
            first[name[:70]] += n
        for w in want:
            if stack and stack[-1][1].startswith(w):
                kids[w][name[:90]] += n
        stack.append((depth, name))
    ms = lambda s: s * (SECONDS * 1000 / total) / frames if total and frames else 0
    ours = sum(first.values())
    print(f'{total} samples, {frames:.0f} frames: busy {100 * (total - idle) / max(total, 1):.0f}% = {ms(total - idle):.1f} ms/frame, '
          f'idle {ms(idle):.1f}; our driver {ms(ours):.1f}, the system {ms(total - idle - ours):.1f}')
    for k, v in first.most_common(10):
        print(f'  {ms(v):5.2f}  {k}')
    for w in want:
        print(f'  -- in {w}:')
        for k, v in kids[w].most_common(10):
            print(f'  {ms(v):5.2f}  {k}')


if __name__ == '__main__':
    main()
