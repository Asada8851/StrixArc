#!/bin/bash
# ws_perf.sh (W0): where WindowServer's frames and CPU go, scenario by scenario, as a baseline for the optimizations
# after it. Changes nothing: reads PhxAccel's / PhxBringup's counters and WindowServer's CPU time, takes `sample`
# profiles of WindowServer. Each scenario: frames presented (second by second too), gaps between frames in refreshes,
# the display pipe's time per frame (SDMA copy + flip, its wait for the GPU), WindowServer composite waits, the slowest
# frame copy, WindowServer's CPU (percent of one core); the heavy ones also a 5 s profile of WindowServer.
#   automatic (hands off): idle desktop, fpsanim (a square moving every 1/120 s), Mission Control in/out, Launchpad
#   in/out, a 1080p and a 4K clip in vplay (the window updating at 30 fps)
#   yours: three 30 s phases started with Enter - dragging windows, Launchpad folders / Mission Control, free (what
#   feels slow to you) - with a sound at the start and the end
# W0b additions: gpu/hostimport_probe first (which kinds of memory the kext takes as a host import), a warning when the
# Mac booted less than 8 min ago (cold shader caches), and at the end the plugin's stats10 lines and import refusals
# from WindowServer's plugin log (an instrumented NVMTLDriver writes them; scenarios carry their clock time to match).
# Run: bash gpu/ws_perf.sh (go.sh does)  ->  logs on the USB stick (nullarc_logs/<time>-wsperf)
#      bash gpu/ws_perf.sh auto   only the automatic part
#      bash gpu/ws_perf.sh quick  ~2 min: no wait after boot, idle / fpsanim / Mission Control, then one 30 s phase of
#                                 yours (drag windows, open what stutters) - the caches persist now (W2b), so the
#                                 10-minute wait is no longer needed for a fair number
set -u
[ "$(id -u)" != 0 ] || { echo "run it without sudo (it asks for the password itself, for sample)"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
VID=$HERE/../video
LOG=~/nullarc_ws_perf.txt; : > "$LOG"
LOGS=~/gpu/nullarc_logs.sh; [ -f "$HERE/nullarc_logs.sh" ] && LOGS="$HERE/nullarc_logs.sh"
ANIM=~/gpu/metal/fpsanim; [ -x "$HERE/../metal/fpsanim" ] && ANIM=$(cd "$HERE/../metal" && pwd)/fpsanim
T=$(mktemp -d /tmp/wsperf.XXXXXX)
say() { echo "$*" | tee -a "$LOG"; }
finish() { bash "$LOGS" wsperf "$LOG" "$T"/*.log | tail -1 | tee -a "$LOG"; rm -rf "$T"; }
trap finish EXIT
ioreg -rc PhxAMDFB -d0 | grep -q PhxAMDFB || { say "STOP: PhxAMDFB does not have the panel on this boot (not an M2 boot)"; exit 1; }
sudo -v || exit 1
( while sleep 50; do sudo -n true 2>/dev/null || exit; done ) >/dev/null 2>&1 & KEEP=$!
trap 'kill $KEEP 2>/dev/null; finish' EXIT

K="nvaccel_iop_ok nvaccel_iop_gap1 nvaccel_iop_gap2 nvaccel_iop_gap3 nvaccel_iop_gap4 nvaccel_iop_phase_us_sum
   nvaccel_iop_copy_skip nvaccel_iop_blank nvaccel_iop_fail phxfb_vbl_n nvaccel_surface_gpu_waits
   nvaccel_surface_gpu_timeouts nvaccel_iop_gpu_copies nvaccel_iop_gpu_fail nvaccel_iop_gpu_busy phxscanout_copies
   phxscanout_us_sum phxscanout_moving phxscanout_gpuwait_us phxscanout_gpulate phxvcn_sem_miss"
snap() { for k in $K; do printf '%s=%s ' "$k" "$(sysctl -n debug.$k 2>/dev/null || echo 0)"; done; }
val() { echo "$1" | tr ' ' '\n' | sed -n "s/^$2=//p"; }
WS=$(pgrep -x WindowServer | head -1)
cputime() { ps -o time= -p "$1" 2>/dev/null | awk -F: '{ s = 0; for (i = 1; i <= NF; i++) s = s * 60 + $i; printf "%.2f", s }'; }
avg() { awk -v u="$1" -v n="$2" -v d="${3:-1000}" -v f="${4:-%.2f}" 'BEGIN { if (n > 0) printf f, u / n / d; else printf "-" }'; }
beep() { afplay "/System/Library/Sounds/$1.aiff" >/dev/null 2>&1 & }

# one scenario: <tag> <seconds> <profile: 0 none, 1 from the start, 2 from second 10> <command run in the background
# meanwhile, or "">. Waits only for its own background jobs (a bare `wait` would wait for the sudo keep-alive loop).
measure() {
    local tag=$1 s=$2 prof=$3 cmd=$4 a b w0 w1 m0 m1 per="" f0 f1 i job="" sp="" t0
    t0=$(date '+%T')
    [ -n "$cmd" ] && { bash -c "$cmd" > "$T/cmd-$tag.log" 2>&1 & job=$!; }
    sleep 0.5
    a=$(snap); w0=$(cputime "$WS"); m0=$(sysctl -n debug.nvaccel_iop_copy_us_max 2>/dev/null || echo 0)
    if [ "$prof" != 0 ] && [ -n "$WS" ]; then
        ( [ "$prof" = 2 ] && sleep 10; sudo -n sample "$WS" 5 -file "$T/sample-ws-$tag.log" >/dev/null 2>&1 ) & sp=$!
    fi
    f0=$(sysctl -n debug.nvaccel_iop_ok 2>/dev/null || echo 0)
    for i in $(seq 1 "$s"); do
        sleep 1
        f1=$(sysctl -n debug.nvaccel_iop_ok 2>/dev/null || echo 0); per="$per $((f1 - f0))"; f0=$f1
    done
    b=$(snap); w1=$(cputime "$WS"); m1=$(sysctl -n debug.nvaccel_iop_copy_us_max 2>/dev/null || echo 0)
    [ -n "$job" ] && wait $job 2>/dev/null
    [ -n "$sp" ] && wait $sp 2>/dev/null
    for k in $K; do x=$(val "$b" $k); y=$(val "$a" $k); eval "D_$k=$(( ${x:-0} - ${y:-0} ))"; done
    local fr=$D_nvaccel_iop_ok gaps=$(( D_nvaccel_iop_gap1 + D_nvaccel_iop_gap2 + D_nvaccel_iop_gap3 + D_nvaccel_iop_gap4 ))
    say "-- $tag ($s s, $t0-$(date '+%T'))"
    say "   frames: $fr = $(avg $fr $s 1 %.1f) fps (refresh $(avg $D_phxfb_vbl_n $s 1 %.1f)/s); second by second:$per"
    say "   gaps in refreshes: 1: $D_nvaccel_iop_gap1  2: $D_nvaccel_iop_gap2  3: $D_nvaccel_iop_gap3  4+: $D_nvaccel_iop_gap4; frame start after its tick $(avg $D_nvaccel_iop_phase_us_sum $gaps) ms"
    say "   display pipe: SDMA copy+flip $(avg $D_phxscanout_us_sum $D_phxscanout_copies) ms/frame, of it waiting for the GPU $(avg $D_phxscanout_gpuwait_us $D_phxscanout_copies) ms (late $D_phxscanout_gpulate); dropped busy $D_nvaccel_iop_gpu_busy (still drawn $D_phxscanout_moving), refused $D_nvaccel_iop_gpu_fail, skipped $D_nvaccel_iop_copy_skip"
    say "   WindowServer: CPU $(awk -v a=${w0:-0} -v b=${w1:-0} -v s=$s 'BEGIN { printf "%.0f", (b - a) / s * 100 }') % of a core, composite waits $D_nvaccel_surface_gpu_waits (timeouts $D_nvaccel_surface_gpu_timeouts); MMHUB flushes $D_phxvcn_sem_miss"
    [ "$m1" -gt "$m0" ] && say "   !! a frame copy took $(( m1 / 1000 )) ms (the slowest since boot)"
    [ "$prof" != 0 ] && [ -s "$T/sample-ws-$tag.log" ] && say "   profile: sample-ws-$tag.log ($(sed -n '/^Sort by top of stack/,/^Binary/p' "$T/sample-ws-$tag.log" | grep -E '\(in ' | grep -vE 'cvwait|semaphore_|workq|mach_msg2_trap|__semwait|kevent' | head -3 | sed 's/^ *//; s/  */ /g' | cut -c1-60 | tr '\n' ';'))"
    echo "$tag fps=$(avg $fr $s 1 %.1f) ws_cpu=$(awk -v a=${w0:-0} -v b=${w1:-0} -v s=$s 'BEGIN { printf "%.0f", (b - a) / s * 100 }') pipe_ms=$(avg $D_phxscanout_us_sum $D_phxscanout_copies) gaps=$D_nvaccel_iop_gap1/$D_nvaccel_iop_gap2/$D_nvaccel_iop_gap3/$D_nvaccel_iop_gap4" >> "$T/summary.log"
}

say "== ws_perf (W0) $(date '+%F %T'), $(sw_vers -productVersion), PhxBringup $(ioreg -rc PhxBringup -d1 | sed -n 's/.*"phx-build" = \([0-9]*\).*/\1/p' | head -1)"
say "   panel: $(system_profiler SPDisplaysDataType 2>/dev/null | sed -n 's/^ *Resolution: //p' | head -1); refresh $(ioreg -rc PhxAMDFB -d1 | sed -n 's/.*"PhxFBRefreshMilliHz" = \([0-9]*\).*/\1/p' | head -1) mHz"
say "   settings: vsync $(sysctl -n debug.nvaccel_iop_vsync 2>/dev/null), gpucopy $(sysctl -n debug.nvaccel_iop_gpucopy 2>/dev/null) ($(sysctl -n debug.phxscanout_state 2>/dev/null)), VCN held $(ioreg -rc PhxBringup -d1 | grep -q '"phx-vcn" = 1' && echo yes || echo no), WindowServer pid ${WS:-?}"
say "   uptime $(uptime | sed 's/.*up \([^,]*\),.*/\1/'), WindowServer CPU since start $(cputime "$WS") s; read-only host imports so far $(sysctl -n debug.phxhost_ro_imports 2>/dev/null || echo '? (PhxBringup before 45)')"

# WindowServer's plugin log: where its stats10 lines go (an instrumented plugin); read from this offset at the end
PLOG=${WS_PLUGIN_LOG:-/tmp/nvmtl.log}; PLOG0=$(wc -c < "$PLOG" 2>/dev/null | tr -d ' '); PLOG0=${PLOG0:-0}
if [ -f "$HERE/hostimport_probe" ]; then
    cp "$HERE/hostimport_probe" "$T/hostimport_probe" && chmod +x "$T/hostimport_probe" && xattr -d com.apple.quarantine "$T/hostimport_probe" 2>/dev/null
    say "== host imports: which kinds of memory PhxBringup takes"
    perl -e 'alarm 30; exec @ARGV' "$T/hostimport_probe" 2>&1 | tee -a "$LOG"
fi
# minutes since boot ("{ sec = 1761501234, usec = 0 } ..."); unknown: no warning
BOOTS=$(sysctl -n kern.boottime 2>/dev/null | sed -n 's/^{ sec = \([0-9]*\),.*/\1/p'); UPMIN=999
[ -n "$BOOTS" ] && UPMIN=$(( ( $(date +%s) - BOOTS ) / 60 ))
# fewer than 10 min since boot: WindowServer's shader caches are cold and first-use compiles mix in. With a terminal,
# wait for the 10 min (the Mac can be used meanwhile), Enter starts at once
MODE=${1:-full}
if [ "$UPMIN" -lt 10 ] && [ -n "${BOOTS:-}" ] && { : > /dev/tty; } 2>/dev/null && [ "$MODE" = full ]; then
    say "   the Mac booted $UPMIN min ago: waiting until 10 min after boot (use it as usual meanwhile; Enter starts now)"
    while :; do
        left=$(( BOOTS + 600 - $(date +%s) )); [ $left -le 0 ] && break
        printf '\r   starts in %d:%02d (Enter: now) ' $((left / 60)) $((left % 60)) > /dev/tty
        read -r -t 1 _ < /dev/tty && break
    done
    printf '\n' > /dev/tty
fi
UPMIN=999; [ -n "${BOOTS:-}" ] && UPMIN=$(( ( $(date +%s) - BOOTS ) / 60 ))
[ "$UPMIN" -lt 10 ] && [ "$MODE" != quick ] && say "!! measured $UPMIN min after boot: cold shader caches mix in"
say "== automatic part: hands off the mouse and keyboard ($([ "$MODE" = quick ] && echo '~30 s' || echo '~2.5 min'))"
measure idle 8 0 ""
[ -x "$ANIM" ] && measure fpsanim 8 1 "'$ANIM' 10"
# Mission Control and Launchpad toggle when opened again (as their keys do); each cycle in, wait, out, wait
measure missioncontrol 12 1 "for i in 1 2 3; do open -a 'Mission Control'; sleep 2; open -a 'Mission Control'; sleep 1.8; done"
[ "$MODE" != quick ] && measure launchpad 12 1 "for i in 1 2 3; do open -a Launchpad; sleep 2; open -a Launchpad; sleep 1.8; done"
if [ -x /usr/local/bin/vplay ] && [ "$MODE" != quick ]; then
    [ -f "$VID/h264_1080_aac.mp4" ] && measure vplay-1080p 10 0 "/usr/local/bin/vplay '$VID/h264_1080_aac.mp4' -autoexit -t 9 -x 1600"
    [ -f "$VID/hevc_2160.mp4" ] && measure vplay-4k 10 1 "/usr/local/bin/vplay '$VID/hevc_2160.mp4' -autoexit -t 9 -x 1600"
else say "   (no /usr/local/bin/vplay: the video scenarios are skipped)"; fi

if [ "$MODE" != auto ] && ! { : > /dev/tty; } 2>/dev/null; then
    say "== your part skipped: no terminal to read Enter from (run it from Terminal: bash gpu/ws_perf.sh)"
elif [ "$MODE" != auto ]; then
    say "== your part: three phases of 30 s, each started with Enter (a sound at the start and at the end)"
    phase() {   # phase <tag> <instruction>
        echo; echo ">> $2"; printf '   press Enter when ready... ' > /dev/tty; read -r _ < /dev/tty
        for i in 3 2 1; do printf '\r   %d ' $i > /dev/tty; beep Tink; sleep 1; done; printf '\r   GO (30 s)\n' > /dev/tty; beep Glass
        measure "$1" 30 2 ""
        beep Hero; say "   (phase over)"
    }
    if [ "$MODE" = quick ]; then
        phase drag-windows "Drag windows around (big ones, fast and slow), then open whatever stutters for you"
    else
        phase drag-windows "Drag windows around: big ones, several, fast and slow, across the whole screen"
        phase launchpad-folders "Launchpad: open and close folders, swipe between pages; Mission Control in and out; switch Spaces"
        phase free "Whatever feels slow to you: scroll in Safari or Finder, resize windows, minimize them to the Dock..."
    fi
fi
say "== the plugin in WindowServer, every 10 s (instrumented NVMTLDriver; none: an earlier plugin)"
if [ -f "$PLOG" ]; then
    tail -c +$(( PLOG0 + 1 )) "$PLOG" 2>/dev/null | grep -E 'stats10|import refused' > "$T/plugin-stats.log"
    sed 's/^pid [0-9]* NVMTL: /   /' "$T/plugin-stats.log" | cut -c1-1300 | tee -a "$LOG"
    [ -s "$T/plugin-stats.log" ] || say "   (no stats10 lines in $PLOG)"
else say "   (no $PLOG)"; fi
# W3: the GPU's side alone, to set beside the scenarios' clock times above (busy share of the 10 s, the slowest
# submission, those over a 120 Hz frame, the wait before the GPU started, the fence waits of the compositor thread)
if [ -s "$T/plugin-stats.log" ] && grep -q '| gpu [0-9]' "$T/plugin-stats.log"; then
    say "== the GPU in WindowServer, every 10 s (W3)"
    sed -n 's/^pid [0-9]* NVMTL: stats10 \([0-9:]*\) .*| \(gpu [0-9]* busy.*\)$/   \1 \2/p' "$T/plugin-stats.log" | tee -a "$LOG"
fi
say "== read-only host imports so far (PhxBringup 45+): $(sysctl -n debug.phxhost_ro_imports 2>/dev/null || echo '?')"
say "== GC hub protection faults (PhxBringup 48+, status 0 = none since boot): $(sysctl -n debug.phxvm_fault 2>/dev/null || echo '? (PhxBringup before 48)')"
# W2b: does WindowServer's Mesa shader disk cache fill, and does it outlive a boot? The plugin's line at start names the
# directory and the ids (Mesa leaves the cache off when the effective ids differ from the real ones)
MC=$(grep -a "^pid ${WS:-x} NVMTL: vk: WindowServer has no writable HOME" "$PLOG" 2>/dev/null | tail -1 | sed -n 's/.*Mesa shader disk cache at //p')
if [ -n "$MC" ]; then
    MD=${MC%% (uid *}; UPNOW=999999; [ -n "${BOOTS:-}" ] && UPNOW=$(( ( $(date +%s) - BOOTS ) / 60 + 1 ))
    say "== WindowServer's Mesa shader cache: $MC"
    say "   $(sudo find "$MD" -type f 2>/dev/null | wc -l | tr -d ' ') files, $(sudo du -sk "$MD" 2>/dev/null | cut -f1) KB, of them written since boot: $(sudo find "$MD" -type f -mmin -$UPNOW 2>/dev/null | wc -l | tr -d ' '); in it: $(sudo ls "$MD" 2>/dev/null | head -5 | tr '\n' ' ')"
else say "== WindowServer's Mesa shader cache: no line from the plugin for pid ${WS:-?} in $PLOG"; fi
# W4: who waits for each composite - PhxAccel's swap (the marks reach it) or WindowServer itself
say "== WindowServer frame completion: $(grep -a "^pid ${WS:-x} NVMTL: WindowServer frame completion:" "$PLOG" 2>/dev/null | tail -1 | sed 's/.*frame completion: //' | grep . || echo 'no line from the plugin (WindowServer waits for each composite itself)')"
# W2b: the plugin's own caches in WindowServer - what its start loaded, and what is on disk now
say "== WindowServer's pipeline and lowering caches (W2b)"
grep -a "^pid ${WS:-x} NVMTL: \(pcache\|lowering cache\):" "$PLOG" 2>/dev/null | sed 's/^pid [0-9]* NVMTL: /   /' | tail -6 | tee -a "$LOG"
PCF=$(grep -a "^pid ${WS:-x} NVMTL: pcache: ON - " "$PLOG" 2>/dev/null | tail -1 | sed -n 's/.*pcache: ON - \(.*\), [0-9]* KB loaded.*/\1/p')
[ -n "$PCF" ] && say "   the file now: $(sudo stat -f '%z bytes, written %Sm' "$PCF" 2>/dev/null || echo 'not written yet')"
say "== summary (fps, WindowServer CPU %, display pipe ms per frame, gaps 1/2/3/4+)"
column -t "$T/summary.log" 2>/dev/null | sed 's/^/   /' | tee -a "$LOG" || cat "$T/summary.log" | tee -a "$LOG"
pgrep -x WindowServer >/dev/null && say "WindowServer still runs" || say "WindowServer GONE"
say "== done $(date '+%T')"
