#!/usr/bin/env python3
"""decode_fault_dump_bench.py: tools/bench/decode_fault_dump.py on files laid out the way PhxBringup 51 writes them
(F1IB v2: 256-byte record headers, called IBs, an exact-mode pair; the hunt's text) - run before a hardware round."""
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEC = os.path.join(HERE, 'decode_fault_dump.py')


def rec(kind, idx, fault, ibs, vm=3):
    """one IbRec: used, kind, idx, ring, ctx, nib, pid, proc[20], fault, ib[8]{va, dw, copied, parent, at}, dwUsed, vm"""
    data, meta = [], []
    for va, words, parent in ibs:
        meta.append((va, len(words), len(words), parent, len(data)))
        data += words
    h = struct.pack('<6Ii20sQ', 1, kind, idx, 1, 1, len(ibs), 156, b'WindowServer', fault)
    for i in range(8):
        h += struct.pack('<QIIII', *(meta[i] if i < len(meta) else (0, 0, 0, 0, 0)))
    h += struct.pack('<II', len(data), vm)
    assert len(h) == 256
    return h + struct.pack('<%dI' % len(data), *data)


def run(*args):
    r = subprocess.run([sys.executable, '-I', DEC] + list(args), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


call = [0xc0023f00, 0x00015000, 0xffff8001, 0x000000f0, 0xc0021000, 0, 0, 0]
pre = [0xc0012800, 0x80000000, 0x80000000, 0xc0001200, 0]          # CONTEXT_CONTROL, CLEAR_STATE
body_ok = [0xc0016900, 0x81, 0x1, 0xc0012d00, 3, 2]
body_bad = [0xc0016900, 0x81, 0x1, 0xc0055000, 0x60200000, 0x02420000, 0xffff8000, 0x02420000, 0xffff8000, 0x800000c0]
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, 'ibs.bin')
    recs = [rec(0, 1, 0, [(0x80010002b000, call, 0), (0x800100001000, body_ok, 0), (0x800100015000, pre, 1)]),
            rec(2, 9, 5, [(0x80010002b000, call, 0), (0x800100002000, body_bad, 0), (0x800100015000, pre, 1)]),
            rec(3, 8, 5, [(0x80010002b000, call, 0), (0x800100001000, body_ok, 0), (0x800100015000, pre, 1)])]
    open(f, 'wb').write(struct.pack('<4I', 0x42493146, 2, len(recs), 0) + b''.join(recs))
    out = run(f, '--va', '0x12b0a5788000')
    assert 'F1 IB capture v2: 3 record(s)' in out, out
    assert 'IB 2: va 0x800100015000, 5 dw (5 captured), called from IB 0' in out, out
    assert 'CLEAR_STATE' in out and 'EXACT: faulted, fault #5' in out and 'clean one before fault #5' in out, out
    assert '1 packet(s) only in the faulting one, 1 only in the clean one' in out, out
    assert '+ op 0x50' in out and '- DRAW_INDEX_2' in out, out
    print('PASS: F1IB v2: called IBs, exact-mode pair and the packets that differ')

    h1, h2 = os.path.join(d, 'h1.txt'), os.path.join(d, 'h2.txt')
    open(h1, 'w').write('hunt: page 0x12b0a5788 (va 0x12b0a5788000) ...\nhits: 3 (...)\nnear ...\n'
                        'hit 0x002575100 address | 0 0 [0 0] 0 0 0 0\nhit 0x0e8000010 >>8     | 0 0 [0 0] 0 0 0 0\n'
                        'hit 0x100000000 page    | 0 0 [0 0] 0 0 0 0\n')
    open(h2, 'w').write('hunt: page 0x96b2855da (va 0x96b2855da000) ...\nhits: 2\nnear ...\n'
                        'hit 0x002575100 address | 0 0 [0 0] 0 0 0 0\nmore hits (offset/kind): 0x7000004/1\n')
    out = run('--hunt', h1, h2)
    assert 'gfx MQD +0x100' in out and 'offsets hit in all 2 boots: 1' in out, out
    assert '0x007000004 >>8' in out and 'SDMA test areas' in out, out
    print('PASS: hunt files: offsets named after the VRAM layout, two boots intersected')
print('decode_fault_dump_bench: all passed')
