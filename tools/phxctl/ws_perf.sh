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
#      bash gpu/ws_perf.sh quick  ~2 min: no wait after boot, nothing by hand: idle / fpsanim / Mission Control / Launchpad /
#                                 a Launchpad folder / minimizing a window / dragging a window (uiauto, a fixed path)
#      bash gpu/ws_perf.sh pacing     ~4 min, nothing by hand: fpsanim 12 times for 10 s and twice for half a minute, on the fixed scene
#                                 (round 91 took 24 and a minute; a round's test is kept under 5 minutes). In 5 of
#                                 20 passes of rounds 85-90 it ran a whole pass at 60-100 fps at low CPU, marks and masks on or off. A
#                                 1 s profile the first few times that shows, and one of a normal run to set beside them.
#                                 Round 92: every other pass paced by the display link (fpsanim vsync) and not by its 1/120 s
#                                 timer, whose offset to the VBL tick is one random number per run; the ticks second by second;
#                                 with PhxBringup 53 the parts of a copied frame's time and where the panel's scan was.
#      bash gpu/ws_perf.sh pacing complete   ~4 min, nothing by hand, no reboot: round 92 found everything paced by the display link at
#                                 ~64 fps (a frame every other tick) while a timer with a lucky offset got 120. A copied frame is
#                                 reported complete on the next VBL tick (debug.nvaccel_iop_vsync=1), the tick WindowServer decides
#                                 its next frame on. Within one boot: that switch 1 / 0 / 1 / 0, each with fpsanim by display link,
#                                 by timer, Mission Control and a dragged window; the switch back as the boot had it at the end.
#      bash gpu/ws_perf.sh pacing sweep      ~4 min, nothing by hand (PhxAccel of round 94+): round 93's switch changed nothing, so the
#                                 offset between the clients' display link and WindowServer's cycle is tried: one of the VBL tick's
#                                 two handlers called 2, 4, 6 ms late (debug.phxfb_vbl_delay_who / _us), fpsanim by display link and
#                                 Mission Control under each; no delay first and last; off again at the end.
#      bash gpu/ws_perf.sh pacing phase      ~3 min, nothing by hand, no reboot (fpsanim of round 95+): round 94's delays moved
#                                 WindowServer's frame and the clients' display link together, so the move is shifted from the
#                                 app's side: fpsanim makes it 0..7 ms after its display-link callback, a pass for each; then
#                                 what WindowServer itself logged during a display-link pass and during a drag (ws-log-*.log).
#      bash gpu/ws_perf.sh pacing staged     the same comparison for debug.phxfb_vbl_staged (the tick armed early and re-armed)
#      bash gpu/ws_perf.sh ab masks   the same comparison for round 90's descriptor masks, the composite marks left as they are
#      bash gpu/ws_perf.sh ab     ~8 min, nothing by hand, W4's comparison within one boot (PhxBringup 52+): a pass to warm
#                                 the shaders up, then composite marks off / on / off / on, then a pass of each with
#                                 profiles (the profiler slows WindowServer down, so the others run without it). Tags
#                                 warm-, off1-, on1-, off2-, on2-, prof-off-, prof-on-. Screenshots last, marks on and off.
#                                 The marks end up as this boot had them.
#      bash gpu/ws_perf.sh calibrate   once: where the Launchpad folder is (Enter, then hover it for 6 s), and the permissions the
#                                 automatic folder and minimize scenarios need (macOS asks: Accessibility, Finder)
# The scenarios the user found slow (2026-11-03): opening a folder in Launchpad (uiauto clicks the calibrated point, then
# Escape twice) and minimizing a window to the Dock and back (a Finder window: Cmd-M through uiauto, back through
# Finder's reopen - round 77 showed AppleScript's "collapsed" moves nothing on macOS 15). At the end: PhxBringup 49's
# GPU VM fault report and the first fault's snapshot, into the logs; with PhxBringup 51 (F1c) also 10 s of its exact
# mode (every gfx submission waited for: slow on purpose, a diagnostic, not a measurement) and the carve-out hunt for
# the faulting address.
set -u
[ "$(id -u)" != 0 ] || { echo "run it without sudo (it asks for the password itself, for sample)"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
VID=$HERE/../video
LOG=~/nullarc_ws_perf.txt; : > "$LOG"
LOGS=~/gpu/nullarc_logs.sh; [ -f "$HERE/nullarc_logs.sh" ] && LOGS="$HERE/nullarc_logs.sh"
ANIM=~/gpu/metal/fpsanim; [ -x "$HERE/../metal/fpsanim" ] && ANIM=$(cd "$HERE/../metal" && pwd)/fpsanim
T=$(mktemp -d /tmp/wsperf.XXXXXX)
say() { echo "$*" | tee -a "$LOG"; }
# round 83: the plugin's running totals at each scenario's start and end (statsnow lines in its log): a new tag in this
# file makes WindowServer's plugin write one at its next submission
SREQ=${WS_STATS_REQ:-/tmp/nvmtl-stats-request}
# " all" after a tag (round 90): the plugin's new descriptor sets write every binding, the way before the mask fix
SALL=""
stats_req() { echo "$1$SALL" > "$SREQ" 2>/dev/null; chmod 644 "$SREQ" 2>/dev/null; }
finish() {
    local line d=""
    set +u   # nothing here may end the script before the logs are saved
    [ -n "$MARKS_SET" ] && sudo -n sysctl -w debug.phx_surfmark="${MARKS_BOOT:-0}" >/dev/null 2>&1   # as this boot had them
    [ -n "$KNOB_SET" ] && [ -n "$KNOB_BOOT" ] && sudo -n sysctl -w "debug.$KNOB=$KNOB_BOOT" >/dev/null 2>&1
    [ -n "$SWEEP_SET" ] && { sudo -n sysctl -w debug.phxfb_vbl_delay_who=0 >/dev/null 2>&1; sudo -n sysctl -w debug.phxfb_vbl_delay_us=0 >/dev/null 2>&1; }
    SALL=""; stats_req end
    [ -n "$SCENE_IDS$SCENE_HID" ] && scene_down
    line=$(bash "$LOGS" wsperf "$LOG" "$T"/*.log "$T"/*.bin "$T"/*.jpg | tail -1)
    echo "$line" | tee -a "$LOG"
    case $line in "logs: "*) d=${line#logs: };; esac
    # F1c (PhxBringup 51+): the hunt reads all of the carve-out below the TMR - only once everything else is on the stick.
    # Its file is started before it runs and says how it ended (round 78 left none and nothing told why); closing the
    # window or Ctrl-C no longer cuts it short.
    if [ -n "$d" ] && [ -d "$d" ] && sysctl -n debug.phxvm_fault_sync >/dev/null 2>&1; then
        local h="$d/gpu-fault-hunt.txt" e
        echo "== F1c hunt: searching the GPU's memory for the faulting address (up to 90 s) - do not close this window"
        trap '' HUP INT
        echo "hunt started $(date '+%T')" > "$h"; sync
        if e=$(sudo -n sysctl -w debug.phxvm_fault_hunt=1 2>&1 >/dev/null); then sysctl -n debug.phxvm_fault_hunt >> "$h" 2>&1
        else echo "hunt failed: sudo -n sysctl -w debug.phxvm_fault_hunt=1: ${e:-no message}" >> "$h"; fi
        echo "hunt ended $(date '+%T')" >> "$h"; sync
        echo "== F1c hunt: $(sed -n 3p "$h" | cut -c1-160)"
        echo "== all done: the window may be closed"
    fi
    rm -rf "$T"
}
MARKS_SET=""; SCENE_IDS=""; SCENE_HID=""
trap finish EXIT
ioreg -rc PhxAMDFB -d0 | grep -q PhxAMDFB || { say "STOP: PhxAMDFB does not have the panel on this boot (not an M2 boot)"; exit 1; }
sudo -v || exit 1
( while sleep 50; do sudo -n true 2>/dev/null || exit; done ) >/dev/null 2>&1 & KEEP=$!
trap 'kill $KEEP 2>/dev/null; finish' EXIT

K="nvaccel_iop_ok nvaccel_iop_gap1 nvaccel_iop_gap2 nvaccel_iop_gap3 nvaccel_iop_gap4 nvaccel_iop_phase_us_sum
   nvaccel_iop_copy_skip nvaccel_iop_blank nvaccel_iop_fail phxfb_vbl_n nvaccel_surface_gpu_marks nvaccel_surface_gpu_waits
   nvaccel_surface_pageoffs nvaccel_surface_pageoff_waits nvaccel_iop_vsync_waits nvaccel_iop_vsync_late phxfb_vbl_late_us_sum
   nvaccel_surface_gpu_timeouts nvaccel_iop_gpu_copies nvaccel_iop_gpu_fail nvaccel_iop_gpu_busy phxscanout_copies
   phxscanout_us_sum phxscanout_moving phxscanout_gpuwait_us phxscanout_gpulate phxvcn_sem_miss
   phxscanout_lock_us phxscanout_flipwait_us phxscanout_flipwaits phxscanout_map_us phxscanout_sdma_us phxscanout_verify_us"
snap() { for k in $K; do printf '%s=%s ' "$k" "$(sysctl -n debug.$k 2>/dev/null || echo 0)"; done; }
val() { echo "$1" | tr ' ' '\n' | sed -n "s/^$2=//p"; }
WS=$(pgrep -x WindowServer | head -1)
cputime() { ps -o time= -p "$1" 2>/dev/null | awk -F: '{ s = 0; for (i = 1; i <= NF; i++) s = s * 60 + $i; printf "%.2f", s }'; }
avg() { awk -v u="$1" -v n="$2" -v d="${3:-1000}" -v f="${4:-%.2f}" 'BEGIN { if (n > 0) printf f, u / n / d; else printf "-" }'; }
beep() { afplay "/System/Library/Sounds/$1.aiff" >/dev/null 2>&1 & }

# pacing mode: from inside measure's loop, <tag> <second> <its frames>: a 1 s profile of WindowServer and fpsanim, the first 4 times a
# run sinks below 105 frames a second (past its first two seconds: the window's start), and once in a normal run. In measure's
# background jobs (sp, its local).
PACING=""; PACE_REF=""; PACE_DIPS=0; PACE_TAG=""
KNOB=""; KNOB_SET=""; KNOB_BOOT=""; SWEEP_SET=""
# PhxBringup 53: debug.phxscanout_vpos before and after a scenario -> the frames in each sixteenth of the panel's scan,
# at the three moments it counts ("lines N blank S..E | 16 numbers | 16 | 16"); nothing with an earlier kext
vpos_diff() {
    [ -n "$1" ] && [ -n "$2" ] || return 0
    printf '%s\n%s\n' "$1" "$2" | awk -F' [|] ' 'NR == 1 { for (g = 2; g <= 4; g++) { n = split($g, v, " "); for (i = 1; i <= n; i++) a[g, i] = v[i] } next }
        { split("x;called;flip_landed;flip_written", name, ";"); print "   panel scan (" $1 "), frames by sixteenth of the scan:"
          for (g = 2; g <= 4; g++) { n = split($g, v, " "); line = ""; for (i = 1; i <= n; i++) line = line " " (v[i] - a[g, i]); printf "      %-13s%s\n", name[g], line } }'
}
pace_sample() {
    sudo -n sample "$WS" 1 -file "$T/sample-ws-$1.log" >/dev/null 2>&1 & sp="${sp:-} $!"
    local a; a=$(pgrep -x fpsanim | head -1)
    [ -n "$a" ] && { sudo -n sample "$a" 1 -file "$T/sample-fpsanim-$1.log" >/dev/null 2>&1 & sp="$sp $!"; }
}
pace_probe() {
    [ "$2" -ge 3 ] || return 0
    if [ "$3" -lt 105 ]; then
        [ "$PACE_DIPS" -lt 4 ] && [ "$PACE_TAG" != "$1" ] && { PACE_TAG=$1; PACE_DIPS=$((PACE_DIPS + 1)); pace_sample "dip-$1"; say "   (profiling a dip: $1, second $2, $3 frames)"; }
    elif [ -z "$PACE_REF" ] && [ "$2" = 4 ]; then PACE_REF=1; pace_sample "normal-$1"; fi
    return 0
}
# one scenario: <tag> <seconds> <profile: 0 none, 1 from the start, 2 from second 10> <command run in the background
# meanwhile, or "">. Waits only for its own background jobs (a bare `wait` would wait for the sudo keep-alive loop).
measure() {
    local tag=$1 s=$2 prof=$3 cmd=$4 a b w0 w1 m0 m1 per="" f0 f1 i job="" sp="" t0 v0 v1 k0 k1 tper=""
    t0=$(date '+%T')
    stats_req "s-$tag"
    [ -n "$cmd" ] && { bash -c "$cmd" > "$T/cmd-$tag.log" 2>&1 & job=$!; }
    sleep 0.5
    a=$(snap); w0=$(cputime "$WS"); m0=$(sysctl -n debug.nvaccel_iop_copy_us_max 2>/dev/null || echo 0)
    if [ "$prof" != 0 ] && [ -n "$WS" ]; then
        ( [ "$prof" = 2 ] && sleep 10; sudo -n sample "$WS" 5 -file "$T/sample-ws-$tag.log" >/dev/null 2>&1 ) & sp=$!
        # Launchpad is drawn by the Dock: its scenarios profile the Dock too (round 76: 8-11 fps there with WindowServer
        # mostly idle)
        case $tag in launchpad*|minimize) dk=$(pgrep -x Dock | head -1)
            [ -n "$dk" ] && { sudo -n sample "$dk" 5 -file "$T/sample-dock-$tag.log" >/dev/null 2>&1 & sp="$sp $!"; } ;; esac
    fi
    v0=$(sysctl -n debug.phxscanout_vpos 2>/dev/null)
    f0=$(sysctl -n debug.nvaccel_iop_ok 2>/dev/null || echo 0); k0=$(sysctl -n debug.phxfb_vbl_n 2>/dev/null || echo 0)
    for i in $(seq 1 "$s"); do
        sleep 1
        f1=$(sysctl -n debug.nvaccel_iop_ok 2>/dev/null || echo 0); per="$per $((f1 - f0))"
        if [ -n "$PACING" ]; then
            k1=$(sysctl -n debug.phxfb_vbl_n 2>/dev/null || echo 0); tper="$tper $((k1 - k0))"; k0=$k1
            pace_probe "$tag" "$i" $((f1 - f0))
        fi
        f0=$f1
    done
    v1=$(sysctl -n debug.phxscanout_vpos 2>/dev/null)
    stats_req "e-$tag"
    b=$(snap); w1=$(cputime "$WS"); m1=$(sysctl -n debug.nvaccel_iop_copy_us_max 2>/dev/null || echo 0)
    [ -n "$job" ] && wait $job 2>/dev/null
    [ -n "$sp" ] && wait $sp 2>/dev/null
    for k in $K; do x=$(val "$b" $k); y=$(val "$a" $k); eval "D_$k=$(( ${x:-0} - ${y:-0} ))"; done
    local fr=$D_nvaccel_iop_ok gaps=$(( D_nvaccel_iop_gap1 + D_nvaccel_iop_gap2 + D_nvaccel_iop_gap3 + D_nvaccel_iop_gap4 ))
    say "-- $tag ($s s, $t0-$(date '+%T'))"
    say "   frames: $fr = $(avg $fr $s 1 %.1f) fps (refresh $(avg $D_phxfb_vbl_n $s 1 %.1f)/s); second by second:$per"
    say "   gaps in refreshes: 1: $D_nvaccel_iop_gap1  2: $D_nvaccel_iop_gap2  3: $D_nvaccel_iop_gap3  4+: $D_nvaccel_iop_gap4; frame start after its tick $(avg $D_nvaccel_iop_phase_us_sum $gaps) ms"
    say "   display pipe: SDMA copy+flip $(avg $D_phxscanout_us_sum $D_phxscanout_copies) ms/frame, of it waiting for the GPU $(avg $D_phxscanout_gpuwait_us $D_phxscanout_copies) ms (late $D_phxscanout_gpulate); dropped busy $D_nvaccel_iop_gpu_busy (still drawn $D_phxscanout_moving), refused $D_nvaccel_iop_gpu_fail, skipped $D_nvaccel_iop_copy_skip"
    say "   WindowServer: CPU $(awk -v a=${w0:-0} -v b=${w1:-0} -v s=$s 'BEGIN { printf "%.0f", (b - a) / s * 100 }') % of a core, composite marks $D_nvaccel_surface_gpu_marks, waits $D_nvaccel_surface_gpu_waits (timeouts $D_nvaccel_surface_gpu_timeouts), CPU locks $D_nvaccel_surface_pageoffs (waited $D_nvaccel_surface_pageoff_waits), frames held for their tick $D_nvaccel_iop_vsync_waits (late $D_nvaccel_iop_vsync_late), ticks late by $(avg $D_phxfb_vbl_late_us_sum $D_phxfb_vbl_n) ms; MMHUB flushes $D_phxvcn_sem_miss"
    [ -n "$tper" ] && say "   VBL ticks second by second:$tper"
    if [ -n "$v1" ]; then
        say "   copied frame, ms: before the lock $(avg $D_phxscanout_lock_us $D_phxscanout_copies), previous flip $(avg $D_phxscanout_flipwait_us $D_phxscanout_copies) ($D_phxscanout_flipwaits of $D_phxscanout_copies frames waited), source $(avg $D_phxscanout_map_us $D_phxscanout_copies), SDMA $(avg $D_phxscanout_sdma_us $D_phxscanout_copies), check $(avg $D_phxscanout_verify_us $D_phxscanout_copies)"
        vpos_diff "$v0" "$v1" | while IFS= read -r l; do say "$l"; done
    fi
    [ -n "$PACING" ] && grep -q '^fpsanim:' "$T/cmd-$tag.log" 2>/dev/null && say "   $(grep '^fpsanim:' "$T/cmd-$tag.log" | head -1 | cut -c1-280)"
    [ "$m1" -gt "$m0" ] && say "   !! a frame copy took $(( m1 / 1000 )) ms (the slowest since boot)"
    [ -s "$T/sample-dock-$tag.log" ] && say "   Dock profile: sample-dock-$tag.log"
    grep -qiE 'execution error|not allowed|not authori|error' "$T/cmd-$tag.log" 2>/dev/null &&
        say "   !! the scenario's command failed: $(grep -iE 'error|not allowed|not authori' "$T/cmd-$tag.log" | head -1 | cut -c1-160)"
    [ "$prof" != 0 ] && [ -s "$T/sample-ws-$tag.log" ] && say "   profile: sample-ws-$tag.log ($(sed -n '/^Sort by top of stack/,/^Binary/p' "$T/sample-ws-$tag.log" | grep -E '\(in ' | grep -vE 'cvwait|semaphore_|workq|mach_msg2_trap|__semwait|kevent' | head -3 | sed 's/^ *//; s/  */ /g' | cut -c1-60 | tr '\n' ';'))"
    echo "$tag $fr" >> "$T/frames.txt"
    echo "$tag fps=$(avg $fr $s 1 %.1f) ws_cpu=$(awk -v a=${w0:-0} -v b=${w1:-0} -v s=$s 'BEGIN { printf "%.0f", (b - a) / s * 100 }') pipe_ms=$(avg $D_phxscanout_us_sum $D_phxscanout_copies) gaps=$D_nvaccel_iop_gap1/$D_nvaccel_iop_gap2/$D_nvaccel_iop_gap3/$D_nvaccel_iop_gap4" >> "$T/summary.log"
}

say "== ws_perf (W0) $(date '+%F %T'), $(sw_vers -productVersion), PhxBringup $(ioreg -rc PhxBringup -d1 | sed -n 's/.*"phx-build" = \([0-9]*\).*/\1/p' | head -1)"
say "   panel: $(system_profiler SPDisplaysDataType 2>/dev/null | sed -n 's/^ *Resolution: //p' | head -1); refresh $(ioreg -rc PhxAMDFB -d1 | sed -n 's/.*"PhxFBRefreshMilliHz" = \([0-9]*\).*/\1/p' | head -1) mHz"
say "   settings: vsync $(sysctl -n debug.nvaccel_iop_vsync 2>/dev/null), gpucopy $(sysctl -n debug.nvaccel_iop_gpucopy 2>/dev/null) ($(sysctl -n debug.phxscanout_state 2>/dev/null)), VCN held $(ioreg -rc PhxBringup -d1 | grep -q '"phx-vcn" = 1' && echo yes || echo no), WindowServer pid ${WS:-?}"
say "   uptime $(uptime | sed 's/.*up \([^,]*\),.*/\1/'), WindowServer CPU since start $(cputime "$WS") s; read-only host imports so far $(sysctl -n debug.phxhost_ro_imports 2>/dev/null || echo '? (PhxBringup before 45)')"

# uiauto (the input events of the Launchpad folder scenario), run from a copy like the probe
UI=""; for u in "$HERE/uiauto" "$HERE/../metal/uiauto"; do [ -f "$u" ] && { cp "$u" "$T/uiauto" && chmod +x "$T/uiauto" &&
    xattr -d com.apple.quarantine "$T/uiauto" 2>/dev/null; UI=$T/uiauto; break; }; done
POS=~/gpu/launchpad_folder.pos
# Finder answers -10010 to "close (every window whose id is N)" (rounds 83-86: the scene's windows stayed open, and in round
# 85 minimize's piled up, one a pass, under the measurements). Only statements that have worked on the Mac here: the window
# by its id into a variable, raised, closed as window 1 once that is surely it (round 84's bare "close window 1" took a window
# of the scene).
close_finder_window() {
    osascript -e 'tell application "Finder"' -e "set w to (first window whose id is $1)" -e 'set index of w to 1' \
              -e "if id of window 1 is not $1 then error \"window $1 is not in front\"" -e 'close window 1' -e 'end tell'
}
# a Finder window to the Dock and back, <n> times: Cmd-M (uiauto), then Finder's reopen, which brings back its minimized
# window as a click on its Dock icon does. No Cmd-M when Finder could not bring the window to the front (it would hit
# another window, or Terminal). Closed however the scenario ends.
FINDER="osascript -e 'tell application \"Finder\"' -e 'set w to make new Finder window' -e 'activate' -e 'get id of w' -e 'end tell'"
minimize_cmd() {
    cat <<EOF
$(declare -f close_finder_window)
fid=\$($FINDER) || exit 1
trap 'close_finder_window \$fid' EXIT
sleep 1.2
for i in \$(seq $1); do
    osascript -e 'tell application "Finder"' -e "set w to (first window whose id is \$fid)" -e 'set index of w to 1' -e 'end tell' || exit 1
    '$UI' key 46 cmd; sleep 1.6
    osascript -e 'tell application "Finder"' -e 'reopen' -e 'activate' -e 'end tell'; sleep 1.6
done
EOF
}
# how many of Finder's windows are minimized now (System Events: macOS asks once to let Terminal control it). Counted
# over every window: round 78's calibrate asked "window 1" and got another, unminimized window (false, false) while the
# scenario itself did move a window (40 fps against round 77's 1.7)
minimized() { osascript -e 'tell application "System Events" to get value of attribute "AXMinimized" of every window of process "Finder"' 2>&1 |
              tr ',' '\n' | grep -c true; }
if [ "${1:-}" = calibrate ]; then
    [ -n "$UI" ] || { say "STOP: no uiauto next to this script"; exit 1; }
    "$UI" check | tee -a "$LOG"
    # the minimize scenario once, checked: macOS asks to let Terminal control Finder and System Events the first time
    m0=$(minimized); fid=$(bash -c "$FINDER" 2>/dev/null); sleep 1.2; "$UI" key 46 cmd; sleep 1.6; m1=$(minimized)
    osascript -e 'tell application "Finder"' -e 'reopen' -e 'activate' -e 'end tell' >/dev/null 2>&1; sleep 1.6; m2=$(minimized)
    close_finder_window "$fid" >/dev/null 2>&1
    if [ "$m1" -gt "$m0" ] 2>/dev/null && [ "$m2" -lt "$m1" ] 2>/dev/null; then say "   minimize: a Finder window went to the Dock and back"
    else say "   !! minimize: minimized Finder windows before $m0, after Cmd-M $m1, after reopen $m2 (want one more, then one less) - allow Terminal to control Finder and System Events (System Settings > Privacy & Security > Automation) and run calibrate again"; fi
    # Enter while Terminal still has the keyboard: once Launchpad is open, a key would go to it (Return opens an app).
    # Then a countdown with a tick a second; the pointer's place is taken at the end, without a key.
    say ">> press Enter: Launchpad opens, and you have 6 s to put the mouse pointer on a FOLDER there (do not click)"
    read -r _ < /dev/tty
    open -a Launchpad; beep Glass
    for i in 6 5 4 3 2 1; do sleep 1; beep Tink; done
    p=$("$UI" pos); mkdir -p ~/gpu; echo "$p" > "$POS"
    beep Hero; sleep 0.5; open -a Launchpad
    say "== the Launchpad folder is at $p (saved in $POS); calibrate again whenever you move it"
    exit 0
fi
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
[ "$UPMIN" -lt 10 ] && [ "$MODE" != quick ] && [ "$MODE" != ab ] && [ "$MODE" != pacing ] && say "!! measured $UPMIN min after boot: cold shader caches mix in"
# Round 83: the same scene in every run, so that rounds compare - other apps hidden (Terminal and Finder stay), three
# Finder windows of /System/Applications at fixed places; all of it undone after the automatic part. Round 82 showed
# the open windows moved texture creation alone between 0.17 and 0.64 ms a frame with one and the same plugin.
SCENE_IDS=""; SCENE_HID=""; SCENE_PLACES=()
scene_up() {
    local names n id others
    others=$(osascript -e 'tell application "Finder" to count windows' 2>/dev/null) || others="?"
    names=$(osascript -e 'tell application "System Events" to get name of every process whose visible is true and background only is false' 2>/dev/null) || {
        say "== fixed scene: not set up (System Events not allowed: run 'bash gpu/ws_perf.sh calibrate')"; return; }
    IFS=, read -r -a _apps <<< "$names"
    for n in ${_apps[@]+"${_apps[@]}"}; do n=${n# }; case $n in Terminal|Finder|Dock|SystemUIServer|ControlCenter|WindowManager|"Notification Center"|loginwindow|"") ;; *)
        osascript -e "tell application \"System Events\" to set visible of process \"$n\" to false" >/dev/null 2>&1 && SCENE_HID="$SCENE_HID|$n" ;; esac; done
    for b in "200, 150, 1300, 900" "800, 400, 1900, 1150" "1400, 650, 2500, 1400"; do
        id=$(osascript -e 'tell application "Finder"' -e 'set w to make new Finder window' \
                       -e 'set target of w to (POSIX file "/System/Applications" as alias)' -e "set bounds of w to {$b}" \
                       -e 'set current view of w to icon view' -e 'get id of w' -e 'end tell' 2>/dev/null) && { SCENE_IDS="$SCENE_IDS $id"; SCENE_PLACES+=("$b"); }
    done
    sleep 1
    say "== fixed scene: hid $([ -n "$SCENE_HID" ] && echo "${SCENE_HID#|}" || echo nothing); Finder windows$SCENE_IDS of /System/Applications; other Finder windows open before it: $others; windows on screen now: $(osascript -e 'tell application "System Events" to count (windows of (every process whose visible is true))' 2>/dev/null | tr -d ' ' | tr ',' '+')"
}
scene_down() {
    local id n
    for id in $SCENE_IDS; do close_finder_window "$id" >/dev/null 2>&1; done
    # macOS's bash 3.2 with set -u: "${a[@]}" of an empty array is an unbound variable and ends the script (round 86: nothing
    # to hide, and it ended here twice, the second time in finish, before the logs were saved)
    IFS='|' read -r -a _apps <<< "${SCENE_HID#|}"
    for n in ${_apps[@]+"${_apps[@]}"}; do [ -n "$n" ] && osascript -e "tell application \"System Events\" to set visible of process \"$n\" to true" >/dev/null 2>&1; done
    pgrep -qx Terminal && osascript -e 'tell application "Terminal" to activate' >/dev/null 2>&1   # the drag brought Finder in front of it
    SCENE_IDS=""; SCENE_HID=""
}
# Round 85: the scene as scene_up set it, before every pass: its windows in their places and order, Finder in front. Round
# 84's scene lost a window halfway through, and the passes after it measured a lighter screen (Mission Control's descriptor
# sets a frame: ~600, then ~370), which looked like the change under test.
scene_reset() {
    local i=0 id m
    for id in $SCENE_IDS; do
        osascript -e 'tell application "Finder"' -e 'activate' -e "set w to (first window whose id is $id)" -e 'set index of w to 1' \
                  -e "set bounds of w to {${SCENE_PLACES[$i]}}" -e 'end tell' >/dev/null 2>&1 ||
            say "!! the scene lost Finder window $id: this pass measures a lighter screen than the ones before it"
        i=$((i + 1))
    done
    m=$(minimized); [ "${m:-0}" -gt 0 ] 2>/dev/null && say "!! $m Finder window(s) minimized at the start of this pass"
    sleep 0.5
}
# Round 84: a window dragged by uiauto on a fixed path, so that this too compares between runs (by hand, round 83's drag
# stopped after 18 s of 30): the scene's last Finder window by its top edge. uiauto ends 40,30 from where it began: the
# window's place afterwards tells that the drag moved it at all, then it goes back.
drag_scene() {
    local tag=$1 pr=$2 id=${SCENE_IDS##* } b e x0 y0 x1 y1 ex ey
    if [ -z "$UI" ] || [ -z "$id" ] || ! "$UI" check >/dev/null 2>&1; then
        say "-- $tag skipped: no scene window, or uiauto cannot post events (run 'bash gpu/ws_perf.sh calibrate')"; return; fi
    b=$(osascript -e 'tell application "Finder"' -e 'activate' -e "set w to (first window whose id is $id)" -e 'set index of w to 1' \
                  -e 'get bounds of w' -e 'end tell' 2>/dev/null)
    IFS=', ' read -r x0 y0 x1 y1 <<< "$b"
    [ -n "${y1:-}" ] || { say "-- $tag skipped: Finder did not say where its window is ($b)"; return; }
    sleep 0.5
    measure "$tag" 8 "$pr" "'$UI' drag $(( (x0 + x1) / 2 )) $(( y0 + 10 )) 500 250 9"
    e=$(osascript -e "tell application \"Finder\" to get bounds of (first window whose id is $id)" 2>/dev/null)
    IFS=', ' read -r ex ey _ <<< "$e"
    ex=$(( ${ex:-99999} - x0 - 40 )); ey=$(( ${ey:-99999} - y0 - 30 ))   # 1 point off is normal (round 84: 39, 30)
    [ "${ex#-}" -le 2 ] && [ "${ey#-}" -le 2 ] || say "   !! the drag left the window at {$e}, not 40,30 from {$b}: the numbers above are not a drag"
    osascript -e 'tell application "Finder"' -e "set w to (first window whose id is $id)" -e "set bounds of w to {$b}" -e 'end tell' >/dev/null 2>&1
}
# one pass of the automatic scenarios: <tag prefix> <profile 0/1> <cycles of each toggle> [only these scenarios]. Each
# cycle in, wait, out, wait; Mission Control and Launchpad toggle when opened again (as their keys do).
scenes() {
    local p=$1 pr=$2 n=$3 only=${4:-}
    wanted() { [ -z "$only" ] || case " $only " in *" $1 "*) return 0;; *) return 1;; esac; }
    scene_reset
    wanted fpsanim && [ -x "$ANIM" ] && measure "${p}fpsanim" 8 "$pr" "'$ANIM' 10"
    wanted missioncontrol && measure "${p}missioncontrol" $((n * 4)) "$pr" "for i in \$(seq $n); do open -a 'Mission Control'; sleep 2; open -a 'Mission Control'; sleep 1.8; done"
    wanted launchpad && measure "${p}launchpad" $((n * 4)) "$pr" "for i in \$(seq $n); do open -a Launchpad; sleep 2; open -a Launchpad; sleep 1.8; done"
    # a Launchpad folder opened and closed: Launchpad, a click on the calibrated folder, Escape (the folder), Escape (Launchpad)
    if wanted launchpad-folder; then
        if [ -n "$UI" ] && [ -s "$POS" ] && "$UI" check >/dev/null 2>&1; then
            read -r FX FY < "$POS"
            measure "${p}launchpad-folder" $((n * 5)) "$pr" "for i in \$(seq $n); do open -a Launchpad; sleep 1.5; '$UI' click $FX $FY; sleep 1.8; '$UI' key 53; sleep 1; '$UI' key 53; sleep 0.8; done"
        else
            say "-- launchpad-folder skipped: run 'bash gpu/ws_perf.sh calibrate' once (the folder's place, the permission)"
        fi
    fi
    # a Finder window minimized to the Dock and back (the genie animation both ways)
    if wanted minimize; then
        if [ -n "$UI" ] && "$UI" check >/dev/null 2>&1; then
            measure "${p}minimize" $((n * 4 + 1)) "$pr" "$(minimize_cmd "$n")"
        else
            say "-- minimize skipped: uiauto cannot post keys (run 'bash gpu/ws_perf.sh calibrate')"
        fi
    fi
    wanted drag && drag_scene "${p}drag" "$pr"
}
# Round 88: what a CPU reader of the screen gets with the marks on and off: screenshots while windows are drawn, for looking
# at afterwards. A half-drawn composite shows as a torn or blank window. macOS may ask once to let Terminal record the screen.
shots() {
    local tag=$1 i j
    "$UI" drag 1950 660 500 250 4 >/dev/null 2>&1 & j=$!
    for i in 1 2 3; do sleep 1; screencapture -x -t jpg "$T/shot-$tag-drag$i.jpg" 2>/dev/null; done
    wait $j 2>/dev/null
    open -a 'Mission Control'; sleep 0.25; screencapture -x -t jpg "$T/shot-$tag-mc.jpg" 2>/dev/null; sleep 1.5; open -a 'Mission Control'; sleep 1.5
    for i in "$T/shot-$tag"-*.jpg; do [ -f "$i" ] && sips -Z 1600 "$i" >/dev/null 2>&1; done
}
# What the comparison switches: composite marks (W4), or with `ab masks` the plugin's descriptor masks (round 90: 0 writes every
# binding as before, 1 the mask). The plugin looks at the request file every 200 ms.
ab_set() {
    if [ "${AB_WHAT:-marks}" = masks ]; then
        if [ "$1" = 1 ]; then SALL=""; else SALL=" all"; fi
        stats_req "ab-$1-$(date +%s)"; sleep 1
        say "== descriptor masks $([ "$1" = 1 ] && echo 'ON: a new set writes what the shader reads' || echo 'off: a new set writes every binding') ($(date '+%T'))"; sync
    else marks "$1"; fi
}
# W4: composite marks on or off (PhxBringup 52's switch; the plugin asks once a second). The report goes to the disk at each
# change: after a hang while they are on, it still says which pass it was
marks() {
    sudo -n sysctl -w debug.phx_surfmark="$1" >/dev/null 2>&1 || say "!! could not set debug.phx_surfmark=$1"
    MARKS_SET=1; sleep 2
    say "== composite marks $([ "$1" = 1 ] && echo 'ON: the swap waits for each composite in the kernel' || echo 'off: WindowServer waits for each composite') ($(date '+%T'); so far: marks $(sysctl -n debug.nvaccel_surface_gpu_marks 2>/dev/null), waits $(sysctl -n debug.nvaccel_surface_gpu_waits 2>/dev/null), timeouts $(sysctl -n debug.nvaccel_surface_gpu_timeouts 2>/dev/null))"
    sync
}
if [ "$MODE" = ab ] && ! sysctl -n debug.phx_surfmark >/dev/null 2>&1; then
    say "STOP: this PhxBringup has no debug.phx_surfmark (52+ needed): copy the stick's EFI-Kexts into EFI/OC/Kexts and reboot"; exit 1
fi
case $MODE in quick) AUTO_LEN='~1.5 min';; ab) AUTO_LEN='~8 min';; pacing) AUTO_LEN='~3-4 min';; *) AUTO_LEN='~3 min';; esac   # not inside $(): bash 3.2 ends that at the first )
say "== automatic part: hands off the mouse and keyboard ($AUTO_LEN)"
scene_up
# pacing complete / staged: one switch of the frame pacing, set for a pass (finish puts it back as the boot had it)
knob() {
    sudo -n sysctl -w "debug.$KNOB=$1" >/dev/null 2>&1 || say "!! could not set debug.$KNOB=$1"
    KNOB_SET=1; sleep 1
    say "== debug.$KNOB = $(sysctl -n debug.$KNOB 2>/dev/null) ($(date '+%T'))"; sync
}
case ${2:-} in complete) KNOB=nvaccel_iop_vsync;; staged) KNOB=phxfb_vbl_staged;; esac
# pacing sweep: <handler: 0 none, 1 the display pipe's, 2 IOFramebuffer's> <microseconds late>; off first, so that no tick
# sees the new handler with the old delay
vbl_delay() {
    SWEEP_SET=1
    sudo -n sysctl -w debug.phxfb_vbl_delay_who=0 >/dev/null 2>&1 && sudo -n sysctl -w debug.phxfb_vbl_delay_us="$2" >/dev/null 2>&1 &&
        sudo -n sysctl -w debug.phxfb_vbl_delay_who="$1" >/dev/null 2>&1 || say "!! could not set the VBL delay ($1, $2)"
    sleep 1
    say "== VBL handler late: $(sysctl -n debug.phxfb_vbl_delay_who 2>/dev/null) (0 none, 1 display pipe, 2 IOFramebuffer) by $(sysctl -n debug.phxfb_vbl_delay_us 2>/dev/null) us ($(date '+%T'))"; sync
}
# pacing phase: WindowServer's own lines in the unified log over the last <seconds>, saved as ws-log-<name>.log with the
# other logs (the query is killed after 40 s: a long one looked like a hang, 2026-10-27)
ws_log() {
    local p w
    log show --last "${2}s" --info --debug --style compact --predicate 'process == "WindowServer"' > "$T/ws-log-$1.raw" 2>/dev/null & p=$!
    ( sleep 40; kill $p ) >/dev/null 2>&1 & w=$!
    wait $p 2>/dev/null; kill $w 2>/dev/null
    tail -2500 "$T/ws-log-$1.raw" > "$T/ws-log-$1.log" 2>/dev/null; rm -f "$T/ws-log-$1.raw"
    say "   WindowServer's log over those ${2} s: $(wc -l < "$T/ws-log-$1.log" | tr -d ' ') lines kept (ws-log-$1.log)"
}
if [ "$MODE" = pacing ] && [ "${2:-}" = phase ]; then
    [ -x "$ANIM" ] || { say "STOP: no fpsanim"; exit 1; }
    "$ANIM" 0 vsync 1 2>&1 | grep -q 'link: callback' || { say "STOP: this fpsanim takes no delay (round 95's is needed), or there is no display link"; exit 1; }
    PACING=1; PACE_DIPS=99; PACE_REF=1
    say "== composite marks: $(sysctl -n debug.phx_surfmark 2>/dev/null || echo '?'); completion on the tick: $(sysctl -n debug.nvaccel_iop_vsync 2>/dev/null || echo '?'); VBL handler late: $(sysctl -n debug.phxfb_vbl_delay_who 2>/dev/null || echo -)"
    for d in 0 1 2 3 4 5 6 7; do
        scene_reset; measure "ph$d" 6 0 "'$ANIM' 8 vsync $d"
        [ "$d" = 0 ] && ws_log vsync 9
    done
    scene_reset; drag_scene ph-drag 0
    ws_log drag 10
