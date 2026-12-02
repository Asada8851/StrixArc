#!/bin/bash
# fence_observe.sh — variant-A live fence observation for docs/FENCE_OBSERVATION_LIVE_PLAN.md.
#
# Run from the shared FAT volume on the macOS side of the dual-boot Strix Point laptop:
#   bash /Volumes/<volume>/nullarc/gpu/fence_observe.sh rel
#   bash /Volumes/<volume>/nullarc/gpu/fence_observe.sh wd
#
# rel = one 64-bit RELEASE_MEM per event (the path queueFence observes)
# wd  = two 32-bit WRITE_DATA packets with NOPs between (control that must be visible as torn)
#
# This script performs a fresh GPU bring-up and submits work. It is NOT read-only.
# It runs on an isolated boot: bringup5.sh refuses when NMXAccel already runs.
set -u

HERE=$(cd "$(dirname "$0")" && pwd) || exit 1
ROOT=$(cd "$HERE/.." && pwd) || exit 1
MODE=${1:-rel}
case "$MODE" in rel|wd) ;; *) echo "usage: $0 rel|wd [seconds]"; exit 2 ;; esac
WRITE_SECONDS=${2:-20}
READ_SECONDS=$((WRITE_SECONDS + 15))
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/fence-observation-$STAMP-$MODE"
mkdir -p "$OUT" || exit 1

VALUES="0x00000000FFFFFFFF,0x00000001AAAAAAAA,0x00000002BBBBBBBB,0x00000003CCCCCCCC"
FENCE_OFF=0x2580000

say() { echo "== $*"; }
die() { echo "STOP: $*" >&2; exit 1; }

say "output: $OUT"
say "mode=$MODE writer=${WRITE_SECONDS}s readers=${READ_SECONDS}s"
say "trace limit: 20000 lines per reader (see --trace-limit); a 2 GB volume must not fill up"

# Install the current tools/scripts into ~/gpu first. install.sh is deliberately run without sudo.
[ -f "$ROOT/install.sh" ] || die "run the FAT copy ($ROOT/install.sh not found)"
bash "$ROOT/install.sh" > "$OUT/install.log" 2>&1 || { cat "$OUT/install.log"; die "install.sh failed"; }
G=/Users/Shared/gpu
MB="$G/phxctl/mesboot"
READ="$G/phxctl/fence_read"

BUILD=$(ioreg -rc PhxBringup -d1 | sed -n 's/.*"phx-build" = \([0-9][0-9]*\).*/\1/p' | head -1)
CHIP=$(ioreg -l | sed -n 's/.*"phx-chip" = "\([^"]*\)".*/\1/p' | head -1)
say "phx-build=${BUILD:-not-loaded} phx-chip=${CHIP:-unknown}"
[ "$CHIP" = "strix-point" ] || die "this plan targets gfx1150 (strix-point), got '${CHIP:-unknown}'"
grep -q 'NMXAccel' <(kextstat 2>/dev/null) && die "NMXAccel already runs; reboot into a non-claimed boot for an isolated bring-up (see plan §4)"

sudo -v || die "sudo is required"
( while sleep 50; do sudo -n true 2>/dev/null || exit; done ) >/dev/null 2>&1 &
KEEP=$!

# phxboot and install_boot.sh use /Users/Shared/gpu, while install.sh writes only to ~/gpu. Put this
# round's binaries into the shared directory too; otherwise the run would use a stale mesboot that has
# no 'fencew' command.
sudo -n mkdir -p "$G/phxctl" || die "cannot create $G/phxctl"
for f in mesboot fence_read fwplan phxctl; do
    [ -f "$HOME/gpu/phxctl/$f" ] || continue
    sudo -n install -m 755 "$HOME/gpu/phxctl/$f" "$G/phxctl/$f" || die "cannot install $f into $G/phxctl"
done
for f in bringup5.sh full.sh; do
    [ -f "$HOME/gpu/$f" ] || continue
    sudo -n install -m 755 "$HOME/gpu/$f" "$G/$f" || die "cannot install $f into $G"
