#!/bin/bash
# ws_perf_bench.sh: tools/phxctl/ws_perf.sh on Linux. Stand-ins: sysctl counters that grow with time like PhxAccel's at
# 120 Hz (frames, refresh ticks, SDMA copies of 2.8 ms), ioreg, sudo, sample (writes a profile), open/afplay (logged),
# system_profiler, and a process standing in for WindowServer. The manual part runs without a terminal here, so it is
# expected to be skipped with its message; `auto` runs the automatic part alone.
#   tools/bench/ws_perf_bench.sh [work dir]
set -u
R=$(cd "$(dirname "$0")/../.." && pwd)
B=${1:-$R/build/tests/ws_perf}
rm -rf /tmp/wsperf.*   # a run that an earlier bench cut short with timeout leaves its folder
rm -rf "$B"; mkdir -p "$B/fake" "$B/home/gpu/metal" "$B/stick/nullarc/gpu" "$B/stick/nullarc/video"
fails=0
check() { if eval "$2"; then echo "PASS: $1"; else echo "FAIL: $1"; fails=$((fails+1)); fi; }
sleep 1000 & WSPID=$!
T0=$(date +%s%N)
cd "$B/fake"
cat > sysctl <<EOF
#!/bin/bash
ms=\$(( (\$(date +%s%N) - $T0) / 1000000 ))
case "\$2" in
  debug.nvaccel_iop_ok|debug.phxscanout_copies|debug.nvaccel_iop_gpu_copies|debug.nvaccel_iop_gap1) echo \$(( ms * 120 / 1000 ));;
  debug.phxfb_vbl_n) echo \$(( ms * 124 / 1000 ));;
  debug.phxscanout_us_sum) echo \$(( ms * 120 / 1000 * 2800 ));;
  debug.phxscanout_gpuwait_us) echo \$(( ms * 120 / 1000 * 10 ));;
  debug.nvaccel_iop_phase_us_sum) echo \$(( ms * 120 / 1000 * 1600 ));;
  debug.nvaccel_iop_copy_us_max) echo 7444;;
  debug.nvaccel_iop_vsync|debug.nvaccel_iop_gpucopy) echo 1;;
  debug.phxscanout_state) echo on;;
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
printf '#!/bin/bash\necho "afplay $*" >> %s/actions.log\n' "$B" > afplay
printf '#!/bin/bash\necho "      Resolution: 3072 x 1920"\n' > system_profiler
printf '#!/bin/bash\necho 15.8.1\n' > sw_vers
printf '#!/bin/bash\ncase "$*" in *WindowServer*) echo %s; exit 0;; esac; exit 1\n' "$WSPID" > pgrep
chmod +x ./*
printf '#!/bin/bash\necho "fpsanim: %s moves" "$1"; sleep "$1"\n' > "$B/home/gpu/metal/fpsanim"; chmod +x "$B/home/gpu/metal/fpsanim"
cp "$R/tools/phxctl/ws_perf.sh" "$B/stick/nullarc/gpu/"
gcc -std=gnu11 -w -I"$R/tools/bench/include" -I"$R/src/phxbringup" -I"$R/src/amd" "$R/tools/hostimport_probe/hostimport_probe.c" \
    "$R/tools/bench/phxmock.c" -o "$B/stick/nullarc/gpu/hostimport_probe"
# WindowServer's plugin log (/tmp/nvmtl.log on the Mac): a stand-in that an instrumented plugin keeps writing to
PL=$B/nvmtl.log; mkdir -p "$B/mesacache/mesa_shader_cache/ab"; echo x > "$B/mesacache/mesa_shader_cache/ab/1"; echo y > "$B/mesacache/mesa_shader_cache/ab/2"
echo "pid $WSPID NVMTL: vk: WindowServer has no writable HOME (unset) - Mesa shader disk cache at $B/mesacache (uid 88 euid 88 gid 88 egid 88)" > "$PL"
echo "pid $WSPID NVMTL: pcache: ON - $B/mesacache/nvmtl-pcache-WindowServer.bin, 812 KB loaded" >> "$PL"
echo "pid $WSPID NVMTL: lowering cache: on disk (plugin 1662808.1793000000)" >> "$PL"
echo "pid $WSPID NVMTL: WindowServer frame completion: the swap waits in NVAccel (no composite wait here)" >> "$PL"
( while sleep 2; do echo "pid 156 NVMTL: stats10 $(date +%T) 10.0s | fc req 3 1ms: memo 3 disk 0 0ms miss 0 0ms bypass 0 | syncin 120 2400KB | gpu 1200 busy 3100ms (31%) max 9.2ms over8ms 4 | queue avg 0.40ms max 6.1ms | seen after avg 0.20ms | fence waits main 3 5ms other 900 2400ms" >> "$PL"; done ) & STATSPID=$!
printf '#!/bin/bash\necho "[fake nullarc_logs] tag=$1 files: $(shift; for f; do [ -f "$f" ] && echo -n "$(basename $f) "; done)"\n' > "$B/stick/nullarc/gpu/nullarc_logs.sh"
cd "$R"
: > "$B/actions.log"
WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH setsid bash "$B/stick/nullarc/gpu/ws_perf.sh" < /dev/null > "$B/out.txt" 2>&1
grep -E '^--|^   (frames|display|Window|profile|gaps)|^==|^   [a-z-]+ +fps' "$B/out.txt" | head -60
check "4 automatic scenarios measured (the vplay ones skipped: no vplay here)" "[ \$(grep -c '^-- ' $B/out.txt) = 4 ] && grep -q 'no /usr/local/bin/vplay' $B/out.txt"
check "fps near 120, pipe 2.80 ms per frame" "grep -A1 '^-- idle' $B/out.txt | grep -qE 'frames: [0-9]+ = 1(1[5-9]|2[0-5])\.[0-9] fps' && grep -q 'SDMA copy+flip 2.80 ms/frame' $B/out.txt"
check "profiles taken where asked (fpsanim, missioncontrol, launchpad)" "[ \$(grep -c 'profile: sample-ws-' $B/out.txt) = 3 ]"
check "Mission Control and Launchpad toggled 3 times each" "[ \$(grep -c \"open -a Mission Control\" $B/actions.log) = 6 ] && [ \$(grep -c 'open -a Launchpad' $B/actions.log) = 6 ]"
check "no terminal: the manual part skipped with its message, summary written, logs saved" "grep -q 'your part skipped' $B/out.txt && grep -q '== summary' $B/out.txt && grep -q 'fake nullarc_logs\\] tag=wsperf .*summary.log' $B/out.txt"
check "probe ran first: 10 cases taken, the unaligned one refused" "[ \$(grep -c -- '-> taken' $B/out.txt) = 10 ] && grep -q '1 case(s) refused' $B/out.txt"
check "the plugin's stats10 lines collected from the run only" "grep -q '^== the plugin in WindowServer' $B/out.txt && [ \$(grep -c '   stats10' $B/out.txt) -ge 10 ]"
check "WindowServer's Mesa cache: the plugin's line found, its files counted" "grep -q \"Mesa shader cache: $B/mesacache (uid 88 euid 88\" $B/out.txt && grep -qE '^   2 files, [0-9]+ KB, of them written since boot: 2; in it: mesa_shader_cache' $B/out.txt"
check "the GPU view: one line per stats10, starting at the GPU fields" "grep -q '^== the GPU in WindowServer' $B/out.txt && grep -qE '^   [0-9:]{8} gpu 1200 busy 3100ms \(31%\) max 9.2ms over8ms 4 \| queue avg 0.40ms' $B/out.txt"
check "frame completion: the plugin's line shown" "grep -q '^== WindowServer frame completion: the swap waits in NVAccel' $B/out.txt"
check "the plugin's cache lines shown, the pipeline file looked at" "grep -q '   pcache: ON - .*812 KB loaded' $B/out.txt && grep -q '   lowering cache: on disk' $B/out.txt && grep -q '   the file now: ' $B/out.txt"
check "the script did not hang on its keep-alive loop and cleaned up" "grep -q '== done' $B/out.txt && ! ls -d /tmp/wsperf.* >/dev/null 2>&1"
echo "## booted 9 min 50 s ago: waits ~10 s for the 10 min, then measures (automatic part)"
t0=$(date +%s)
FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh auto" /dev/null < /dev/null > "$B/out3.txt" 2>&1
check "auto mode does not wait (no Enter to read there)" "! grep -aq 'waiting until 10 min' $B/out3.txt && grep -aq '^-- idle' $B/out3.txt"
FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH timeout 60 script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh" /dev/null < <(sleep 40; printf '\n\n\n') > "$B/out4.txt" 2>&1
check "full mode: waited for the 10 min, then started by itself" "grep -aq 'waiting until 10 min after boot' $B/out4.txt && grep -aq 'starts in 0:0' $B/out4.txt && grep -aq '^-- idle' $B/out4.txt && ! grep -aq 'measured [0-9] min after boot' $B/out4.txt"

echo "## the manual part, under a pseudo-terminal, three Enters typed"
: > "$B/actions.log"
( sleep 50; printf '\n'; sleep 36; printf '\n'; sleep 36; printf '\n'; sleep 40 ) |
    WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh" /dev/null > "$B/out2.txt" 2>&1
grep -aE '^-- |^>>|phase over|GO' "$B/out2.txt" | tr -d '\r' | head -20
check "three 30 s phases measured, each with a profile from second 10" "[ \$(grep -ac '^-- \(drag-windows\|launchpad-folders\|free\) (30 s' $B/out2.txt) = 3 ] && [ \$(grep -ac 'profile: sample-ws-\(drag-windows\|launchpad-folders\|free\)' $B/out2.txt) = 3 ]"
check "sounds: countdown, start and end of each phase" "[ \$(grep -c 'Tink' $B/actions.log) = 9 ] && [ \$(grep -c 'Glass' $B/actions.log) = 3 ] && [ \$(grep -c 'Hero' $B/actions.log) = 3 ]"
echo "## quick: booted 9 min 50 s ago, no wait; idle, fpsanim, Mission Control, then one phase (one Enter typed)"
( sleep 45; printf '\n'; sleep 45 ) |
    FAKE_BOOT_AGO=590 WS_PLUGIN_LOG=$PL HOME=$B/home PATH=$B/fake:$PATH timeout 150 script -q -c "bash $B/stick/nullarc/gpu/ws_perf.sh quick" /dev/null > "$B/out5.txt" 2>&1
check "quick: no wait, 3 automatic scenarios, 1 phase of 30 s, done" "! grep -aq 'waiting until 10 min' $B/out5.txt && [ \$(grep -ac '^-- \(idle\|fpsanim\|missioncontrol\) (' $B/out5.txt) = 3 ] && ! grep -aq '^-- launchpad' $B/out5.txt && [ \$(grep -ac '^-- [a-z-]* (30 s' $B/out5.txt) = 1 ] && grep -aq '== done' $B/out5.txt"
kill $WSPID $STATSPID 2>/dev/null
echo "ws_perf_bench: $([ $fails = 0 ] && echo PASS || echo "FAILED ($fails)")"
exit $fails