elif [ "$MODE" = pacing ] && [ "${2:-}" = sweep ]; then
    [ -x "$ANIM" ] || { say "STOP: no fpsanim"; exit 1; }
    sysctl -n debug.phxfb_vbl_delay_who >/dev/null 2>&1 || { say "STOP: this PhxAccel has no debug.phxfb_vbl_delay_who (round 94's is needed: go.sh installs it, then reboot)"; exit 1; }
    "$ANIM" 0 vsync 2>&1 | grep -q 'by vsync' || { say "STOP: this fpsanim has no vsync mode (or no display link)"; exit 1; }
    PACING=1; PACE_DIPS=99; PACE_REF=1
    say "== composite marks: $(sysctl -n debug.phx_surfmark 2>/dev/null || echo '?'); completion on the tick: $(sysctl -n debug.nvaccel_iop_vsync 2>/dev/null || echo '?')"
    for c in "0 0" "1 2000" "2 2000" "1 4000" "2 4000" "1 6000" "2 6000" "0 0"; do
        w=${c% *}; u=${c#* }
        vbl_delay "$w" "$u"
        scene_reset; measure "d$w-$u-vsync" 8 0 "'$ANIM' 10 vsync"
        scene_reset; measure "d$w-$u-missioncontrol" 8 0 "for i in 1 2; do open -a 'Mission Control'; sleep 2; open -a 'Mission Control'; sleep 1.8; done"
    done
    vbl_delay 0 0
elif [ "$MODE" = pacing ] && [ -n "$KNOB" ]; then
    [ -x "$ANIM" ] || { say "STOP: no fpsanim"; exit 1; }
    KNOB_BOOT=$(sysctl -n "debug.$KNOB" 2>/dev/null)
    [ -n "$KNOB_BOOT" ] || { say "STOP: no debug.$KNOB on this system"; exit 1; }
    "$ANIM" 0 vsync 2>&1 | grep -q 'by vsync' || { say "STOP: this fpsanim has no vsync mode (or no display link)"; exit 1; }
    PACING=1; PACE_DIPS=99; PACE_REF=1   # the ticks and fpsanim's line in each pass; no profiles: they would disturb the comparison
    say "== composite marks: $(sysctl -n debug.phx_surfmark 2>/dev/null || echo '?'); debug.$KNOB at the start: $KNOB_BOOT; comparing 1 and 0"
    for r in 1 2; do
        for v in 1 0; do
            knob $v
            scene_reset; measure "k$v-$r-vsync" 8 0 "'$ANIM' 10 vsync"
            scene_reset; measure "k$v-$r-timer" 8 0 "'$ANIM' 10 timer"
            scene_reset; measure "k$v-$r-missioncontrol" 8 0 "for i in 1 2; do open -a 'Mission Control'; sleep 2; open -a 'Mission Control'; sleep 1.8; done"
            scene_reset; drag_scene "k$v-$r-drag" 0
        done
    done
    knob "$KNOB_BOOT"
elif [ "$MODE" = pacing ]; then
    [ -x "$ANIM" ] || { say "STOP: no fpsanim"; exit 1; }
    PACING=1
    say "== composite marks at the start of this test: $(sysctl -n debug.phx_surfmark 2>/dev/null || echo '?')"
    # an fpsanim from before round 92 ignores the word and runs its timer: said, so that its passes are not read as vsync
    "$ANIM" 0 vsync 2>&1 | grep -q 'by vsync' || say "!! this fpsanim has no vsync mode (or no display link): the vsync passes below are timer passes"
    # two display-link passes to each timer pass: the timer's dips are known (round 91), the display link's are the question
    for i in $(seq 1 4); do
        scene_reset; measure "pace-t$i" 8 0 "'$ANIM' 10 timer"
        scene_reset; measure "pace-v$((i * 2 - 1))" 8 0 "'$ANIM' 10 vsync"
        scene_reset; measure "pace-v$((i * 2))" 8 0 "'$ANIM' 10 vsync"
    done
    scene_reset; measure pace-long-v 30 0 "'$ANIM' 32 vsync"
    scene_reset; measure pace-long-t 30 0 "'$ANIM' 32 timer"
elif [ "$MODE" = ab ]; then
    AB_CYCLES=2; AB_WHAT=${2:-marks}
    MARKS_BOOT=$(sysctl -n debug.phx_surfmark 2>/dev/null); say "== composite marks at the start of this test: ${MARKS_BOOT:-?}; comparing: $AB_WHAT"
    ab_set 0; scenes warm- 0 $AB_CYCLES
    # a scenario that cannot run is a test that cannot compare: said now, not after 8 minutes (round 85's minimize)
    if grep -q "the scenario's command failed" "$LOG"; then say "STOP: a scenario's command failed in the warm-up (above): the comparison would not mean anything"; exit 1; fi
    for r in 1 2; do
        ab_set 0; scenes "off$r-" 0 $AB_CYCLES
        ab_set 1; scenes "on$r-" 0 $AB_CYCLES
    done
    ab_set 0; scenes prof-off- 1 $AB_CYCLES "missioncontrol launchpad-folder minimize drag"
    ab_set 1; scenes prof-on- 1 $AB_CYCLES "missioncontrol launchpad-folder minimize drag"
    scene_reset; shots on
    ab_set 0; scene_reset; shots off
    if [ "$AB_WHAT" = masks ]; then ab_set 1; else marks "${MARKS_BOOT:-0}"; fi
else
    measure idle 8 0 ""
    scenes "" 1 3
    # F1c (PhxBringup 51): 10 s of exact mode - every gfx submission waited for and a GPU VM fault pinned to it, with the
    # VMID / idle tallies and the faulting submission's IBs beside a clean one. WindowServer is slower meanwhile: this is a
    # diagnostic, its numbers are not a measurement.
    if sysctl -n debug.phxvm_fault_sync >/dev/null 2>&1 && sudo -n sysctl -w debug.phxvm_fault_sync=12 >/dev/null 2>&1; then
        if [ -x "$ANIM" ]; then measure f1-exact 10 0 "'$ANIM' 10"; else measure f1-exact 10 0 ""; fi
        sudo -n sysctl -w debug.phxvm_fault_sync=0 >/dev/null 2>&1
    fi
    if [ -x /usr/local/bin/vplay ] && [ "$MODE" != quick ]; then
        [ -f "$VID/h264_1080_aac.mp4" ] && measure vplay-1080p 10 0 "/usr/local/bin/vplay '$VID/h264_1080_aac.mp4' -autoexit -t 9 -x 1600"
        [ -f "$VID/hevc_2160.mp4" ] && measure vplay-4k 10 1 "/usr/local/bin/vplay '$VID/hevc_2160.mp4' -autoexit -t 9 -x 1600"
    else say "   (no /usr/local/bin/vplay: the video scenarios are skipped)"; fi
fi
scene_down
say "   Finder windows open after the scene: $(osascript -e 'tell application "Finder" to count windows' 2>/dev/null)"

if [ "$MODE" = full ] && ! { : > /dev/tty; } 2>/dev/null; then
    say "== your part skipped: no terminal to read Enter from (run it from Terminal: bash gpu/ws_perf.sh)"
elif [ "$MODE" = full ]; then
    say "== your part: three phases of 30 s, each started with Enter (a sound at the start and at the end)"
    phase() {   # phase <tag> <instruction>
        echo; echo ">> $2"; printf '   press Enter when ready... ' > /dev/tty; read -r _ < /dev/tty
        for i in 3 2 1; do printf '\r   %d ' $i > /dev/tty; beep Tink; sleep 1; done; printf '\r   GO (30 s)\n' > /dev/tty; beep Glass
        measure "$1" 30 2 ""
        beep Hero; say "   (phase over)"
    }
    phase drag-windows "Drag windows around: big ones, several, fast and slow, across the whole screen"
    phase launchpad-folders "Launchpad: open and close folders, swipe between pages; Mission Control in and out; switch Spaces"
    phase free "Whatever feels slow to you: scroll in Safari or Finder, resize windows, minimize them to the Dock..."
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
# round 83: what the plugin did per frame in each scenario, from its statsnow totals at the scenario's start and end
if [ -f "$PLOG" ] && [ -s "$T/frames.txt" ]; then
    say "== the plugin in WindowServer per frame, by scenario (statsnow; none: a plugin before round 83)"
    SN=$(tail -c +$(( PLOG0 + 1 )) "$PLOG" 2>/dev/null | grep -a "^pid ${WS:-x} NVMTL: statsnow ")
    while read -r tag fr; do
        a=$(echo "$SN" | grep -a " statsnow s-$tag " | tail -1); b=$(echo "$SN" | grep -a " statsnow e-$tag " | tail -1)
        if [ -n "$a" ] && [ -n "$b" ] && [ "${fr:-0}" -gt 0 ]; then
            awk -v a="$a" -v b="$b" -v fr="$fr" -v tag="$tag" 'BEGIN {
                n = split(a, x, " "); for (i = 1; i < n; i++) A[x[i]] = x[i + 1]
                n = split(b, y, " "); for (i = 1; i < n; i++) B[y[i]] = y[i + 1]
                d = "tex tex_ms dset submits gpu_ms fwm_ms fwo_ms xlate_ms rpipe cwait_ms syncin_kb dbind dbind_ms dssame dstable dsfirst dswider dstex dsbuf dspage dsnewv dswr dscp dscb dscbp dsany"; n = split(d, k, " ")
                for (i = 1; i <= n; i++) D[k[i]] = (B[k[i]] - A[k[i]]) / fr
                printf "   %-24s %4d frames | per frame: main thread waits %.2f ms, textures %.2f (%.2f ms), descriptor sets %.1f, submits %.2f, GPU %.2f ms, fence waits main %.2f ms other %.2f ms | translator %.1f ms, pipelines %.2f, syncin %.0f KB\n",
                       tag, fr, D["cwait_ms"], D["tex"], D["tex_ms"], D["dset"], D["submits"], D["gpu_ms"], D["fwm_ms"], D["fwo_ms"], D["xlate_ms"], D["rpipe"], D["syncin_kb"]
                # round 89, W6: the binds of a draw and their time, sets taken again, why new ones were made, what they write, what
                # a cache keyed without buffer offsets would have found (nvmtl_dset_probe.h)
                if (D["dbind"] > 0) printf "   %-24s binds %.1f (%.2f ms) | sets taken again %.1f (table moved %.1f) | new %.1f, vertex %.1f: first %.1f, more bindings %.1f, texture/sampler %.1f, buffer binding %.1f, table page %.1f | writes %.1f copies %.1f | would be found: this command buffer, same page %.1f, any page %.1f; any command buffer %.1f\n",
                       "", D["dbind"], D["dbind_ms"], D["dssame"] + D["dstable"], D["dstable"], D["dset"], D["dsnewv"], D["dsfirst"], D["dswider"], D["dstex"], D["dsbuf"], D["dspage"], D["dswr"], D["dscp"], D["dscbp"], D["dscb"], D["dsany"] }' | tee -a "$LOG"
        else say "   $(printf '%-24s' "$tag") no statsnow lines"; fi
    done < "$T/frames.txt"
