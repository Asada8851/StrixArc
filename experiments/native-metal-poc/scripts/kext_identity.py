#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only Mach-O kext identity probe: sha256, LC_UUID, Info.plist version, PHX_KEXT_BUILD.

Build constant is recovered heuristically: locate "phx-build" in __cstring, find
RIP-relative LEA in __text pointing at it, then read the immediate of the
`mov $imm32, %edx` instruction that follows it. Reports UNKNOWN when the value
is not uniquely resolved. Host-only, stdlib-only, read-only: no writes, no
network, no GPU. Exit 0 on success, exit 2 on parse failure or bad usage.
"""
import hashlib
import plistlib
import struct
import sys
import uuid as uuid_mod
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19
LC_UUID = 0x1B


def fail(msg):
    print(f"parse error: {msg}", file=sys.stderr)
    sys.exit(2)


def read_macho(data):
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != MH_MAGIC_64:
        fail("not a thin 64-bit Mach-O")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    sections, image_uuid = {}, None
    for _ in range(ncmds):
        if off + 8 > len(data):
            fail("truncated load commands")
        cmd, csz = struct.unpack_from("<II", data, off)
        if csz < 8 or off + csz > len(data):
            fail(f"bad load command size at {off:#x}")
        if cmd == LC_SEGMENT_64:
            nsect = struct.unpack_from("<I", data, off + 64)[0]
            so = off + 72
            for _s in range(nsect):
                name = data[so:so + 16].rstrip(b"\0").decode("ascii", "replace")
                addr, size, foff = struct.unpack_from("<QQI", data, so + 32)
                sections.setdefault(name, (addr, size, foff))
                so += 80
        elif cmd == LC_UUID:
            image_uuid = uuid_mod.UUID(bytes=bytes(data[off + 8:off + 24]))
        off += csz
    return sections, image_uuid


def find_build(txt, text_addr, str_va):
    """Return the unique imm32 of `mov $imm32,%edx` following a LEA to str_va, else None."""
    values = set()
    for i in range(len(txt) - 6):
        if txt[i] == 0x8D and (txt[i + 1] & 0xC7) == 0x05:  # lea reg,[rip+disp32], no SIB
            disp = struct.unpack_from("<i", txt, i + 2)[0]
            if text_addr + i + 6 + disp == str_va:
                j = i + 6
                if j < len(txt) and 0x40 <= txt[j] <= 0x4F:  # optional REX prefix
                    j += 1
                if j + 5 <= len(txt) and txt[j] == 0xBA:  # mov $imm32,%edx
                    v = struct.unpack_from("<I", txt, j + 1)[0]
                    if 0 < v < 1_000_000:
                        values.add(v)
    return next(iter(values)) if len(values) == 1 else None


def plist_version(binary_path):
    for cand in (binary_path.parent / "Info.plist", binary_path.parent.parent / "Info.plist"):
        if cand.is_file():
            try:
                pl = plistlib.loads(cand.read_bytes())
            except Exception as exc:
                return f"{cand} (unreadable: {exc.__class__.__name__})"
            return (f"CFBundleVersion={pl.get('CFBundleVersion', '?')} "
                    f"CFBundleShortVersionString={pl.get('CFBundleShortVersionString', '?')} "
                    f"[{cand}]")
    return "not found"


def main(argv):
    if len(argv) != 2:
        print("usage: kext_identity.py <macho-kext-binary>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        data = path.read_bytes()
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    sections, image_uuid = read_macho(data)
    for sec in ("__text", "__cstring"):
        if sec not in sections:
            fail(f"missing section {sec}")
    ta, ts, tf = sections["__text"]
    ca, cs, cf = sections["__cstring"]
    txt, cstr = data[tf:tf + ts], data[cf:cf + cs]
    str_index = cstr.find(b"phx-build\x00")
    build = find_build(txt, ta, ca + str_index) if str_index >= 0 else None
    print(f"path: {path}")
    print(f"sha256: {hashlib.sha256(data).hexdigest()}")
    print(f"lc_uuid: {image_uuid.hex.upper() if image_uuid else 'NONE'}")
    print(f"info_plist_version: {plist_version(path)}")
    print(f"PHX_KEXT_BUILD={'UNKNOWN' if build is None else build}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
