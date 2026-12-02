#!/bin/bash
# nullarc_logs.sh <tag> [file...]: everything needed to tell what happened, saved to the USB stick (the volume that holds
# the nullarc-strix-*.zip packages), else to ~/nullarc_logs. Every test script calls it on exit, the given files (its own
# log) included; after a hang, a black screen or an odd boot, run it by hand: bash ~/gpu/nullarc_logs.sh afterhang
#   boot.txt      this boot: the kexts, the plugin, RADV, phxboot, WindowServer errors (unified log, filtered)
#   prevboot.txt  the 20 minutes before this boot, same filter: what the boot that hung or rebooted said
#   state.txt     versions, boot-args, NVRAM, phxboot switches, ioreg of PhxBringup/PhxAMDFB/NMXAccel, debug.* sysctls
#   gpu-faults.txt, gpu-fault-dump.bin   PhxBringup 49+: this boot's GPU VM faults (tools/bench/decode_fault_dump.py)
#   phxboot.log, bringup logs, the snapshots phxboot takes at boot ($G/logs), crash/panic reports of the last 6 hours
# Never asks for a password: what needs root is taken only when sudo works without one (or when run as root).
# NULLARC_LOGS_DEST=<dir> writes there instead (phxboot: $G/logs at every boot, picked up by the next run with the stick).
# NULLARC_LOGS_SINCE / NULLARC_LOGS_UNTIL="YYYY-MM-DD HH:MM:SS" add window.txt: the same filter over that span (an
# older boot; the unified log keeps days).
# The folder cleans itself after every save: the round folder now sits on the 2 GB boot partition beside the EFI, and
# a full partition would leave no room for the next round's kexts. The newest NULLARC_LOGS_KEEP entries stay (15), and
# of those only as many as fit NULLARC_LOGS_MAX_MB (400); the one just written always stays. Only names this script
# and go.sh write (<date>-<time>-<tag>) are removed. NULLARC_LOGS_PRUNE_ONLY=<dir> cleans that folder and collects nothing.
TAG=${1:-manual}; [ $# -gt 0 ] && shift
G=/Users/Shared/gpu
# prune <dir> <entry to keep>
prune() {
    local dir=$1 mine=$2 keep=${NULLARC_LOGS_KEEP:-15} max_kb=$(( ${NULLARC_LOGS_MAX_MB:-400} * 1024 )) n=0 kb=0 sz e
    [ -n "$dir" ] && [ -d "$dir" ] || return 0
    ls -1 "$dir" 2>/dev/null | grep -E '^20[0-9]{6}-[0-9]{6}-.' | sort -r | while IFS= read -r e; do
        n=$((n + 1)); sz=$(du -sk "$dir/$e" 2>/dev/null | awk '{ print $1 }'); kb=$((kb + ${sz:-0}))
        [ "$e" = "$mine" ] && continue
        if [ "$n" -gt "$keep" ] || [ "$kb" -gt "$max_kb" ]; then
            kb=$((kb - ${sz:-0}))
            rm -rf "$dir/$e" && echo "   (old logs removed: $e, ${sz:-0} KB)"
        fi
    done
}
if [ -n "${NULLARC_LOGS_PRUNE_ONLY:-}" ]; then prune "$NULLARC_LOGS_PRUNE_ONLY" ""; exit 0; fi
DEST=${NULLARC_LOGS_DEST:-}
# the volume with the round folder (nullarc/go.sh), or the stick of the zip days
[ -n "$DEST" ] || for v in /Volumes/*; do { [ -f "$v/nullarc/go.sh" ] || ls "$v"/nullarc-strix-*.zip >/dev/null 2>&1; } && { DEST="$v/nullarc_logs"; break; }; done
[ -n "$DEST" ] || DEST=~/nullarc_logs
D="$DEST/$(date '+%Y%m%d-%H%M%S')-$TAG"
mkdir -p "$D" 2>/dev/null || { DEST=~/nullarc_logs; D=$DEST/$(date '+%Y%m%d-%H%M%S')-$TAG; mkdir -p "$D"; }
# the test's own files first: the unified-log queries below take up to a minute, and a Ctrl-C or a reboot in that minute
# lost them (round 53, 2026-10-28: the stick got everything but the test's log)
for f in "$@"; do [ -f "$f" ] && cp "$f" "$D/"; done; sync
S=""; [ "$(id -u)" = 0 ] || { sudo -n true 2>/dev/null && S="sudo -n"; }
# "{ sec = 1761501234, usec = 0 } ...": the first number (a greedy .*sec matched usec: boot read as 1970, 2026-10-26)
BOOT=$(sysctl -n kern.boottime | sed -n 's/^{ sec = \([0-9]*\),.*/\1/p')
PRED='sender == "PhxBringup" OR sender == "PhxAccel" OR eventMessage CONTAINS "PhxBringup" OR eventMessage CONTAINS "NMXAccel"
  OR eventMessage CONTAINS "PhxFB" OR eventMessage CONTAINS "PhxAMDFB" OR eventMessage CONTAINS "NVMTL"
  OR eventMessage CONTAINS "radv" OR eventMessage CONTAINS "phxboot" OR eventMessage CONTAINS "GPU Restart"
  OR eventMessage CONTAINS[c] "panic" OR eventMessage CONTAINS "IOAccel" OR process == "mesboot" OR process == "mtlprobe"
  OR (process == "WindowServer" AND (messageType == error OR messageType == fault))'
# WindowServer on the firmware framebuffer with Metal around logs "Unsupported sw composite destination" ~200 times a
# second: counted in state.txt, kept out of the logs. A log longer than 30000 lines keeps its first and last 15000.
SPAM='Unsupported sw composite destination'
trim() { local t="$1.tmp"; grep -v -e 'cfg+0x' -e "$SPAM" > "$t"; if [ "$(wc -l < "$t")" -gt 30000 ]; then
         { head -15000 "$t"; echo "... ($(($(wc -l < "$t") - 30000)) lines left out) ..."; tail -15000 "$t"; } > "$1"; else mv "$t" "$1"; fi; rm -f "$t"; }
# each log query gets 60 s at most (the log process itself is killed then): a full read of the unified log took minutes
# and looked like a hang after a test's "done" (2026-10-27)
# LIMIT_S: the window query below gets 180 s - it reads ~13 minutes of the log a minute, and a window given by hand is
# there to see the minutes before a hang; cut at 60 s, the 3-hour look back of 2026-11-01 ended 3 h before the hang
LIMIT_S=60
limit() { "$@" & local p=$!; ( sleep $LIMIT_S; kill $p ) >/dev/null 2>&1 & local w=$!; wait $p 2>/dev/null; kill $w 2>/dev/null; }   # the watcher keeps no output open: "| tee" would wait for it
q() { limit log show "$@" --style compact --info --predicate "$PRED"; }
echo "== collecting logs for the USB stick (up to a minute)..."
# the log queries are the slow part: run them side by side
( q --last 2h > "$D/boot.txt.raw"; trim "$D/boot.txt" < "$D/boot.txt.raw"; rm -f "$D/boot.txt.raw" ) &
P1=$!
if [ -n "$BOOT" ]; then
    # the 20 minutes before this boot, 180 s to read them: the 3 hours read from their start, cut at 60 s, ended hours
    # before the hang they were for (2026-11-02)
    ( LIMIT_S=180; q --start "$(date -r $((BOOT - 1200)) '+%Y-%m-%d %H:%M:%S')" --end "$(date -r "$BOOT" '+%Y-%m-%d %H:%M:%S')" > "$D/prevboot.txt.raw"
      trim "$D/prevboot.txt" < "$D/prevboot.txt.raw"; rm -f "$D/prevboot.txt.raw" ) &
    P2=$!
fi
if [ -n "${NULLARC_LOGS_SINCE:-}" ]; then
    ( LIMIT_S=180; q --start "$NULLARC_LOGS_SINCE" --end "${NULLARC_LOGS_UNTIL:-$(date '+%Y-%m-%d %H:%M:%S')}" > "$D/window.txt.raw"
      trim "$D/window.txt" < "$D/window.txt.raw"; rm -f "$D/window.txt.raw" ) &
    P3=$!
fi
{
    echo "== $(date '+%F %T') $TAG"; sw_vers 2>/dev/null; uname -a
    echo "boot: $(date -r "${BOOT:-0}" '+%F %T') (uptime: $(uptime))"
    echo "boot-args: $(nvram boot-args 2>/dev/null | cut -f2-)"; echo "phxfb-boot: $(nvram phxfb-boot 2>/dev/null | cut -f2-)"
    echo "== $G"; ls -la "$G" 2>&1
    echo "== kexts"; kextstat 2>/dev/null | grep -iE 'phx|nmx|lilu|whatevergreen' ; kmutil showloaded 2>/dev/null | grep -iE 'phx|nmx'
    echo "== PhxBringup"; ioreg -rc PhxBringup -d1 2>&1 | grep -E '"phx-|class' | head -40
    echo "== display"; ioreg -l 2>/dev/null | grep -E '"(DisplayVendorID|DisplayProductID|DisplaySerialNumber|IOFBCurrentPixelCount|IOFBCurrentPixelClock)"' | sort -u | head
    system_profiler SPDisplaysDataType 2>/dev/null | grep -E 'Resolution|Refresh|UI Looks|Main Display|Display Type' | head
    echo "== framebuffer"; ioreg -rc IOFramebuffer -d0 2>&1 | grep -E 'class' ; ioreg -rc PhxAMDFB -d1 2>&1 | grep -vE 'IOFB|IOPower|Interrupt' | head -30
    echo "== NMXAccel"; ioreg -rc NMXAccel -d1 2>&1 | grep -E 'class|PerformanceStatistics' | head -5
    echo "== processes"; pgrep -lx WindowServer; pgrep -fl 'mesboot|mtlprobe|fpsanim|phxboot' 2>/dev/null
    echo "== sysctl"; sysctl debug 2>/dev/null | grep -E 'phx|nvaccel'
    echo "== Metal allow list"; cat /Library/GPUBundles/nvmtl-allow.txt 2>&1 | head -12
} > "$D/state.txt" 2>&1
# PhxBringup 49+ (F1): this boot's GPU VM faults with what led to them, and the first one's queue snapshot (a hang's
# own faults are in prevboot.txt, from the kext's log lines)
sysctl -n debug.phxvm_faults > "$D/gpu-faults.txt" 2>/dev/null || rm -f "$D/gpu-faults.txt"
sysctl -b debug.phxvm_fault_dump > "$D/gpu-fault-dump.bin" 2>/dev/null && [ -s "$D/gpu-fault-dump.bin" ] || rm -f "$D/gpu-fault-dump.bin"
sysctl -b debug.phxvm_fault_ibs > "$D/gpu-fault-ibs.bin" 2>/dev/null && [ -s "$D/gpu-fault-ibs.bin" ] || rm -f "$D/gpu-fault-ibs.bin"
tail -400 /var/log/phxboot.log > "$D/phxboot.log" 2>/dev/null
# PhxBringup's IOLog lines do not reach the unified log on macOS 15 (none in boot.txt, 2026-10-26): the kernel's buffer
[ -n "$S" ] || [ "$(id -u)" = 0 ] && $S dmesg 2>/dev/null | grep -E 'PhxBringup|PhxFB|NMXAccel|PhxAccel' | tail -600 > "$D/dmesg.txt"
for f in ~/gpu/bringup.log "$G/bringup.log" ~/gpu/fwaddr.log; do [ -f "$f" ] && cp "$f" "$D/$(basename "$(dirname "$f")")-$(basename "$f")"; done
# phxboot's snapshot of the boot before (taken at boot, when the stick may not be mounted yet)
[ -z "${NULLARC_LOGS_DEST:-}" ] && [ -d "$G/logs" ] && find "$G/logs" -mindepth 1 -maxdepth 1 -mmin -720 -exec cp -R {} "$D/" \; 2>/dev/null
mkdir -p "$D/reports"
for dir in /Library/Logs/DiagnosticReports ~/Library/Logs/DiagnosticReports; do
    find "$dir" -maxdepth 1 -type f -mmin -360 \( -name '*.panic' -o -name 'Kernel*' -o -name 'WindowServer*' -o -name '*GPU*' \
        -o -name 'mtlprobe*' -o -name 'fpsanim*' -o -name 'mesboot*' -o -name '*.ips' \) 2>/dev/null |
        while IFS= read -r f; do $S cp "$f" "$D/reports/" 2>/dev/null; done
done
ls -la /Library/Logs/DiagnosticReports 2>/dev/null | tail -30 > "$D/reports/list.txt"
wait $P1 ${P2:-} ${P3:-} 2>/dev/null
$S chown -R "$(id -u)" "$D" 2>/dev/null
# phxboot keeps its own count in $G/logs
[ -z "${NULLARC_LOGS_DEST:-}" ] && prune "$DEST" "$(basename "$D")"
sync
echo "logs: $D"