fi
say "== read-only host imports so far (PhxBringup 45+): $(sysctl -n debug.phxhost_ro_imports 2>/dev/null || echo '?')"
say "== GC hub protection faults (PhxBringup 48+, status 0 = none since boot): $(sysctl -n debug.phxvm_fault 2>/dev/null || echo '? (PhxBringup before 48)')"
# PhxBringup 49+ (F1): every fault with what led to it; the first fault's queue snapshot (binary, for the Linux decoder)
if sysctl -n debug.phxvm_faults > "$T/gpu-faults.log" 2>/dev/null; then
    say "   $(head -1 "$T/gpu-faults.log") (all of it: gpu-faults.log)"
    grep -E '^#[0-9]+ ' "$T/gpu-faults.log" | tail -4 | cut -c1-200 | sed 's/^/   /' | tee -a "$LOG"
    sysctl -b debug.phxvm_fault_dump > "$T/gpu-fault-dump.bin" 2>/dev/null
    sysctl -b debug.phxvm_fault_ibs > "$T/gpu-fault-ibs.bin" 2>/dev/null || rm -f "$T/gpu-fault-ibs.bin"   # PhxBringup 50+
    sed -n '/^exact mode/,/^#/p' "$T/gpu-faults.log" | grep -v '^#' | head -14 | sed 's/^/   /' | tee -a "$LOG"
