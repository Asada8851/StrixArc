#!/bin/bash
# ws_perf_bench.sh: tools/phxctl/ws_perf.sh on Linux. Stand-ins: sysctl counters that grow with time like PhxAccel's at
# 120 Hz (frames, refresh ticks, SDMA copies of 2.8 ms), ioreg, sudo, sample (writes a profile), open/afplay (logged),
# system_profiler, and a process standing in for WindowServer. The manual part runs without a terminal here, so it is
# expected to be skipped with its message; `auto` runs the automatic part alone. FAKE_FAST=1 makes the script's sleeps 20
# times shorter (the comparison mode's 7 minutes), which only the checks of its order and tags can use.
#   tools/bench/ws_perf_bench.sh [work dir]      ~15 min. WS_BENCH_ONLY=ab: only the comparison mode's checks (~1 min);
#   WS_BENCH_ONLY=tail: only the full mode's wait, the manual part and quick (~6 min); main: only the first run's checks (~2 min)
# The script runs under bash 3.2.57, the Mac's, when ~/opt/nullarc-cross/bash-3.2 has one: rounds 84-86 fell over things Linux's
# bash takes (a case inside $(), an empty "${a[@]}" under set -u, which ended the script before the logs were saved).
set -u
R=$(cd "$(dirname "$0")/../.." && pwd)
B=${1:-$R/build/tests/ws_perf}
rm -rf /tmp/wsperf.*   # a run that an earlier bench cut short with timeout leaves its folder
rm -rf "$B"; mkdir -p "$B/fake" "$B/home/gpu/metal" "$B/stick/nullarc/gpu" "$B/stick/nullarc/video"
fails=0
check() { if eval "$2"; then echo "PASS: $1"; else echo "FAIL: $1"; fails=$((fails+1)); fi; }
REALSLEEP=$(command -v sleep)
sleep 1000 & WSPID=$!
T0=$(date +%s%N)
cd "$B/fake"
cat > sysctl <<EOF
#!/bin/bash
ms=\$(( (\$(date +%s%N) - $T0) / 1000000 ))
[ "\$1" = -w ] && { echo "sysctl -w \$2" >> $B/actions.log; [ "\$2" = debug.phxvm_fault_hunt=1 ] && { [ -n "\${FAKE_HUNT_FAIL:-}" ] && { echo "sysctl: debug.phxvm_fault_hunt: Operation not permitted" >&2; exit 1; }; touch $B/hunted; }; exit 0; }
case "\$2" in
  debug.phx_surfmark) [ -n "\${FAKE_NO52:-}" ] && exit 1; echo 0;;
  debug.phxvm_fault_sync) [ -n "\${FAKE_NO51:-}" ] && exit 1; echo 0;;
  debug.phxvm_fault_hunt) [ -e $B/hunted ] || { echo 'no hunt run since boot'; exit 0; }; printf 'hunt: page 0x12b0a5788 (va 0x12b0a5788000) in the carve-out 0x0..0xe0000000 (TMR known): 3584 MiB scanned (3584 MiB cached) in 2100 ms\nhits: 1 (as an address 1, in 256-byte units 0, as a page number 0)\nnear (an address in the same 16 MiB), by 256 MiB of the carve-out:\nhit 0x002575100 address | 0 0 [88000 12b0a57] 0 0 0 0\n';;
  debug.nvaccel_iop_ok|debug.phxscanout_copies|debug.nvaccel_iop_gpu_copies|debug.nvaccel_iop_gap1) echo \$(( ms * 120 / 1000 ));;
  debug.phxfb_vbl_n) echo \$(( ms * 124 / 1000 ));;
  debug.phxscanout_us_sum) echo \$(( ms * 120 / 1000 * 2800 ));;
  debug.phxscanout_gpuwait_us) echo \$(( ms * 120 / 1000 * 10 ));;
  debug.phxscanout_lock_us|debug.phxscanout_map_us|debug.phxscanout_verify_us) [ -n "\${FAKE_NO53:-}" ] && exit 1; echo \$(( ms * 120 / 1000 * 20 ));;
  debug.phxscanout_flipwait_us) [ -n "\${FAKE_NO53:-}" ] && exit 1; echo \$(( ms * 120 / 1000 * 1900 ));;
  debug.phxscanout_flipwaits) [ -n "\${FAKE_NO53:-}" ] && exit 1; echo \$(( ms * 100 / 1000 ));;
  debug.phxscanout_sdma_us) [ -n "\${FAKE_NO53:-}" ] && exit 1; echo \$(( ms * 120 / 1000 * 600 ));;
  debug.phxscanout_vpos) [ -n "\${FAKE_NO53:-}" ] && exit 1; echo "lines 1982 blank 1922..2 | \$(( ms / 10 )) 0 0 0 0 0 0 0 0 0 0 0 0 0 0 7 | 0 \$(( ms / 20 )) 0 0 0 0 0 0 0 0 0 0 0 0 0 0 | 0 0 \$(( ms / 10 )) 0 0 0 0 0 0 0 0 0 0 0 0 0";;
  debug.nvaccel_iop_phase_us_sum) echo \$(( ms * 120 / 1000 * 1600 ));;
  debug.nvaccel_iop_copy_us_max) echo 7444;;
  debug.nvaccel_iop_vsync|debug.nvaccel_iop_gpucopy) echo 1;;
  debug.phxfb_vbl_delay_who|debug.phxfb_vbl_delay_us) [ -n "\${FAKE_NO94:-}" ] && exit 1; echo 0;;
  debug.phxscanout_state) echo on;;
  debug.phxvm_faults) printf 'GPU VM faults since boot: 2 (status now 0x00000000); the last 2 below\nexact mode (debug.phxvm_fault_sync): 900 gfx submissions waited for, 210 with a fault, 0 not done in 20 ms\n  VMID  VMID-changed  queue-idle  submissions  faulted\n     8            no         yes          700      200\n#1 +12.000001 s at submit: status 0x00000d33 = CPG (cid 6) read VMID 0\n#2 +40.000002 s at wait: status 0x00000d33 = CPG (cid 6) read VMID 0\n';;
  debug.phxvm_fault_dump) printf 'F1DP-fake';;
  kern.boottime) [ -n "\${FAKE_BOOT_AGO:-}" ] && echo "{ sec = \$(( \$(date +%s) - FAKE_BOOT_AGO )), usec = 0 } Sat Nov  1 12:00:00 2026";;
  *) echo 0;;
