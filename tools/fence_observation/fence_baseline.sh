#!/bin/bash
# fence_baseline.sh — read-only preconditions for docs/FENCE_OBSERVATION_LIVE_PLAN.md.
# Run on the macOS side of the dual-boot Strix Point laptop, from the shared FAT volume:
#   bash /Volumes/<volume>/nullarc/gpu/fence_baseline.sh
# It does not submit work, write GPU registers, reset the GPU or free memory.
set -u

HERE=$(cd "$(dirname "$0")" && pwd) || exit 1
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$HERE/fence-baseline-$STAMP"
mkdir -p "$OUT" || exit 1

say() { echo "== $*"; }
have() { command -v "$1" >/dev/null 2>&1; }

MB="$HERE/phxctl/mesboot"
[ -x "$MB" ] || MB=/Users/Shared/gpu/phxctl/mesboot

say "output: $OUT"
say "read-only baseline; no submissions, register writes, resets or frees"

SUDO_OK=0
if sudo -v 2>/dev/null; then
    SUDO_OK=1
    ( while sleep 50; do sudo -n true 2>/dev/null || exit; done ) >/dev/null 2>&1 &
    KEEP=$!
    trap 'kill "$KEEP" 2>/dev/null' EXIT
else
    say "WARNING: sudo unavailable; kext-selector checks will be skipped"
fi

{
    echo "== date";                 date
    echo "== sw_vers";              sw_vers 2>&1
    echo "== uname";                uname -a
    echo "== hardware";             sysctl -n hw.model 2>&1; sysctl -n machdep.cpu.brand_string 2>&1
    echo "== boot-args";            nvram boot-args 2>&1
    echo "== who";                  who 2>&1
    echo "== boottime";             sysctl -n kern.boottime 2>&1; uptime 2>&1
    echo "== phxfb_hold";           sysctl debug.phxfb_hold debug.phxfb_mode 2>&1
    echo "== display";              system_profiler SPDisplaysDataType 2>&1
} > "$OUT/baseline.txt" 2>&1

ioreg -rc PhxBringup -d1 -w0 > "$OUT/ioreg_phxbringup.txt" 2>&1 || true
ioreg -rc PhxAMDFB  -d1 -w0 > "$OUT/ioreg_phxamdfb.txt"  2>&1 || true
ioreg -rc NMXAccel  -d1 -w0 > "$OUT/ioreg_nmxaccel.txt"  2>&1 || true
kextstat 2>/dev/null | grep -Ei 'phx|nmx|amd' > "$OUT/kextstat.txt" 2>&1 || true
sysctl -a 2>/dev/null | grep -E '^debug\.phx|^debug\.phxvm|^debug\.phxbo' > "$OUT/sysctl_phx.txt" 2>&1 || true
ps aux 2>/dev/null | grep -E 'WindowServer|mtlprobe|vkprobe|mesboot|phxboot' | grep -v grep > "$OUT/processes.txt" 2>&1 || true

if have shasum; then
    {
        for f in "$MB" "$HERE/phxctl/phxctl" "$HERE/nvmtl/vkprobe" \
                 /Users/Shared/gpu/phxctl/mesboot /Users/Shared/gpu/phxctl/phxctl; do
            [ -f "$f" ] && shasum -a 256 "$f"
        done
    } > "$OUT/hashes.txt" 2>&1 || true
fi

if [ "$SUDO_OK" = 1 ] && [ -x "$MB" ]; then
    sudo -n "$MB" gpustat > "$OUT/gpustat.txt" 2>&1 || true
else
    echo "skipped: sudo or $MB unavailable" > "$OUT/gpustat.txt"
fi

if have log; then
    log show --style compact --last 10m 2>/dev/null |
        grep -iE 'phx|gpu vm|vmid|hqd|fault' | tail -300 > "$OUT/log_phx.txt" 2>&1 || true
fi

BUILD=$(sed -n 's/.*"phx-build" = \([0-9][0-9]*\).*/\1/p' "$OUT/ioreg_phxbringup.txt" | head -1)
CHIP=$(sed -n 's/.*"phx-chip" = "\([^"]*\)".*/\1/p' "$OUT/ioreg_phxbringup.txt" | head -1)
OSVER=$(sw_vers -productVersion 2>/dev/null)
ACCEL=no
grep -q 'NMXAccel' "$OUT/kextstat.txt" && ACCEL=yes

{
    echo "== fence baseline summary"
    echo "date=$STAMP"
    echo "macos=${OSVER:-unknown}"
    echo "phx-build=${BUILD:-not-loaded}"
    echo "phx-chip=${CHIP:-unknown}"
    echo "nmxaccel-loaded=$ACCEL"
    echo "sudo=$SUDO_OK"
    echo "mesboot=$MB"
    echo "gpustat=see gpustat.txt"
    echo "note=read-only; no GPU submission/reset/register write performed"
} > "$OUT/summary.txt"

cat "$OUT/summary.txt"
say "done: $OUT"