fi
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
# rounds 81-82: the plugin's texture recycle (off unless NVMTL_TEX_RECYCLE=1 since 82) and sampler cache in WindowServer,
# their latest counts
for w in "texture recycle" "sampler cache"; do
    grep -a "^pid ${WS:-x} NVMTL: $w:" "$PLOG" 2>/dev/null | tail -1 | sed 's/^pid [0-9]* NVMTL: /   /' | tee -a "$LOG"
done
PCF=$(grep -a "^pid ${WS:-x} NVMTL: pcache: ON - " "$PLOG" 2>/dev/null | tail -1 | sed -n 's/.*pcache: ON - \(.*\), [0-9]* KB loaded.*/\1/p')
[ -n "$PCF" ] && say "   the file now: $(sudo stat -f '%z bytes, written %Sm' "$PCF" 2>/dev/null || echo 'not written yet')"
say "== summary (fps, WindowServer CPU %, display pipe ms per frame, gaps 1/2/3/4+)"
column -t "$T/summary.log" 2>/dev/null | sed 's/^/   /' | tee -a "$LOG" || cat "$T/summary.log" | tee -a "$LOG"
pgrep -x WindowServer >/dev/null && say "WindowServer still runs" || say "WindowServer GONE"
say "== done $(date '+%T')"