esac
EOF
cat > ioreg <<'EOF'
#!/bin/bash
case "$*" in *PhxAMDFB*) echo '+-o PhxAMDFB  <class PhxAMDFB>'; echo '  "PhxFBRefreshMilliHz" = 120000';;
  *PhxBringup*) echo '  "phx-build" = 44'; echo '  "phx-vcn" = 1';; esac
EOF
cat > sudo <<EOF
#!/bin/bash
while [ "\${1:-}" = -n ] || [ "\${1:-}" = -v ]; do [ "\$1" = -v ] && exit 0; shift; done
[ \$# = 0 ] && exit 0
case "\$1" in sample) f=""; while [ \$# -gt 0 ]; do [ "\$1" = -file ] && f=\$2; shift; done
  printf 'Analysis of sampling WindowServer\nSort by top of stack, same collapsed (when >= 5):\n        mach_msg2_trap  (in libsystem_kernel.dylib)        900\n        CA::Render::Updater::prepare_layer  (in QuartzCore)        40\n        nvmtl_vk_submit_wait_at  (in NVMTLDriver)        25\nBinary Images:\n' > "\$f"; exit 0;;
  true) exit 0;; esac
"\$@"
EOF
printf '#!/bin/bash\necho "open $*" >> %s/actions.log\n' "$B" > open
# osascript: logged; Finder's window minimized while uiauto's Cmd-M state file is there, "reopen" brings it back
printf '#!/bin/bash\necho "osascript $*" >> %s/actions.log\n[ -n "${FAKE_OSA_FAIL:-}" ] && { echo "execution error: Not authorized to send Apple events to Finder. (-1743)" >&2; exit 1; }\n[ -n "${FAKE_SCENE_LOST:-}" ] && case "$*" in *"whose id is 103"*) exit 1;; esac\n[ -n "${FAKE_MINI_FAIL:-}" ] && case "$*" in *"whose id is 104"*) echo "execution error: no such window" >&2; exit 1;; esac\ncase "$*" in *"close (every window"*) echo "execution error: Finder got an error: Handler can not handle objects of this class. (-10010)" >&2; exit 1;; *"to count windows"*) echo 2;; esac\ncase "$*" in *AXMinimized*) [ -e %s/minimized ] && echo "false, true" || echo "false, false";; *reopen*) rm -f %s/minimized;;\n  *"get name of every process"*) [ -n "${FAKE_NOTHING_TO_HIDE:-}" ] && echo "Finder, Terminal, Dock" || echo "Finder, Terminal, Safari, Dock, Mail";; *"get id of w"*) echo $((100 + $(grep -c "get id of w" %s/actions.log)));; *"count (windows"*) echo "4, 1, 0";;\n  *"get bounds of w"*) echo "1400, 650, 2500, 1400";; *"get bounds of (first window"*) [ -n "${FAKE_DRAG_STUCK:-}" ] && echo "1400, 650, 2500, 1400" || echo "1440, 680, 2540, 1430";; esac; exit 0\n' "$B" "$B" "$B" "$B" > osascript
printf '#!/bin/bash\necho "afplay $*" >> %s/actions.log\n' "$B" > afplay
printf '#!/bin/bash\necho "screencapture $*" >> %s/actions.log\nfor f; do :; done; echo jpg > "$f"\n' "$B" > screencapture
printf '#!/bin/bash\necho "sips $*" >> %s/actions.log\n' "$B" > sips
printf '#!/bin/bash\necho "log $*" >> %s/actions.log\necho "2026-11-10 20:00:00.000 Df WindowServer[156:a1] [com.apple.SkyLight:default] a line"\n' "$B" > log
printf '#!/bin/bash\necho "      Resolution: 3072 x 1920"\n' > system_profiler
printf '#!/bin/bash\necho 15.8.1\n' > sw_vers
printf '#!/bin/bash\ncase "$*" in *WindowServer*|*Dock*) echo %s; exit 0;; *Terminal*) exit 0;; esac; exit 1\n' "$WSPID" > pgrep
printf '#!/bin/bash\n[ -n "${FAKE_FAST:-}" ] && exec %s "$(awk -v s="$1" '"'"'BEGIN { print s / 20 }'"'"')"\nexec %s "$1"\n' "$REALSLEEP" "$REALSLEEP" > sleep
chmod +x ./*
B32=${WS_BENCH_BASH:-$HOME/opt/nullarc-cross/bash-3.2/bin/bash}
if [ -x "$B32" ]; then ln -sf "$B32" bash; echo "## under $("$B32" --version | head -1)"; else echo "## NOT under the Mac's bash 3.2: no $B32"; fi
printf '#!/bin/bash\n[ -n "${FAKE_OLD_ANIM:-}" ] && { echo "fpsanim: 1200 moves in $1 s (120.0/s); AppKit says the screen runs at 120 fps"; sleep "$1"; exit 0; }\nlink=""; [ "${2:-}" = vsync ] && [ -z "${FAKE_R92_ANIM:-}" ] && link=" +${3:-0}.0 ms; link: callback 0.40 ms after its vsync, 7.93 ms before its target, period 8.333 ms"\necho "fpsanim: 1200 moves in $1 s (120.0/s) by ${2:-timer}$link, 0 late, longest gap 8.4 ms; AppKit says the screen runs at 120 fps"; sleep "$1"\n' > "$B/home/gpu/metal/fpsanim"; chmod +x "$B/home/gpu/metal/fpsanim"
cp "$R/tools/phxctl/ws_perf.sh" "$B/stick/nullarc/gpu/"
# uiauto's stand-in: events allowed unless FAKE_UI_DENY, the pointer at 640,400, clicks and keys logged
printf '#!/bin/bash\ncase "$1" in check) [ -n "${FAKE_UI_DENY:-}" ] && { echo "uiauto: NOT allowed"; exit 1; }; echo "uiauto: events allowed";;\n  pos) echo "640 400";; *) echo "uiauto $*" >> %s/actions.log; [ "$*" = "key 46 cmd" ] && touch %s/minimized;; esac\n' "$B" "$B" > "$B/stick/nullarc/gpu/uiauto"
mkdir -p "$B/home/gpu"; echo "640 400" > "$B/home/gpu/launchpad_folder.pos"
gcc -std=gnu11 -w -I"$R/tools/bench/include" -I"$R/src/phxbringup" -I"$R/src/amd" "$R/tools/hostimport_probe/hostimport_probe.c" \
    "$R/tools/bench/phxmock.c" -o "$B/stick/nullarc/gpu/hostimport_probe"
# WindowServer's plugin log (/tmp/nvmtl.log on the Mac): a stand-in that an instrumented plugin keeps writing to
PL=$B/nvmtl.log; mkdir -p "$B/mesacache/mesa_shader_cache/ab"; echo x > "$B/mesacache/mesa_shader_cache/ab/1"; echo y > "$B/mesacache/mesa_shader_cache/ab/2"
echo "pid $WSPID NVMTL: vk: WindowServer has no writable HOME (unset) - Mesa shader disk cache at $B/mesacache (uid 88 euid 88 gid 88 egid 88)" > "$PL"
echo "pid $WSPID NVMTL: pcache: ON - $B/mesacache/nvmtl-pcache-WindowServer.bin, 812 KB loaded" >> "$PL"
echo "pid $WSPID NVMTL: lowering cache: on disk (plugin 1662808.1793000000)" >> "$PL"
echo "pid $WSPID NVMTL: WindowServer frame completion: the swap waits in NVAccel (no composite wait here)" >> "$PL"
echo "pid $WSPID NVMTL: texture recycle: 64 new, 0 recycled, 0 parked, 0 aged out, 0 evicted, 0 drained" >> "$PL"
echo "pid $WSPID NVMTL: texture recycle: 40 new, 984 recycled, 1000 parked, 2 aged out, 0 evicted, 0 drained" >> "$PL"
echo "pid $WSPID NVMTL: sampler cache: 512 hits, 6 distinct" >> "$PL"
# the plugin's statsnow answers (round 83): a line with growing totals for each new tag ws_perf writes
SREQ=$B/stats-request; : > "$SREQ"
( last=""; n=0; while sleep 0.02; do t=$(cat "$SREQ" 2>/dev/null); case $t in *" all"*) echo "$t" >> "$B/all-tags.log";; esac; t=${t%% *}; [ -z "$t" ] || [ "$t" = "$last" ] && continue; last=$t; n=$((n + 1))
    echo "pid $WSPID NVMTL: statsnow $t submits $((n * 100)) gpu $n gpu_ms $((n * 50)).0 fwm $n fwm_ms $((n * 10)).0 fwo 0 fwo_ms 0.0 tex $((n * 30)) tex_ms $((n * 6)).0 dset $((n * 400)) stex 0 stex_ms 0.0 rpipe 0 rpipe_ms 0.0 xlate 0 xlate_ms 0.0 lowmiss 0 syncin_kb 0 cwait $n cwait_ms $((n * 7)).0 dbind $((n * 200)) dbind_ms $((n * 40)).0 dssame $((n * 10)) dstable $((n * 20)) dsfirst $((n * 2)) dswider $((n * 3)) dstex $((n * 300)) dsbuf $((n * 4)) dspage $((n * 91)) dsnewv $((n * 100)) dswr $((n * 900)) dscp $((n * 50)) dscb $((n * 150)) dscbp $((n * 100)) dsany $((n * 250))" >> "$PL"; done ) & SNPID=$!
( while sleep 2; do echo "pid 156 NVMTL: stats10 $(date +%T) 10.0s | fc req 3 1ms: memo 3 disk 0 0ms miss 0 0ms bypass 0 | syncin 120 2400KB | gpu 1200 busy 3100ms (31%) max 9.2ms over8ms 4 | queue avg 0.40ms max 6.1ms | seen after avg 0.20ms | fence waits main 3 5ms other 900 2400ms" >> "$PL"; done ) & STATSPID=$!
# nullarc_logs' stand-in: the files into a folder of their own, its path on the last line as the real one prints it
printf '#!/bin/bash\nd=%s/saved/$(date +%%s%%N)-$1; shift; mkdir -p "$d"; for f; do [ -f "$f" ] && cp "$f" "$d/"; done\necho "logs: $d"\n' "$B" > "$B/stick/nullarc/gpu/nullarc_logs.sh"
cd "$R"
# Round 84: W4's comparison within one boot, nothing by hand
ab_checks() {
    : > "$B/actions.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" ab < /dev/null > "$B/outab.txt" 2>&1
    grep -E '^== composite marks|^-- (on1|prof-on)-' "$B/outab.txt" | cut -c1-110 | head -14
    check "ab: marks off for the warm-up, off/on/off/on, off/on with profiles, on then off for the screenshots, as at boot at the end and on the way out" "[ \"\$(sed -n 's/^sysctl -w debug.phx_surfmark=//p' $B/actions.log | tr -d '\n')\" = 0010101000 ]"
    check "ab: 5 passes of 6 scenarios with short cycles, 2 of 4 with profiles" "[ \$(grep -c '^-- ' $B/outab.txt) = 38 ] && [ \$(grep -c '^-- on2-' $B/outab.txt) = 6 ] && [ \$(grep -c '^-- prof-on-' $B/outab.txt) = 4 ] && grep -q '^-- prof-on-minimize (9 s' $B/outab.txt && grep -q '^-- off1-missioncontrol (8 s' $B/outab.txt && grep -q '^-- on1-launchpad-folder (10 s' $B/outab.txt"
    check "ab: profiles only in the profile passes" "[ \$(grep -c 'profile: sample-ws-prof-' $B/outab.txt) = 8 ] && [ \$(grep -c 'profile: sample-ws-' $B/outab.txt) = 8 ]"
    check "ab: no exact mode, no manual part, no video, no idle" "! grep -qE '^-- (f1-exact|idle)|your part|vplay' $B/outab.txt"
    check "ab: the window dragged in each of the 7 passes from its top edge, and put back; it moved" "[ \$(grep -c 'uiauto drag 1950 660 500 250 9' $B/actions.log) = 7 ] && [ \$(grep -c 'uiauto drag 1950 660 500 250 4' $B/actions.log) = 2 ] && ! grep -q 'the drag left' $B/outab.txt"
    check "ab: scene_up and each of the 7 passes put the scene's windows in their places, in order, and each drag puts its window back" "[ \$(grep -c 'set bounds of w to {200, 150, 1300, 900}' $B/actions.log) = 10 ] && [ \$(grep -c 'set bounds of w to {1400, 650, 2500, 1400}' $B/actions.log) = 17 ] && ! grep -q 'the scene lost' $B/outab.txt"
    check "ab: minimize raises its own window before each Cmd-M; every close (7 of minimize, 3 of the scene) raises its window first" "[ \$(grep -c 'uiauto key 46 cmd' $B/actions.log) = 14 ] && [ \$(grep -c 'set index of w to 1' $B/actions.log) = 58 ] && [ \$(grep -c 'set index of w to 1 .*close window 1' $B/actions.log) = 10 ] && [ \$(grep -c 'close window 1' $B/actions.log) = 10 ] && ! grep -q 'scenario.s command failed' $B/outab.txt"
    check "ab: the scene once, undone once, Terminal back in front" "[ \$(grep -c '^== fixed scene' $B/outab.txt) = 1 ] && [ \$(grep -c 'set visible of process \"Safari\" to true' $B/actions.log) = 1 ] && [ \$(grep -c 'Terminal\" to activate' $B/actions.log) = 1 ]"
    check "ab: the report says how many other Finder windows were open" "grep -q 'other Finder windows open before it: 2' $B/outab.txt"
    check "ab: the marks in each scenario, the report's wait per frame by tag" "grep -q 'composite marks 0, waits 0' $B/outab.txt && grep -qE '^   on2-drag +[0-9]+ frames \\| per frame: main thread waits [0-9.]+ ms, textures' $B/outab.txt && grep -q 'syncin 0 KB' $B/outab.txt"
    check "ab: 4 screenshots with the marks on, 4 off, saved with the logs" "L=\$(sed -n 's/^logs: //p' $B/outab.txt | tail -1); [ \$(ls \$L/shot-on-*.jpg | wc -l) = 4 ] && [ \$(ls \$L/shot-off-*.jpg | wc -l) = 4 ]"
    check "round 89: why the sets are new, per frame" "grep -qE '^ +binds [0-9.]+ \\([0-9.]+ ms\\) \\| sets taken again [0-9.]+ \\(table moved [0-9.]+\\) \\| new [0-9.]+, vertex [0-9.]+: first [0-9.]+, more bindings [0-9.]+, texture/sampler [0-9.]+, buffer binding [0-9.]+, table page [0-9.]+ \\| writes [0-9.]+ copies [0-9.]+ \\| would be found: this command buffer, same page [0-9.]+, any page [0-9.]+; any command buffer [0-9.]+' $B/outab.txt"
    check "ab: logs saved, done" "grep -q '^logs: ' $B/outab.txt && grep -q '^== done' $B/outab.txt"
    : > "$B/actions.log"
    FAKE_NO52=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" ab < /dev/null > "$B/outab2.txt" 2>&1
    check "ab with a PhxBringup before 52: stops and says what to do, nothing on the screen touched, no marks set" "grep -q 'STOP: this PhxBringup has no debug.phx_surfmark' $B/outab2.txt && ! grep -q '^-- ' $B/outab2.txt && ! grep -q 'make new Finder window' $B/actions.log && ! grep -q phx_surfmark= $B/actions.log"
    FAKE_FAST=1 FAKE_DRAG_STUCK=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" quick < /dev/null > "$B/outab3.txt" 2>&1
    : > "$B/actions.log"; : > "$B/all-tags.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" ab masks < /dev/null > "$B/outab7.txt" 2>&1
    check "ab masks: the same passes; the marks left alone; off passes ask for every binding, on passes do not; the switch off at the end" "[ \$(grep -c '^-- ' $B/outab7.txt) = 38 ] && ! grep -q 'phx_surfmark=' $B/actions.log && [ \$(grep -c '^== descriptor masks off' $B/outab7.txt) = 5 ] && [ \$(grep -c '^== descriptor masks ON' $B/outab7.txt) = 4 ] && grep -q 's-off1-drag all' $B/all-tags.log && ! grep -q 'on1-' $B/all-tags.log && ! grep -q all $SREQ && grep -q 'comparing: masks' $B/outab7.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing < /dev/null > "$B/outab8.txt" 2>&1
    L8=$(sed -n 's/^logs: //p' "$B/outab8.txt" | tail -1)
    check "pacing: 4 timer and 8 vsync runs and half a minute of each, the scene set before each, no toggles, Finder windows back; profiles of at most 4 dips, saved" "[ \$(grep -c '^-- pace-t[0-9]* (8 s' $B/outab8.txt) = 4 ] && [ \$(grep -c '^-- pace-v[0-9]* (8 s' $B/outab8.txt) = 8 ] && grep -q '^-- pace-long-v (30 s' $B/outab8.txt && grep -q '^-- pace-long-t (30 s' $B/outab8.txt && [ \$(grep -c 'set bounds of w to {200, 150, 1300, 900}' $B/actions.log) = 15 ] && ! grep -q 'phx_surfmark=' $B/actions.log && [ \$(grep -c 'profiling a dip' $B/outab8.txt) = 4 ] && [ \$(ls $L8/sample-ws-dip-*.log | wc -l) = 4 ] && grep -q 'frames held for their tick [0-9]* (late [0-9]*), ticks late by' $B/outab8.txt && grep -q '^== done' $B/outab8.txt"
    check "pacing: each pass says how fpsanim was paced, the ticks second by second, PhxBringup 53's parts of a copied frame and the panel's scan" "[ \$(grep -c '^   fpsanim: .* by vsync' $B/outab8.txt) = 9 ] && [ \$(grep -c '^   fpsanim: .* by timer' $B/outab8.txt) = 5 ] && ! grep -q 'has no vsync mode' $B/outab8.txt && [ \$(grep -c '^   VBL ticks second by second: [0-9]' $B/outab8.txt) = 14 ] && grep -q '^   copied frame, ms: before the lock 0.02, previous flip 1.90 ([0-9]* of [0-9]* frames waited), source 0.02, SDMA 0.60, check 0.02' $B/outab8.txt && grep -q '^   panel scan (lines 1982 blank 1922..2), frames by sixteenth' $B/outab8.txt && grep -qE '^      flip_landed   0 [1-9][0-9]* 0 0 0 0 0 0 0 0 0 0 0 0 0 0\$' $B/outab8.txt && grep -qE '^      called +[1-9][0-9]* 0 .* 0 0\$' $B/outab8.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 FAKE_NO53=1 FAKE_OLD_ANIM=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing < /dev/null > "$B/outab9.txt" 2>&1
    check "pacing with PhxBringup 52 and an fpsanim without modes: says the vsync passes are timer passes, no copy parts, runs to the end" "grep -q 'has no vsync mode' $B/outab9.txt && ! grep -q 'copied frame, ms' $B/outab9.txt && ! grep -q 'panel scan' $B/outab9.txt && [ \$(grep -c '^-- pace-' $B/outab9.txt) = 14 ] && grep -q '^== done' $B/outab9.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing complete < /dev/null > "$B/outab10.txt" 2>&1
    cp "$B/actions.log" "$B/actions10.log"
    check "pacing complete: the completion switch 1/0/1/0, then as the boot had it (and once more on the way out); 4 scenarios under each; no profiles; the window dragged and put back" "[ \"\$(sed -n 's/^sysctl -w debug.nvaccel_iop_vsync=//p' $B/actions10.log | tr -d '\n')\" = 101011 ] && [ \$(grep -c '^-- k[01]-[12]-\(vsync\|timer\|missioncontrol\|drag\) (8 s' $B/outab10.txt) = 16 ] && [ \$(grep -c '^   fpsanim: .* by vsync' $B/outab10.txt) = 4 ] && ! grep -q 'profiling a dip' $B/outab10.txt && ! grep -q 'phx_surfmark=' $B/actions10.log && [ \$(grep -c 'uiauto drag' $B/actions10.log) = 4 ] && ! grep -q 'the drag left' $B/outab10.txt && grep -q '^== done' $B/outab10.txt && grep -q '^logs: ' $B/outab10.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 FAKE_OLD_ANIM=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing complete < /dev/null > "$B/outab11.txt" 2>&1
    check "pacing complete with an fpsanim without modes: stops before touching the switch, logs saved" "grep -q 'STOP: this fpsanim has no vsync mode' $B/outab11.txt && ! grep -q 'nvaccel_iop_vsync=' $B/actions.log && grep -q '^logs: ' $B/outab11.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing sweep < /dev/null > "$B/outab12.txt" 2>&1
    cp "$B/actions.log" "$B/actions12.log"
    check "pacing sweep: none, each handler 2/4/6 ms late, none; the handler switched off before its delay changes; 2 scenarios under each; off at the end and on the way out" "[ \"\$(sed -n 's/^sysctl -w debug.phxfb_vbl_delay_//p' $B/actions12.log | tr '\n' ' ')\" = 'who=0 us=0 who=0 who=0 us=2000 who=1 who=0 us=2000 who=2 who=0 us=4000 who=1 who=0 us=4000 who=2 who=0 us=6000 who=1 who=0 us=6000 who=2 who=0 us=0 who=0 who=0 us=0 who=0 who=0 us=0 ' ] && [ \$(grep -c '^-- d[012]-[0-9]*-\(vsync\|missioncontrol\) (8 s' $B/outab12.txt) = 16 ] && [ \$(grep -c '^   fpsanim: .* by vsync' $B/outab12.txt) = 8 ] && ! grep -q 'profiling a dip' $B/outab12.txt && ! grep -q 'nvaccel_iop_vsync=' $B/actions12.log && grep -q '^== done' $B/outab12.txt && grep -q '^logs: ' $B/outab12.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 FAKE_NO94=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing sweep < /dev/null > "$B/outab13.txt" 2>&1
    check "pacing sweep with an earlier PhxAccel: stops and says what to do, nothing set" "grep -q 'STOP: this PhxAccel has no debug.phxfb_vbl_delay_who' $B/outab13.txt && ! grep -q 'phxfb_vbl_delay' $B/actions.log && grep -q '^logs: ' $B/outab13.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing phase < /dev/null > "$B/outab14.txt" 2>&1
    cp "$B/actions.log" "$B/actions14.log"; L14=$(sed -n 's/^logs: //p' "$B/outab14.txt" | tail -1)
    check "pacing phase: a pass for each delay 0..7 ms with fpsanim's link line, a drag, WindowServer's log after the first pass and the drag, saved; no switch touched" "[ \$(grep -c '^-- ph[0-7] (6 s' $B/outab14.txt) = 8 ] && grep -q '^   fpsanim: .* by vsync +5.0 ms; link: callback 0.40 ms after its vsync' $B/outab14.txt && grep -q '^-- ph-drag (8 s' $B/outab14.txt && [ \$(grep -c \"WindowServer's log over those\" $B/outab14.txt) = 2 ] && grep -q 'SkyLight' $L14/ws-log-vsync.log && grep -q 'SkyLight' $L14/ws-log-drag.log && [ \$(grep -c 'log show --last' $B/actions14.log) = 2 ] && ! grep -q 'sysctl -w debug.phxfb\|sysctl -w debug.nvaccel\|sysctl -w debug.phx_surfmark' $B/actions14.log && grep -q '^== done' $B/outab14.txt"
    FAKE_FAST=1 FAKE_R92_ANIM=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" pacing phase < /dev/null > "$B/outab15.txt" 2>&1
    check "pacing phase with round 92's fpsanim: stops and says so" "grep -q 'STOP: this fpsanim takes no delay' $B/outab15.txt && ! grep -q '^-- ph' $B/outab15.txt"
    FAKE_FAST=1 FAKE_NOTHING_TO_HIDE=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" quick < /dev/null > "$B/outab6.txt" 2>&1
    check "nothing to hide: said so, runs to the end, logs saved" "grep -q '^== fixed scene: hid nothing' $B/outab6.txt && grep -q '^== done' $B/outab6.txt && grep -q '^logs: ' $B/outab6.txt"
    check "a drag that moved nothing says so" "grep -A16 '^-- drag' $B/outab3.txt | grep -q 'the drag left the window at {1400, 650, 2500, 1400}'"
    : > "$B/actions.log"
    FAKE_FAST=1 FAKE_SCENE_LOST=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" quick < /dev/null > "$B/outab4.txt" 2>&1
    check "a scene that lost a window says so, and the drag is skipped with its reason" "grep -q '!! the scene lost Finder window 103' $B/outab4.txt && grep -q '^-- drag skipped: Finder did not say' $B/outab4.txt"
    : > "$B/actions.log"
    FAKE_FAST=1 FAKE_MINI_FAIL=1 WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" ab < /dev/null > "$B/outab5.txt" 2>&1
    check "ab: a scenario that fails in the warm-up stops the test; its window closed, no Cmd-M, the marks and the scene put back" "grep -q 'STOP: a scenario.s command failed in the warm-up' $B/outab5.txt && ! grep -q '^-- off1-' $B/outab5.txt && grep -q 'first window whose id is 104.*close window 1' $B/actions.log && ! grep -q 'uiauto key 46 cmd' $B/actions.log && grep -q 'sysctl -w debug.phx_surfmark=0' $B/actions.log && grep -q 'set visible of process \"Safari\" to true' $B/actions.log"
}
case ${WS_BENCH_ONLY:-} in tail|main) ;; *) ab_checks;; esac
if [ "${WS_BENCH_ONLY:-}" = ab ]; then
    kill $WSPID $STATSPID $SNPID 2>/dev/null
    echo "ws_perf_bench (ab only): $([ $fails = 0 ] && echo PASS || echo "FAILED ($fails)")"
    exit $fails
fi
if [ "${WS_BENCH_ONLY:-}" != tail ]; then
: > "$B/actions.log"
WS_STATS_REQ=$SREQ WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" < /dev/null > "$B/out.txt" 2>&1
grep -E '^--|^   (frames|display|Window|profile|gaps)|^==|^   [a-z-]+ +fps' "$B/out.txt" | head -60
L=$(sed -n 's/^logs: //p' "$B/out.txt" | tail -1)
check "8 automatic scenarios measured, F1c exact mode the last (the vplay ones skipped: no vplay here)" "[ \$(grep -c '^-- ' $B/out.txt) = 8 ] && grep -q '^-- f1-exact (10 s' $B/out.txt && grep -q 'no /usr/local/bin/vplay' $B/out.txt"
check "F1c: exact mode switched on for 12 s and off again, its tallies shown" "grep -q 'sysctl -w debug.phxvm_fault_sync=12' $B/actions.log && grep -q 'sysctl -w debug.phxvm_fault_sync=0' $B/actions.log && grep -q '^   exact mode (debug.phxvm_fault_sync): 900 gfx' $B/out.txt && grep -qE '^ +8 +no +yes +700 +200' $B/out.txt"
check "F1c: the hunt run after the logs were saved, written next to them with its start and end, result shown" "grep -q '^== F1c hunt: hits: 1 (as an address 1' $B/out.txt && grep -q '^== all done: the window may be closed' $B/out.txt && grep -q '^hunt started' '$L/gpu-fault-hunt.txt' && grep -q '^hit 0x002575100 address' '$L/gpu-fault-hunt.txt' && grep -q '^hunt ended' '$L/gpu-fault-hunt.txt'"
check "fps near 120, pipe 2.80 ms per frame" "grep -A1 '^-- idle' $B/out.txt | grep -qE 'frames: [0-9]+ = 1(1[5-9]|2[0-5])\.[0-9] fps' && grep -q 'SDMA copy+flip 2.80 ms/frame' $B/out.txt"
check "profiles taken where asked (fpsanim, missioncontrol, launchpad, launchpad-folder, minimize, drag)" "[ \$(grep -c 'profile: sample-ws-' $B/out.txt) = 6 ]"
check "Mission Control toggled 3 times; Launchpad 3 times plus 3 for the folder" "[ \$(grep -c \"open -a Mission Control\" $B/actions.log) = 6 ] && [ \$(grep -c 'open -a Launchpad' $B/actions.log) = 9 ]"
check "the folder: clicked at the calibrated point 3 times, Escape twice each" "[ \$(grep -c 'uiauto click 640 400' $B/actions.log) = 3 ] && [ \$(grep -c 'uiauto key 53' $B/actions.log) = 6 ]"
check "minimize: a Finder window, Cmd-M and Finder's reopen 3 times, closed" "[ \$(grep -c 'uiauto key 46 cmd' $B/actions.log) = 3 ] && [ \$(grep -c 'osascript.*reopen' $B/actions.log) = 3 ] && grep -q 'osascript.*make new Finder window' $B/actions.log && grep -q 'osascript.*close window 1' $B/actions.log"
check "Launchpad and minimize scenarios also profile the Dock" "[ \$(grep -c 'Dock profile: sample-dock-' $B/out.txt) = 3 ] && grep -q 'Dock profile: sample-dock-launchpad-folder.log' $B/out.txt"
check "GPU VM faults: the count and the faults shown, report and snapshot to the logs" "grep -q 'GPU VM faults since boot: 2' $B/out.txt && grep -q '#2 +40.000002 s at wait' $B/out.txt && [ -s '$L/gpu-faults.log' ] && [ -s '$L/gpu-fault-dump.bin' ]"
check "no terminal: the manual part skipped with its message, summary written, logs saved" "grep -q 'your part skipped' $B/out.txt && grep -q '== summary' $B/out.txt && case '$L' in *-wsperf) [ -s '$L/summary.log' ];; *) false;; esac"
check "probe ran first: 10 cases taken, the unaligned one refused" "[ \$(grep -c -- '-> taken' $B/out.txt) = 10 ] && grep -q '1 case(s) refused' $B/out.txt"
check "the plugin's stats10 lines collected from the run only" "grep -q '^== the plugin in WindowServer' $B/out.txt && [ \$(grep -c '   stats10' $B/out.txt) -ge 10 ]"
check "WindowServer's Mesa cache: the plugin's line found, its files counted" "grep -q \"Mesa shader cache: $B/mesacache (uid 88 euid 88\" $B/out.txt && grep -qE '^   2 files, [0-9]+ KB, of them written since boot: 2; in it: mesa_shader_cache' $B/out.txt"
check "the GPU view: one line per stats10, starting at the GPU fields" "grep -q '^== the GPU in WindowServer' $B/out.txt && grep -qE '^   [0-9:]{8} gpu 1200 busy 3100ms \(31%\) max 9.2ms over8ms 4 \| queue avg 0.40ms' $B/out.txt"
check "frame completion: the plugin's line shown" "grep -q '^== WindowServer frame completion: the swap waits in NVAccel' $B/out.txt"
check "round 83: the fixed scene - other apps hidden (not Terminal, Finder, Dock), 3 Finder windows at fixed places, all undone" "grep -q 'set visible of process \"Safari\" to false' $B/actions.log && grep -q 'set visible of process \"Mail\" to false' $B/actions.log && ! grep -q 'process \"Dock\" to false' $B/actions.log && ! grep -q 'process \"Terminal\" to false' $B/actions.log && [ \$(grep -c 'set bounds of w to {' $B/actions.log) = 7 ] && [ \$(grep -c 'first window whose id is 10[123].*close window 1' $B/actions.log) = 3 ] && grep -q 'set visible of process \"Safari\" to true' $B/actions.log && grep -q '^== fixed scene: hid Safari|Mail; Finder windows 101 102 103 of /System/Applications; other Finder windows open before it: 2; windows on screen now: 4+1+0' $B/out.txt"
check "round 83: per frame, by scenario, from the statsnow totals" "grep -q '^== the plugin in WindowServer per frame, by scenario' $B/out.txt && grep -qE '^   missioncontrol +[0-9]+ frames \| per frame: main thread waits [0-9.]+ ms, textures [0-9.]+ \([0-9.]+ ms\), descriptor sets [0-9.]+, submits [0-9.]+, GPU [0-9.]+ ms, fence waits main [0-9.]+ ms' $B/out.txt && ! grep -q 'missioncontrol .*no statsnow lines' $B/out.txt"
check "round 81: the latest texture recycle and sampler cache counts shown" "grep -q '^   texture recycle: 40 new, 984 recycled' $B/out.txt && ! grep -q '^   texture recycle: 64 new' $B/out.txt && grep -q '^   sampler cache: 512 hits, 6 distinct' $B/out.txt"
check "the plugin's cache lines shown, the pipeline file looked at" "grep -q '   pcache: ON - .*812 KB loaded' $B/out.txt && grep -q '   lowering cache: on disk' $B/out.txt && grep -q '   the file now: ' $B/out.txt"
check "the script did not hang on its keep-alive loop and cleaned up" "grep -q '== done' $B/out.txt && ! ls -d /tmp/wsperf.* >/dev/null 2>&1"
if [ "${WS_BENCH_ONLY:-}" = main ]; then
    kill $WSPID $STATSPID $SNPID 2>/dev/null
    echo "ws_perf_bench (main only): $([ $fails = 0 ] && echo PASS || echo "FAILED ($fails)")"
    exit $fails
fi
echo "## booted 9 min 50 s ago: waits ~10 s for the 10 min, then measures (automatic part)"
t0=$(date +%s)
FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh auto" /dev/null < /dev/null > "$B/out3.txt" 2>&1
check "auto mode does not wait (no Enter to read there)" "! grep -aq 'waiting until 10 min' $B/out3.txt && grep -aq '^-- idle' $B/out3.txt"
FAKE_UI_DENY=1 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH bash "$B/stick/nullarc/gpu/ws_perf.sh" auto < /dev/null > "$B/out6.txt" 2>&1
check "no permission for events: the folder and minimize scenarios skipped with their reason, the rest measured" "grep -q 'launchpad-folder skipped' $B/out6.txt && grep -q 'minimize skipped' $B/out6.txt && grep -q '^-- launchpad (' $B/out6.txt"
FAKE_NO51=1 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH bash "$B/stick/nullarc/gpu/ws_perf.sh" auto < /dev/null > "$B/out9.txt" 2>&1
FAKE_HUNT_FAIL=1 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH bash "$B/stick/nullarc/gpu/ws_perf.sh" auto < /dev/null > "$B/out10.txt" 2>&1
L10=$(sed -n 's/^logs: //p' "$B/out10.txt" | tail -1)
check "F1c: a hunt that cannot start leaves its reason in the file" "grep -q 'hunt failed: sudo -n sysctl -w debug.phxvm_fault_hunt=1: sysctl: debug.phxvm_fault_hunt: Operation not permitted' '$L10/gpu-fault-hunt.txt' && grep -q '^hunt ended' '$L10/gpu-fault-hunt.txt'"
check "PhxBringup before 51: no exact mode, no hunt, the rest as before" "! grep -q '^-- f1-exact' $B/out9.txt && ! grep -q 'F1c hunt' $B/out9.txt && grep -q '^-- minimize' $B/out9.txt"
: > "$B/actions.log"
FAKE_OSA_FAIL=1 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH bash "$B/stick/nullarc/gpu/ws_perf.sh" auto < /dev/null > "$B/out8.txt" 2>&1
check "Finder not allowed: the minimize scenario says its command failed, and why; no Cmd-M sent (it would hit Terminal)" "grep -A16 '^-- minimize' $B/out8.txt | grep -q \"!! the scenario's command failed: execution error: Not authorized\" && ! grep -q 'uiauto key 46' $B/actions.log"
echo "## calibrate: Enter typed while Terminal has the keyboard, then Launchpad, a 6 s countdown, the place saved, closed"
: > "$B/actions.log"; rm -rf "$B/home3"
( sleep 4; printf '\n' ) | WS_PLUGIN_LOG=$PL HOME=$B/home3 PATH=$B/fake:$PATH timeout 60 script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh calibrate" /dev/null > "$B/out7.txt" 2>&1
check "calibrate: the minimize script tried once and reported" "grep -aq 'minimize: a Finder window went to the Dock and back' $B/out7.txt"
check "calibrate: position saved, Launchpad opened and closed, 6 ticks, no scenario run" "[ \"\$(cat $B/home3/gpu/launchpad_folder.pos 2>/dev/null)\" = '640 400' ] && [ \$(grep -c 'open -a Launchpad' $B/actions.log) = 2 ] && [ \$(grep -c 'Tink' $B/actions.log) = 6 ] && grep -q 'Hero' $B/actions.log && ! grep -aq '^-- idle' $B/out7.txt"
check "calibrate: Launchpad opened only after the Enter (the key went to Terminal)" "grep -aq 'press Enter: Launchpad opens' $B/out7.txt && [ \"\$(grep -m1 -n 'Glass' $B/actions.log | cut -d: -f1)\" -gt \"\$(grep -m1 -n 'open -a Launchpad' $B/actions.log | cut -d: -f1)\" ]"
fi   # WS_BENCH_ONLY=tail
FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH timeout 60 script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh" /dev/null < <(sleep 40; printf '\n\n\n') > "$B/out4.txt" 2>&1
check "full mode: waited for the 10 min, then started by itself" "grep -aq 'waiting until 10 min after boot' $B/out4.txt && grep -aq 'starts in 0:0' $B/out4.txt && grep -aq '^-- idle' $B/out4.txt && ! grep -aq 'measured [0-9] min after boot' $B/out4.txt"

echo "## the manual part, under a pseudo-terminal, three Enters typed"
: > "$B/actions.log"
( sleep 50; printf '\n'; sleep 36; printf '\n'; sleep 36; printf '\n'; sleep 40 ) |
    WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh" /dev/null > "$B/out2.txt" 2>&1
grep -aE '^-- |^>>|phase over|GO' "$B/out2.txt" | tr -d '\r' | head -20
check "three 30 s phases measured, each with a profile from second 10" "[ \$(grep -ac '^-- \(drag-windows\|launchpad-folders\|free\) (30 s' $B/out2.txt) = 3 ] && [ \$(grep -ac 'profile: sample-ws-\(drag-windows\|launchpad-folders\|free\)' $B/out2.txt) = 3 ]"
check "sounds: countdown, start and end of each phase" "[ \$(grep -c 'Tink' $B/actions.log) = 9 ] && [ \$(grep -c 'Glass' $B/actions.log) = 3 ] && [ \$(grep -c 'Hero' $B/actions.log) = 3 ]"
echo "## quick: booted 9 min 50 s ago, no wait; 8 automatic scenarios, nothing by hand"
FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH timeout 220 script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh quick" /dev/null < /dev/null > "$B/out5.txt" 2>&1
check "quick: no wait, 8 automatic scenarios with the drag, no phase, done" "! grep -aq 'waiting until 10 min' $B/out5.txt && [ \$(grep -ac '^-- ' $B/out5.txt) = 8 ] && grep -aq '^-- drag (8 s' $B/out5.txt && ! grep -aqE 'your part|^>>|phase over' $B/out5.txt && grep -aq '^== done' $B/out5.txt"
kill $WSPID $STATSPID $SNPID 2>/dev/null
echo "ws_perf_bench: $([ $fails = 0 ] && echo PASS || echo "FAILED ($fails)")"
exit $fails
