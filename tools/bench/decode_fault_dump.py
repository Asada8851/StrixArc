#!/usr/bin/env python3
"""decode_fault_dump.py: PhxBringup 49's first-fault snapshot (sysctl -b debug.phxvm_fault_dump, saved by ws_perf and
nullarc_logs as gpu-fault-dump.bin), read on Linux. The snapshot holds what the CP was working from when the first GPU VM
fault of the boot was seen: both queues' MQDs, the rings and their write-back pages. Printed:
  the MQDs' non-zero dwords, the fields mesboot sets named (tools/phxctl/mesboot.c gfx_via_mes, mqd_build);
  each ring as PM4 packets, the one at the write-back read pointer marked;
  --va ADDR (the faulting address from gpu-faults.txt): every place in the snapshot a 64-bit value, a page number
  (address >> 12) or a 256-byte-unit address (>> 8) holds that address's page - where a garbage address could come from.
  tools/bench/decode_fault_dump.py gpu-fault-dump.bin [--va 0x16b1955c0000] [--ring-window 64]
PhxBringup 50's IB file (sysctl -b debug.phxvm_fault_ibs, gpu-fault-ibs.bin) is read too: each captured submission's
IBs as PM4 packets (the first 4 of the boot; the latest one as it was at each of the first 3 faults), and with --va the
places in them that hold the faulting page. Build 50 (v1) shows an IB another one calls only as the packet; build 51
(v2) captures the called IBs too (marked "called from IB k"), and in exact mode (debug.phxvm_fault_sync) the submission a
fault was pinned to beside the last clean one before it, with the packets that differ between the two.
  tools/bench/decode_fault_dump.py gpu-fault-ibs.bin [--va ...] [--all]   (--all: every packet, not the first 200)
PhxBringup 51's hunt (sysctl -n debug.phxvm_fault_hunt, gpu-fault-hunt.txt): the carve-out offsets holding the faulting
page, named after mesboot's / the kext's VRAM layout; with two or more files (different boots: a different address
each time) the offsets every boot hit - where the CP reads the address from.
  tools/bench/decode_fault_dump.py --hunt gpu-fault-hunt.txt [more boots' gpu-fault-hunt.txt ...]
"""
import re
import struct
import sys

# gfx MQD dwords mesboot fills (v11_gfx_mqd), by index
GFX_MQD = {128: 'cp_mqd_base_addr lo', 129: 'cp_mqd_base_addr hi', 130: 'cp_gfx_hqd_active', 131: 'cp_gfx_hqd_vmid',
           134: 'cp_gfx_hqd_queue_priority', 135: 'cp_gfx_hqd_quantum', 136: 'cp_gfx_hqd_base lo', 137: 'cp_gfx_hqd_base hi',
           138: 'cp_gfx_hqd_rptr', 139: 'cp_gfx_hqd_rptr_addr lo', 140: 'cp_gfx_hqd_rptr_addr hi',
           141: 'cp_rb_wptr_poll_addr lo', 142: 'cp_rb_wptr_poll_addr hi', 143: 'cp_rb_doorbell_control',
           145: 'cp_gfx_hqd_cntl', 149: 'cp_gfx_hqd_wptr', 150: 'cp_gfx_hqd_wptr_hi', 162: 'cp_gfx_mqd_control'}
# PM4 type-3 opcodes (Linux nvd.h / soc21) that show up on these rings
OPS = {0x10: 'NOP', 0x12: 'CLEAR_STATE', 0x15: 'DISPATCH_DIRECT', 0x22: 'COND_EXEC', 0x26: 'DRAW_INDEX_AUTO',
       0x28: 'CONTEXT_CONTROL', 0x2D: 'DRAW_INDEX_2', 0x33: 'INDIRECT_BUFFER_CNST', 0x37: 'WRITE_DATA', 0x3C: 'WAIT_REG_MEM',
       0x3F: 'INDIRECT_BUFFER', 0x40: 'COPY_DATA', 0x42: 'PFP_SYNC_ME', 0x46: 'EVENT_WRITE', 0x49: 'RELEASE_MEM',
       0x4A: 'PREAMBLE_CNTL', 0x58: 'ACQUIRE_MEM', 0x68: 'SET_CONFIG_REG', 0x69: 'SET_CONTEXT_REG', 0x76: 'SET_SH_REG',
       0x79: 'SET_UCONFIG_REG', 0x91: 'SET_Q_PREEMPTION_MODE', 0xA0: 'SET_RESOURCES', 0xA2: 'MAP_QUEUES',
       0xA3: 'UNMAP_QUEUES', 0xAA: 'LOAD_UCONFIG_REG', 0xC5: 'DISPATCH_TASKMESH_GFX'}