done
for f in mesboot fence_read; do
    a=$(shasum -a 256 "$HOME/gpu/phxctl/$f" 2>/dev/null | awk '{print $1}')
    b=$(shasum -a 256 "$G/phxctl/$f" 2>/dev/null | awk '{print $1}')
    say "$f sha256 ${b:-missing}"
    [ -n "$a" ] && [ "$a" = "$b" ] || die "sha256 mismatch for $f between ~/gpu and $G"
done
[ -x "$MB" ]   || die "missing $MB"
[ -x "$READ" ] || die "missing $READ"

BOOT=$(sysctl -n kern.boottime 2>/dev/null | tr -d '\n')
say "boot $BOOT"
sudo -n "$MB" gpustat > "$OUT/gpustat_before.txt" 2>&1 || true
if grep -Eq 'hqd: active=[1-9]|fence=[1-9]' "$OUT/gpustat_before.txt"; then
    cat "$OUT/gpustat_before.txt"
    die "GPU already has queue/fence activity this boot; reboot before the run"
fi
P1=; P2=
cleanup() {
    [ -n "${P1:-}" ] && kill "$P1" 2>/dev/null || true
    [ -n "${P2:-}" ] && kill "$P2" 2>/dev/null || true
    kill "$KEEP" 2>/dev/null || true
    sudo -n killall shutdown 2>/dev/null || true
}
trap cleanup EXIT INT TERM

say "bring-up (watchdog 3 min; cancelled on exit)"
bash "$G/bringup5.sh" > "$OUT/bringup.log" 2>&1 || { tail -40 "$OUT/bringup.log"; die "bringup5.sh failed"; }
# The SMU answer is the point where a second bring-up in the same boot shows up: PSP/firmware
# succeed, then the mailbox returns no response and MES never starts.
grep -q 'msg 0x16 .*OK' "$OUT/bringup.log" || {
    tail -20 "$OUT/bringup.log"
    die "SMU did not answer EnableGfxImu (msg 0x16): no GFX, no MES. Usually a second bring-up in the same boot; reboot and retry"
}
sudo -n "$MB" gart > "$OUT/mesboot_gart.log" 2>&1 || { tail -20 "$OUT/mesboot_gart.log"; die "mesboot gart failed"; }
sudo -n "$MB" mes  > "$OUT/mesboot_mes.log"  2>&1 || { tail -20 "$OUT/mesboot_mes.log";  die "mesboot mes failed"; }
grep -q 'ADD_QUEUE(compute.*-> OK' "$OUT/mesboot_mes.log" || {
    cat "$OUT/mesboot_mes.log"
    die "MES compute ADD_QUEUE did not complete; the writer cannot run (bring-up failed)"
}
sudo -n "$MB" gpustat > "$OUT/gpustat_after.txt" 2>&1 || true

say "starting readers"
sudo -n "$READ" --off "$FENCE_OFF" --seconds "$READ_SECONDS" --mode hilohi --values "$VALUES" \
    --trace "$OUT/reader_hilohi.trace" > "$OUT/reader_hilohi.log" 2>&1 &
P1=$!
sudo -n "$READ" --off "$FENCE_OFF" --seconds "$READ_SECONDS" --mode lohi --values "$VALUES" \
    --trace "$OUT/reader_lohi.trace" > "$OUT/reader_lohi.log" 2>&1 &
P2=$!
sleep 1

say "writer: $MODE"
sudo -n env FENCEW_MODE="$MODE" FENCEW_SECONDS="$WRITE_SECONDS" "$MB" fencew > "$OUT/writer.log" 2>&1
WRC=$?
say "writer rc=$WRC"
wait "$P1"; R1=$?
wait "$P2"; R2=$?
say "reader rc: hilohi=$R1 lohi=$R2"

STATUS=VALID
grep -q '^fencew: done' "$OUT/writer.log" 2>/dev/null || STATUS=INVALID_WRITER
if [ "$MODE" = wd ] && grep -q 'torn=0 ' "$OUT/reader_hilohi.log" 2>/dev/null; then
    STATUS=INVALID_WD_NO_TORN
fi
{
    echo "run=$STATUS boot=$BOOT"
    grep -h '^fencew:' "$OUT/writer.log" 2>/dev/null || true
    grep -h '^fence_read:' "$OUT/reader_hilohi.log" "$OUT/reader_lohi.log" 2>/dev/null || true
} > "$OUT/summary.txt"
cat "$OUT/summary.txt"
say "done: $OUT"