def sections(b):
    magic, ver, nsec, n = struct.unpack_from('<4I', b)
    if magic != 0x50443146:
        sys.exit('not an F1 snapshot (magic 0x%08x)' % magic)
    o, out = 16, []
    for _ in range(nsec):
        name = b[o:o + 24].split(b'\0')[0].decode(errors='replace')
        off, ln = struct.unpack_from('<II', b, o + 24)
        out.append((name, off, b[o + 32:o + 32 + ln]))
        o += 32 + ln
    return ver, n, out


def dw(data):
    return struct.unpack_from('<%dI' % (len(data) // 4), data)


def pm4(words, mark, window):
    lo, hi = max(0, mark - window), min(len(words), mark + window)
    i = 0
    while i < len(words):
        h = words[i]
        t = h >> 30
        n = ((h >> 16) & 0x3fff) + 2 if t == 3 else 1
        if lo <= i < hi or i <= mark < i + n:
            op = OPS.get((h >> 8) & 0xff, 'op 0x%02x' % ((h >> 8) & 0xff)) if t == 3 else ('type %d' % t if h else '0')
            body = ' '.join('%08x' % w for w in words[i + 1:min(i + n, i + 9)])
            print('  %s%5d  %08x  %-22s %s%s' % ('>>' if i <= mark < i + n else '  ', i, h, op, body,
                                                 ' ...' if n > 9 else ''))
        i += max(n, 1)


def find_page(words, page, where):
    hits = 0
    for i in range(len(words)):
        cands = [('dword = page lo', words[i] == page & 0xffffffff and page >> 32 == 0)]
        if i + 1 < len(words):
            q = words[i] | (words[i + 1] << 32)
            cands += [('u64 >> 12', q >> 12 == page), ('u64 (>>8 units) >> 4', q >> 4 == page)]
        for what, ok in cands:
            if ok and (words[i] or (i + 1 < len(words) and words[i + 1])):
                print('  %s dword %d: %s' % (where, i, what))
                hits += 1
    return hits


KINDS = {0: 'as sent', 1: 'latest at fault #%d', 2: 'EXACT: faulted, fault #%d', 3: 'clean one before fault #%d'}


def packets(words):
    """(header, body) per PM4 packet, as the CP walks them"""
    out, i = [], 0
    while i < len(words):
        h = words[i]
        t = h >> 30
        n = ((h >> 16) & 0x3fff) + 2 if t in (0, 3) else 1
        out.append(tuple(words[i:i + n]))
        i += n
    return out


def ibs_v2(b, va, every):
    _, ver, n, _ = struct.unpack_from('<4I', b)
    o = 16
    print('F1 IB capture v%d: %d record(s)' % (ver, n))
    hits, recs = 0, []
    for _ in range(n):
        used, kind, idx, ring, ctx, nib, pid = struct.unpack_from('<6Ii', b, o)
        proc = b[o + 28:o + 48].split(b'\0')[0].decode(errors='replace')
        fault, = struct.unpack_from('<Q', b, o + 48)
        meta = [struct.unpack_from('<QIIII', b, o + 56 + 24 * i) for i in range(8)]
        dw_used, vm = struct.unpack_from('<II', b, o + 248)
        data = struct.unpack_from('<%dI' % dw_used, b, o + 256) if dw_used else ()
        o += 256 + 4 * dw_used
        what = KINDS.get(kind, 'kind %d' % kind)
        what = what % fault if kind in (1, 2, 3) else what
        print('== submission %d (%s) ring %s, client ctx %d (VM %d), %s[%d]: %d IB(s)' % (
            idx, what, ['compute', 'gfx', 'vcn'][ring] if ring < 3 else ring, ctx, vm, proc, pid, nib))
        ibl = []
        for i in range(nib):
            ibva, dwn, copied, parent, at = meta[i]
            w = list(data[at:at + copied])
            ibl.append((ibva, w))
            print('  -- IB %d: va 0x%x, %d dw (%d captured)%s' % (i, ibva, dwn, copied,
                                                                  ', called from IB %d' % (parent - 1) if parent else ''))
            if w:
                pm4(w, -1, len(w) if every else 100)
            if va is not None and w:
                hits += find_page(w, va >> 12, 'submission %d IB %d' % (idx, i))
        recs.append((kind, fault, idx, ibl))
    # exact mode: the faulting submission against the clean one before it, packet by packet (headers and bodies)
    for kind, fault, idx, ibl in recs:
        if kind != 2:
            continue
        clean = [r for r in recs if r[0] == 3 and r[1] == fault]
        if not clean:
            print('== fault #%d: no clean submission of the same client before it to compare with' % fault)
            continue
        a = [p for _, w in ibl for p in packets(w)]
        c = [p for _, w in clean[0][3] for p in packets(w)]
        only_a = [p for p in a if p not in c]
        only_c = [p for p in c if p not in a]
        print('== fault #%d: submission %d vs the clean submission %d: %d packet(s) only in the faulting one, %d only in '
              'the clean one' % (fault, idx, clean[0][2], len(only_a), len(only_c)))
        for tag, lst in (('+', only_a), ('-', only_c)):
            for p in lst[:40]:
                op = OPS.get((p[0] >> 8) & 0xff, 'op 0x%02x' % ((p[0] >> 8) & 0xff)) if p[0] >> 30 == 3 else 'type %d' % (p[0] >> 30)
                print('  %s %-22s %s' % (tag, op, ' '.join('%08x' % x for x in p[1:9])))
    if va is not None:
        print('== the faulting page 0x%x in the IBs: %d place(s)' % (va >> 12, hits))


# where mesboot and PhxBringup put things in the carve-out (tools/phxctl/mesboot.c, PhxNativeABI.h)
LAYOUT = [(0x1400000, 0x1000000, 'Phoenix TMR'), (0x2000000, 0x400000, 'mesboot SDMA/old rings'),
          (0x2400000, 0x100000, 'GART page table'), (0x2500000, 0x10000, 'KIQ ring/wb/MQD/EOP'),
          (0x2510000, 0x10000, 'MES scheduler ring/wb/MQD/EOP'), (0x2520000, 0x10000, 'TESTBUF'),
          (0x2530000, 0x10000, 'MEC queue'), (0x2540000, 0x10000, 'compute queue ring/wb/MQD/EOP'),
          (0x2550000, 0x20000, 'compute fence / misc'), (0x2570000, 0x4000, 'gfx ring'), (0x2574000, 0x1000, 'gfx wb'),
          (0x2575000, 0x1000, 'gfx MQD'), (0x2576000, 0x1000, 'gfx clear-state buffer'), (0x2580000, 0x10000, 'gfx fence'),
          (0x2590000, 0x10000, 'MES resource_1'), (0x25a0000, 0x260000, 'mesboot region (zeroed), unused'),
          (0x2800000, 0x1000, 'dummy page'), (0x3000000, 0x1000000, 'PSP ring/cmd/fence'),
          (0x4000000, 0x1000000, 'fw_buf (firmware staging)'), (0x6000000, 0x1000000, 'SDMA0 ring/wb/IB/VMID 7 tables'),
          (0x7000000, 0x200000, 'SDMA test areas'), (0x8000000, 0x2000000, 'SDMA frame'),
          (0xa800000, 0x2000000, 'flip test frame'), (0xe000000, 0x100000, 'VCN ring/fence')]


def where(off):
    for base, ln, name in LAYOUT:
        if base <= off < base + ln:
            return '%s +0x%x' % (name, off - base)
    return 'below the BAR' if off < 0x10000000 else 'past the BAR (client memory / free)'


def hunt(files):
    sets = []
    for f in files:
        txt = open(f, errors='replace').read()
        head = txt.splitlines()[0] if txt else ''
        offs = {}
        for m in re.finditer(r'^hit 0x([0-9a-f]+) (\S+)', txt, re.M):
            offs[int(m.group(1), 16)] = m.group(2)
        for m in re.finditer(r' 0x([0-9a-f]+)/(\d)', txt):
            offs[int(m.group(1), 16)] = ['address', '>>8', 'page'][int(m.group(2))]
        print('== %s\n   %s' % (f, head))
        for line in txt.splitlines()[1:3]:
            print('   ' + line)
        for off in sorted(offs)[:64]:
            print('   0x%09x %-7s %s' % (off, offs[off], where(off)))
        if len(offs) > 64:
            print('   ... %d more' % (len(offs) - 64))
        sets.append(set(offs))
    if len(sets) > 1:
        common = set.intersection(*sets)
        print('== offsets hit in all %d boots: %d' % (len(sets), len(common)))
        for off in sorted(common):
            print('   0x%09x %s' % (off, where(off)))


def ibs(b, va, every):
    magic, ver, n, _ = struct.unpack_from('<4I', b)
    if ver >= 2:
        return ibs_v2(b, va, every)
    o = 16
    print('F1 IB capture v%d: %d submission(s)' % (ver, n))
    hits = 0
    for _ in range(n):
        used, kind, idx, ring, ctx, nib, pid = struct.unpack_from('<6Ii', b, o)
        proc = b[o + 28:o + 48].split(b'\0')[0].decode(errors='replace')
        fault, = struct.unpack_from('<Q', b, o + 48)
        meta = [struct.unpack_from('<QII', b, o + 56 + 16 * i) for i in range(4)]
        o += 120
        print('== submission %d (%s) ring %s, client ctx %d, %s[%d]: %d IB(s)' % (
            idx, 'at fault #%d' % fault if kind else 'as sent', ['compute', 'gfx', 'vcn'][ring] if ring < 3 else ring,
            ctx, proc, pid, nib))
        for i in range(nib):
            ibva, dwn, copied = meta[i]
            w = struct.unpack_from('<%dI' % copied, b, o) if copied else ()
            o += 4 * copied
            print('  -- IB %d: va 0x%x, %d dw (%d captured)' % (i, ibva, dwn, copied))
            if w:
                pm4(list(w), -1, len(w) if every else 100)
            if va is not None and w:
                hits += find_page(w, va >> 12, 'submission %d IB %d' % (idx, i))
    if va is not None:
        print('== the faulting page 0x%x in the IBs: %d place(s)' % (va >> 12, hits))


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == '--hunt':
        return hunt(a[1:])
    va = int(a[a.index('--va') + 1], 0) if '--va' in a else None
    win = int(a[a.index('--ring-window') + 1]) if '--ring-window' in a else 64
    raw = open(a[0], 'rb').read()
    if raw[:4] == b'F1IB':
        return ibs(raw, va, '--all' in a)
    ver, n, secs = sections(raw)
    print('F1 snapshot v%d of fault #%d: %s' % (ver, n, ', '.join('%s (%d B @VRAM 0x%x)' % (s, len(d), o) for s, o, d in secs)))
    wb = {s.split()[0]: dw(d) for s, _, d in secs if s.endswith(' wb')}
    for name, off, data in secs:
        w = dw(data)
        if name.endswith('MQD'):
            print('== %s (VRAM 0x%x): non-zero dwords' % (name, off))
            for i, v in enumerate(w):
                if v:
                    print('  [%3d] 0x%08x  %s' % (i, v, GFX_MQD.get(i, '') if name.startswith('gfx') else ''))
        elif name.endswith('ring'):
            q = name.split()[0]
            rptr = wb[q][0] % len(w) if q in wb and w else 0
            print('== %s (VRAM 0x%x, %d dw): packets around the write-back read pointer %d' % (name, off, len(w), rptr))
            pm4(w, rptr, win)
        elif name.endswith('wb'):
            print('== %s (VRAM 0x%x): %s' % (name, off, ' '.join('%08x' % v for v in w[:16])))
    if va is not None:
        page = va >> 12
        print('== where the snapshot holds the faulting page 0x%x (va 0x%x)' % (page, va))
        hits = 0
        for name, off, data in secs:
            w = dw(data)
            for i in range(len(w)):
                cands = [('dword = page lo', w[i] == page & 0xffffffff and page >> 32 == 0)]
                if i + 1 < len(w):
                    q = w[i] | (w[i + 1] << 32)
                    cands += [('u64 >> 12', q >> 12 == page), ('u64 (>>8 units) >> 4', q >> 4 == page)]
                for what, ok in cands:
                    if ok and (w[i] or (i + 1 < len(w) and w[i + 1])):
                        print('  %s dword %d (VRAM 0x%x): %s' % (name, i, off + 4 * i, what))
                        hits += 1
        print('  %d place(s)' % hits)


if __name__ == '__main__':
    main()
