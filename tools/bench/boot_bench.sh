#!/bin/bash
# boot_bench.sh: round 60's boot-time pieces on Linux - phxboot.sh (a new RADV on trial, VCN at boot), update_radv.sh,
# vplay - with stand-ins for macOS's tools and the GPU, and every absolute path moved under the work dir.
#   tools/bench/boot_bench.sh [linux ffplay] [clips dir] [work dir]
# phxboot runs as on a boot with PhxAMDFB on the panel (M2): bring-up (full.sh), claim, arming, the 90 s WindowServer
# watch (the stand-in sleep returns at once), then VCN. The stand-ins log what would have changed the machine
# (shutdown, nvram, mesboot) to $B/actions.log.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd)
FPL=${1:-$HOME/opt/nullarc-cross/ffmpeg/build-linux-ffplay/ffplay}
CLIPS=${2:-}
B=${3:-$R/build/tests/boot}
fails=0
check() { if eval "$2"; then echo "PASS: $1"; else echo "FAIL: $1"; fails=$((fails+1)); cat "$B/G/phxboot.log" 2>/dev/null | tail -15; fi; }

setup() {   # a fresh "machine": /Users/Shared/gpu, GPUBundles, logs, the fakes
    rm -rf "$B"; mkdir -p "$B/fake" "$B/G/phxctl" "$B/G/fw" "$B/G/logs" "$B/GB/nvmtl" "$B/DR" "$B/db" "$B/state" "$B/BK"
    : > "$B/actions.log"
    echo "old radv" > "$B/old.dylib"; echo "new radv" > "$B/GB/nvmtl/libvulkan_radeon.dylib"
    echo vcnfw > "$B/G/fw/vcn_4_0_5.bin"; touch "$B/G/phxboot-m2"
    sed -e "s|/Users/Shared/gpu|$B/G|g; s|/Users/Shared/nullarc-backup|$B/BK|g; s|/var/log/phxboot.log|$B/G/phxboot.log|g" \
        -e "s|/var/db/phxboot.pending|$B/db/phxboot.pending|g; s|/Library/GPUBundles|$B/GB|g" \
        -e "s|/Library/Logs/DiagnosticReports|$B/DR|g; s|export HOME=/Users/Shared|export HOME=$B|" \
        "$R/tools/phxctl/phxboot.sh" > "$B/phxboot.sh"
    cd "$B/fake"
    cat > ioreg <<EOF
#!/bin/bash
case "\$*" in
  *IOFramebuffer*) echo '+-o PhxAMDFB  <class PhxAMDFB>';;
  *PhxAMDFB*-d2*) echo '+-o PhxAMDFB  <class PhxAMDFB>';;
  *PhxAMDFB*) echo '+-o PhxAMDFB  <class PhxAMDFB>';;
  *NMXAccel*) echo '+-o NMXAccel  <class NMXAccel>';;
  *PhxBringup*) echo '  "phx-build" = 44'; [ -e $B/state/adopted ] && echo '  "phx-vcn" = 1' || echo '  "phx-vcn" = 0';;
  -l*) echo '  "phx-build" = 44'; echo '  "phx-chip" = "strix-point"';;
esac
EOF
    cat > sysctl <<EOF
#!/bin/bash
if [ "\$1" = -w ]; then [ -n "\${FAKE_NO_SURFMARK:-}" ] && exit 1; echo "sysctl -w \$2" >> $B/actions.log; exit 0; fi
case "\$*" in *nvaccel_iop_ok*) echo 1234;; *phxvcn_jobs*) echo -1;; esac; exit 0
EOF
    printf '#!/bin/bash\necho "nvram $*" >> %s/actions.log\n' "$B" > nvram
    printf '#!/bin/bash\necho "shutdown $*" >> %s/actions.log\n' "$B" > shutdown
    printf '#!/bin/bash\ncase "$*" in *WindowServer*) [ "$1" = -x ] && echo 4242; exit 0;; esac; exit 1\n' > pgrep
    printf '#!/bin/bash\nexit 0\n' > codesign; cp codesign chown; cp codesign xattr
    # sleep: at once; "sleep 15" (the hang watcher's loop) ends the watcher
    printf '#!/bin/bash\n[ "$1" = 15 ] && exit 1; [ "$1" = 600 ] && exit 1; exit 0\n' > sleep
    # phxboot under the Mac's bash when there is one (tools/bench/ws_perf_bench.sh)
    [ -x "$HOME/opt/nullarc-cross/bash-3.2/bin/bash" ] && ln -sf "$HOME/opt/nullarc-cross/bash-3.2/bin/bash" bash
    printf '#!/bin/bash\necho 0\n' > id
    chmod +x ./*
    # full.sh: the step's environment logged; with SR=1 mesboot's SET_RESOURCES line among the step's output
    printf '#!/bin/bash\necho "full.sh $1 SR=${SR:-}" >> %s/actions.log\n[ "${SR:-}" = 1 ] && echo "kiq: SET_RESOURCES (queue mask ~0, cleaner shader 0x80025b0000) done in 5 ms, rptr 11 of 11"\necho "compute: up"; echo "gfx: up"\n' "$B" > "$B/G/full.sh"
    cat > "$B/G/phxctl/mesboot" <<EOF
#!/bin/bash
echo "mesboot \$*" >> $B/actions.log
case "\$1 \$2" in
  "vcn up") [ -n "\${FAKE_VCN_HANG:-}" ] && { echo "hang"; kill -9 \$PPID; exit 9; }
            [ -n "\${FAKE_VCN_FAIL:-}" ] && { echo "vcn: PSP LOAD_IP_FW failed"; exit 1; }; echo "vcn: up";;
  "vcn adopt") touch $B/state/adopted; echo "vcn: adopt -> 0x0";;
  "vcn down") rm -f $B/state/adopted; echo "vcn: stopped";;
  "hz 120") [ -n "\${FAKE_HZ_FAIL:-}" ] && { echo "hz: DMCUB does not take commands"; exit 4; }; echo "hz: 120";;
esac
exit 0
EOF
    chmod +x "$B/G/phxctl/mesboot"
    cd "$R"
}
boot() { PATH=$B/fake:$PATH timeout 60 bash "$B/phxboot.sh"; echo "rc=$?" >> "$B/actions.log"; }
radv_now() { cat "$B/GB/nvmtl/libvulkan_radeon.dylib"; }

echo "## 1. a new RADV on trial, WindowServer fine; VCN at boot"
setup; printf 'new\n%s\n' "$B/old.dylib" > "$B/G/radv.pending"; touch "$B/G/phxboot-vcn"
boot
check "trial started and the new RADV kept" "grep -q 'new RADV on trial this boot' $B/G/phxboot.log && grep -q 'the new RADV kept' $B/G/phxboot.log && [ ! -e $B/G/radv.pending ] && [ \"\$(radv_now)\" = 'new radv' ]"
check "VCN up, ring test, adopted; vcn.pending gone" "grep -q 'mesboot vcn up' $B/actions.log && grep -q 'mesboot vcn ringtest 3' $B/actions.log && grep -q 'mesboot vcn adopt' $B/actions.log && grep -q 'VCN up and handed to PhxBringup' $B/G/phxboot.log && sleep 0.3 && [ ! -e $B/G/vcn.pending ]"
check "no reboot, M2 armed for the next boot, mark cleared" "! grep -q '^shutdown' $B/actions.log && grep -q 'nvram phxfb-boot=1' $B/actions.log && [ ! -e $B/db/phxboot.pending ]"

echo "## 2. the last boot ran the new RADV and never finished (mark left): the previous one back, no kill switch"
setup; printf 'tried\n%s\n' "$B/old.dylib" > "$B/G/radv.pending"; touch "$B/db/phxboot.pending"
boot
check "previous RADV back, pending gone" "grep -q 'did not get WindowServer through its watch' $B/G/phxboot.log && [ \"\$(radv_now)\" = 'old radv' ] && [ ! -e $B/G/radv.pending ]"
check "no kill switch, the boot goes on with the old RADV" "[ ! -e $B/G/phxboot-off ] && grep -q 'WindowServer pid 4242' $B/G/phxboot.log"

echo "## 3. WindowServer crashes 3 times on the new RADV: the previous one back, M2 kept, reboot"
setup; printf 'new\n%s\n' "$B/old.dylib" > "$B/G/radv.pending"
# the crash reports appear while WindowServer is on the GPU: the stand-in sleep drops them in during the watch
cat > "$B/fake/sleep" <<EOF
#!/bin/bash
[ "\$1" = 15 ] && exit 1
[ "\$1" = 5 ] && for i in 1 2 3; do touch "$B/DR/WindowServer-crash\$i.ips"; done
exit 0
EOF
boot
check "RADV back, M2 kept and armed, rebooted" "grep -q 'M2 failed (WindowServer crashed or hung 3 times on the GPU) on a new RADV' $B/G/phxboot.log && [ \"\$(radv_now)\" = 'old radv' ] && [ -e $B/G/phxboot-m2 ] && grep -q 'nvram phxfb-boot=1' $B/actions.log && grep -q 'shutdown -r now' $B/actions.log"

echo "## 4. the last boot hung bringing VCN up (vcn.pending left): VCN at boot off"
setup; touch "$B/G/phxboot-vcn" "$B/G/vcn.pending" "$B/db/phxboot.pending"
boot
check "flag removed, no VCN this boot, no kill switch" "grep -q 'hung within 20 s of bringing VCN up' $B/G/phxboot.log && [ ! -e $B/G/phxboot-vcn ] && ! grep -q 'mesboot vcn' $B/actions.log && [ ! -e $B/G/phxboot-off ]"

echo "## 5. VCN fails to come up: VCN down, flag off, the desktop as before"
setup; touch "$B/G/phxboot-vcn"
FAKE_VCN_FAIL=1 boot
check "failure logged, vcn down, flag removed, boot finished" "grep -q 'VCN at boot failed' $B/G/phxboot.log && grep -q 'mesboot vcn down' $B/actions.log && [ ! -e $B/G/phxboot-vcn ] && grep -q '^done' $B/G/phxboot.log"

echo "## 6. no RADV on trial, no VCN flag: as before this round"
setup
boot
check "no RADV or VCN lines, no mesboot vcn" "! grep -qE 'RADV|VCN' $B/G/phxboot.log && ! grep -q 'mesboot vcn' $B/actions.log && grep -q '^done' $B/G/phxboot.log"

echo "## S1. KIQ SET_RESOURCES on (phxboot-setres): passed to the bring-up, its line logged, kept after a good boot"
setup; touch "$B/G/phxboot-setres"
boot
check "SR=1 to full.sh, the kiq line in phxboot.log, the boot's time noted, pending gone, switch kept" "grep -q 'full.sh kiqsched SR=1' $B/actions.log && grep -q '^kiq: SET_RESOURCES .* done' $B/G/phxboot.log && [ -s $B/G/setres.boot ] && grep -q 'SET_RESOURCES: this boot got through, it stays on' $B/G/phxboot.log && [ ! -e $B/G/setres.pending ] && [ -e $B/G/phxboot-setres ] && grep -q '^done' $B/G/phxboot.log"
echo "## S2. the last boot with SET_RESOURCES hung (setres.pending and the mark left): off, no kill switch, bring-up without it"
setup; touch "$B/G/phxboot-setres" "$B/G/setres.pending" "$B/db/phxboot.pending"
boot
check "switch removed, SR empty this boot, no kill switch, boot finished, not autorestored" "grep -q 'with KIQ SET_RESOURCES did not finish' $B/G/phxboot.log && [ ! -e $B/G/phxboot-setres ] && grep -q 'full.sh kiqsched SR=\$' $B/actions.log && [ ! -e $B/G/phxboot-off ] && grep -q '^done' $B/G/phxboot.log && ! grep -qx setres $B/G/autorestore.wanted 2>/dev/null"
echo "## S3. switch off: as before this round"
setup
boot
check "SR empty, no kiq line, no setres files" "grep -q 'full.sh kiqsched SR=\$' $B/actions.log && ! grep -q 'kiq:' $B/G/phxboot.log && ! ls $B/G/setres.* >/dev/null 2>&1"

echo "## M1. composite marks at boot (phxboot-surfmark): set once the boot is through, pending kept for the 10 min, switch kept"
setup; touch "$B/G/phxboot-surfmark"
boot
check "the switch set after the watch, its line logged, pending there, kept" "grep -q 'sysctl -w debug.phx_surfmark=1' $B/actions.log && grep -q '^composite marks: on' $B/G/phxboot.log && [ -e $B/G/surfmark.pending ] && [ -e $B/G/phxboot-surfmark ] && grep -q '^done' $B/G/phxboot.log"
check "marks set after the boot's mark is gone: a freeze there is not a failed bring-up" "[ \$(grep -n 'rm -f \"\$MARK\" \$G/setres.pending' $B/phxboot.sh | cut -d: -f1) -lt \$(grep -n 'sysctl -w debug.phx_surfmark=1' $B/phxboot.sh | cut -d: -f1) ]"
echo "## M2. the last boot froze within 10 min of them: off, no kill switch, the boot as usual"
setup; touch "$B/G/phxboot-surfmark" "$B/G/surfmark.pending"
boot
check "switch and pending gone, not set this boot, no kill switch, finished" "grep -q 'froze within 10 min of turning the composite marks on' $B/G/phxboot.log && [ ! -e $B/G/phxboot-surfmark ] && [ ! -e $B/G/surfmark.pending ] && ! grep -q 'phx_surfmark' $B/actions.log && [ ! -e $B/G/phxboot-off ] && grep -q '^done' $B/G/phxboot.log"
echo "## M3. a PhxBringup without the switch: says so, nothing left pending"
setup; touch "$B/G/phxboot-surfmark"
FAKE_NO_SURFMARK=1 boot
check "its line, no pending, the boot as usual" "grep -q 'this PhxBringup has no debug.phx_surfmark' $B/G/phxboot.log && [ ! -e $B/G/surfmark.pending ] && grep -q '^done' $B/G/phxboot.log"
echo "## M4. switch off: nothing"
setup
boot
check "not set, no line, no pending" "! grep -q 'phx_surfmark' $B/actions.log && ! grep -q 'composite marks' $B/G/phxboot.log && [ ! -e $B/G/surfmark.pending ]"
check "the shutdown trap clears surfmark.pending, a WindowServer hang removes the switch" "grep -q 'watch.progress \$G/surfmark.pending' $B/phxboot.sh && grep -q 'they were on through this hang' $B/phxboot.sh"

echo "## M5. an ordinary reboot while phxboot sits in its 15 s hang watch: the trap runs at once, nothing reads as a freeze at the next boot"
setup; touch "$B/G/phxboot-surfmark" "$B/G/phxboot-vcn"
printf '#!/bin/bash\n[ "$1" = 15 ] && exec /usr/bin/sleep 30\n[ "$1" = 600 ] && exec /usr/bin/sleep 300\nexit 0\n' > "$B/fake/sleep"
PATH=$B/fake:$PATH bash "$B/phxboot.sh" & pb=$!
for i in $(seq 1 100); do grep -q '^done' "$B/G/phxboot.log" 2>/dev/null && break; /usr/bin/sleep 0.1; done
/usr/bin/sleep 0.5; [ -e "$B/G/surfmark.pending" ] && was=1 || was=0; t0=$(date +%s%N); kill -TERM $pb; wait $pb 2>/dev/null; ms=$(( ($(date +%s%N) - t0) / 1000000 ))
check "marks pending before the TERM, gone within a second of it (${ms} ms), its line logged" "[ $was = 1 ] && [ $ms -lt 1000 ] && [ ! -e $B/G/surfmark.pending ] && grep -q 'shutdown: marks cleared' $B/G/phxboot.log"
printf '#!/bin/bash\n[ "$1" = 15 ] && exit 1; [ "$1" = 600 ] && exit 1; exit 0\n' > "$B/fake/sleep"
boot
check "the next boot sees no freeze: the switch stays, VCN stays" "! grep -q 'froze within 10 min' $B/G/phxboot.log && ! grep -q 'hung within 20 s' $B/G/phxboot.log && [ -e $B/G/phxboot-surfmark ] && [ -e $B/G/phxboot-vcn ]"

echo "## 6b. an orderly shutdown (SIGTERM) during the watch on the new RADV: on trial again at the next boot"
setup; printf 'new\n%s\n' "$B/old.dylib" > "$B/G/radv.pending"
printf '#!/bin/bash\n[ "$1" = 15 ] && exit 1\n[ "$1" = 5 ] && exec /usr/bin/sleep 1\nexit 0\n' > "$B/fake/sleep"
PATH=$B/fake:$PATH bash "$B/phxboot.sh" & pb=$!
for i in $(seq 1 50); do grep -q 'new RADV on trial' "$B/G/phxboot.log" 2>/dev/null && break; /usr/bin/sleep 0.1; done
/usr/bin/sleep 1.5; kill -TERM $pb; wait $pb 2>/dev/null
check "the shutdown trap clears setres.pending with the other marks" "grep -q 'vcn.pending \$G/setres.pending \$G/watch.progress' $B/phxboot.sh"
check "trap: pending back to 'new', the backup line kept, the new RADV still installed" "grep -q 'shutdown: marks cleared' $B/G/phxboot.log && [ \"\$(head -1 $B/G/radv.pending)\" = new ] && [ \"\$(sed -n 2p $B/G/radv.pending)\" = $B/old.dylib ] && [ \"\$(radv_now)\" = 'new radv' ]"

echo "## A1. autorestore: 120 Hz fails at boot -> back on for the next boot"
setup; touch "$B/G/phxboot-120" "$B/G/phxboot-gpucopy" "$B/G/phxboot-autorestore"
FAKE_HZ_FAIL=1 boot
check "120 Hz turned off by the fail-safe, then back on for the next boot (attempt 1)" "grep -q '120 Hz did not come up' $B/G/phxboot.log && grep -q 'autorestore: back on for the next boot (attempt 1 of 2): hz120' $B/G/phxboot.log && [ -e $B/G/phxboot-120 ] && [ \"\$(cat $B/G/autorestore.count)\" = 1 ] && [ ! -s $B/G/autorestore.wanted ]"

echo "## A2. autorestore: the last boot hung in the 120 Hz switch and the SDMA minute (the 15:30 case)"
setup; touch "$B/G/phxboot-autorestore" "$B/G/hz120.pending" "$B/G/gpucopy.pending" "$B/db/phxboot.pending"
boot
check "both turned off at the start, both back on at the end, no kill switch" "grep -q '120 Hz at boot off' $B/G/phxboot.log && grep -q 'SDMA copies off' $B/G/phxboot.log && grep -q 'autorestore: back on .*hz120 gpucopy' $B/G/phxboot.log && [ -e $B/G/phxboot-120 ] && [ -e $B/G/phxboot-gpucopy ] && [ ! -e $B/G/phxboot-off ]"

echo "## A3. autorestore: 2 attempts in a row did not hold -> left off"
setup; touch "$B/G/phxboot-autorestore" "$B/G/hz120.pending" "$B/db/phxboot.pending"; echo 2 > "$B/G/autorestore.count"
boot
check "third time: left off, said how to restore" "grep -q 'autorestore: 2 attempts in a row did not hold; left off: hz120' $B/G/phxboot.log && [ ! -e $B/G/phxboot-120 ] && [ ! -s $B/G/autorestore.wanted ]"

echo "## A4. autorestore: a good boot sets the attempts back to 0"
setup; touch "$B/G/phxboot-autorestore" "$B/G/phxboot-120"; echo 1 > "$B/G/autorestore.count"
boot
check "nothing turned off: count 0" "grep -q 'autorestore: a good boot, attempts back to 0' $B/G/phxboot.log && [ \"\$(cat $B/G/autorestore.count)\" = 0 ]"

echo "## A5. autorestore: the bring-up hung (mark left) -> kill switch; the boot after clears it"
setup; touch "$B/G/phxboot-autorestore" "$B/db/phxboot.pending"
boot
check "kill switch set, GPU and M2 wanted back" "grep -q 'previous attempt did not finish' $B/G/phxboot.log && [ -e $B/G/phxboot-off ] && grep -qx gpu $B/G/autorestore.wanted && grep -qx m2 $B/G/autorestore.wanted"
: > "$B/G/phxboot.log"; boot
check "next boot: kill switch present -> cleared for the boot after, M2 armed (attempt 1)" "grep -q 'kill switch present' $B/G/phxboot.log && grep -q 'autorestore: back on .*gpu m2' $B/G/phxboot.log && [ ! -e $B/G/phxboot-off ] && [ -e $B/G/phxboot-m2 ] && grep -q 'nvram phxfb-boot=1' $B/actions.log"

echo "## A6. no autorestore flag: the fail-safes leave things off, as before"
setup; touch "$B/G/hz120.pending" "$B/db/phxboot.pending"
boot
check "120 Hz stays off, no autorestore line" "[ ! -e $B/G/phxboot-120 ] && ! grep -q autorestore $B/G/phxboot.log"

echo "## A8. autorestore: the 120 Hz switch hangs, back on; a good boot; it hangs again the same day -> left off"
setup; touch "$B/G/phxboot-autorestore" "$B/G/hz120.pending" "$B/db/phxboot.pending"
boot
check "first hang: back on (attempt 1), the time it was turned back on kept" "grep -q 'autorestore: back on .*hz120' $B/G/phxboot.log && [ -e $B/G/phxboot-120 ] && [ -s $B/G/autorestore.at.hz120 ]"
: > "$B/G/phxboot.log"; boot
check "a good boot in between: count back to 0, the day's mark stays" "grep -q 'a good boot, attempts back to 0' $B/G/phxboot.log && [ -s $B/G/autorestore.at.hz120 ]"
: > "$B/G/phxboot.log"; touch "$B/G/hz120.pending" "$B/db/phxboot.pending"; boot
check "second hang within the day: left off with the reason, not wanted back" "grep -q 'autorestore: hz120 failed again within a day of being turned back on: left off' $B/G/phxboot.log && [ ! -e $B/G/phxboot-120 ] && ! grep -qx hz120 $B/G/autorestore.wanted 2>/dev/null && ! grep -q 'autorestore: back on' $B/G/phxboot.log"

echo "## A9. autorestore: turned back on more than a day ago -> a new hang gets its attempt again"
setup; touch "$B/G/phxboot-autorestore" "$B/G/hz120.pending" "$B/db/phxboot.pending"; echo $(( $(date +%s) - 90000 )) > "$B/G/autorestore.at.hz120"
boot
check "back on, its time renewed" "grep -q 'autorestore: back on .*hz120' $B/G/phxboot.log && [ -e $B/G/phxboot-120 ] && [ \$(( \$(date +%s) - \$(cat $B/G/autorestore.at.hz120) )) -lt 60 ]"

echo "## S1a. a hang 30 s into the watch, the panel at 120 Hz with frames: 120 Hz stays on, the bring-up mark judges"
setup; touch "$B/G/phxboot-120" "$B/G/hz120.pending" "$B/db/phxboot.pending"; echo "30 2500" > "$B/G/watch.progress"
boot
check "not blamed on 120 Hz: it stays, the mark set the kill switch, progress cleared" "grep -q 'hung 30 s into WindowServer.s watch, the panel at 120 Hz and showing frames (2500): not the switch' $B/G/phxboot.log && [ -e $B/G/phxboot-120 ] && [ -e $B/G/phxboot-off ] && grep -q 'previous attempt did not finish' $B/G/phxboot.log && [ ! -e $B/G/watch.progress ]"

echo "## S1b. a hang before the watch showed frames (a dark panel after the switch): 120 Hz off, as before"
setup; touch "$B/G/phxboot-120" "$B/G/hz120.pending" "$B/db/phxboot.pending"; echo "5 0" > "$B/G/watch.progress"
boot
check "blamed on the switch: 120 Hz off, no kill switch" "grep -q 'did not get through the switch to 120 Hz' $B/G/phxboot.log && [ ! -e $B/G/phxboot-120 ] && [ ! -e $B/G/phxboot-off ]"

echo "## S1c. a boot through the watch leaves no progress file; the watch wrote it while it ran"
setup; touch "$B/G/phxboot-120"
boot
check "progress written during the watch, gone after it" "[ ! -e $B/G/watch.progress ] && grep -q 'WindowServer pid 4242, frames on the panel 1234' $B/G/phxboot.log"

echo "## A7. restore_gpu.sh: everything on for the next boot"
setup; touch "$B/G/phxboot-off" "$B/db/phxboot.pending" "$B/G/hz120.pending"; echo hz120 > "$B/G/autorestore.wanted"; echo 2 > "$B/G/autorestore.count"
date +%s > "$B/G/autorestore.at.hz120"; date +%s > "$B/G/autorestore.at.gpucopy"
mkdir -p "$B/LD" && touch "$B/LD/local.phxboot.plist"
sed -e "s|/Users/Shared/gpu|$B/G|g; s|/var/db/phxboot.pending|$B/db/phxboot.pending|g; s|/var/log/phxboot.log|$B/G/phxboot.log|g" \
    -e "s|/Library/LaunchDaemons|$B/LD|g" "$R/tools/phxctl/restore_gpu.sh" > "$B/restore_gpu.sh"
PATH=$B/fake:$PATH bash "$B/restore_gpu.sh" --no-reboot < /dev/null > "$B/r.txt" 2>&1
check "flags on, marks and kill switch gone, attempts 0, NVRAM armed" "for f in phxboot-m2 phxboot-120 phxboot-gpucopy phxboot-vcn phxboot-autorestore; do [ -e $B/G/\$f ] || exit 1; done; [ ! -e $B/G/phxboot-off ] && [ ! -e $B/db/phxboot.pending ] && [ ! -e $B/G/hz120.pending ] && [ \"\$(cat $B/G/autorestore.count)\" = 0 ] && [ ! -e $B/G/autorestore.wanted ] && ! ls $B/G/autorestore.at.* >/dev/null 2>&1 && grep -q 'nvram phxfb-boot=1' $B/actions.log"
check "and the first boot after it runs all of it" "boot; grep -q 'panel at 120 Hz\\|hz: 120' $B/G/phxboot.log $B/actions.log && grep -q 'frames copied by SDMA' $B/G/phxboot.log && grep -q 'VCN up and handed' $B/G/phxboot.log"

echo "## 7. update_radv.sh: install, then --undo"
setup; mkdir -p "$B/pkg/nvmtl"; echo "newest radv" > "$B/pkg/nvmtl/libvulkan_radeon.dylib"; echo "installed radv" > "$B/GB/nvmtl/libvulkan_radeon.dylib"
sed -e "s|/Users/Shared/gpu|$B/G|g; s|/Users/Shared/nullarc-backup|$B/BK|g; s|/Library/GPUBundles|$B/GB|g" \
    "$R/tools/phxctl/update_radv_strix.sh" > "$B/pkg/update_radv.sh"
PATH=$B/fake:$PATH bash "$B/pkg/update_radv.sh" > "$B/u.txt" 2>&1
check "installed, backup made, pending 'new' with the backup's path" "[ \"\$(radv_now)\" = 'newest radv' ] && [ \"\$(head -1 $B/G/radv.pending)\" = new ] && [ \"\$(cat \"\$(sed -n 2p $B/G/radv.pending)\")\" = 'installed radv' ]"
PATH=$B/fake:$PATH bash "$B/pkg/update_radv.sh" --undo > "$B/u.txt" 2>&1
check "--undo: the installed one back, pending gone" "[ \"\$(radv_now)\" = 'installed radv' ] && [ ! -e $B/G/radv.pending ]"

if [ -x "$FPL" ] && [ -n "$CLIPS" ] && [ -f "$CLIPS/hevc_2160.mp4" ]; then
    echo "## 8. vplay: VCN up (phx-vcn 1) -> VCN; VCN down -> CPU"
    setup; mkdir -p "$B/G/ffmpeg/bin" "$B/G/ffmpeg/lib" "$B/home"
    cc -O2 -shared -fPIC -o "$B/G/ffmpeg/lib/libvulkan.so.1" "$R/tools/vkshim/vkshim.c" -ldl
    { echo '#!/bin/bash'; echo 'export LD_LIBRARY_PATH=$DYLD_LIBRARY_PATH'
      echo "SDL_VIDEODRIVER=offscreen SDL_AUDIODRIVER=dummy exec $FPL \"\$@\""; } > "$B/G/ffmpeg/bin/ffplay"; chmod +x "$B/G/ffmpeg/bin/ffplay"
    sed -e "s|/Users/Shared/gpu|$B/G|g" "$R/tools/phxctl/vplay" > "$B/vplay"
    touch "$B/state/adopted"
    HOME=$B/home PATH=$B/fake:$PATH bash "$B/vplay" "$CLIPS/hevc_2160.mp4" -autoexit -t 3 > /dev/null 2>&1
    check "VCN up: logged as VCN, NV12" "tail -1 $B/home/Library/Logs/vplay.log | grep -q 'hevc_2160.mp4: VCN (NV12 frames), texture NV12'"
    rm -f "$B/state/adopted"
    HOME=$B/home PATH=$B/fake:$PATH bash "$B/vplay" "$CLIPS/hevc_2160.mp4" -autoexit -t 3 > /dev/null 2>&1
    check "VCN down: logged as CPU, IYUV" "tail -1 $B/home/Library/Logs/vplay.log | grep -q 'CPU (VCN not up this boot), texture IYUV'"
    cat "$B/home/Library/Logs/vplay.log"

    echo "## 9. vcn_boot_check.sh after such a boot (VCN held, kept RADV, the player installed)"
    touch "$B/state/adopted"; mkdir -p "$B/stick/nullarc/gpu/nvmtl" "$B/home/gpu/metal" "$B/app/VCN Player.app"
    ln -sf "$CLIPS" "$B/stick/nullarc/video"; cp "$B/GB/nvmtl/libvulkan_radeon.dylib" "$B/stick/nullarc/gpu/nvmtl/"
    printf '#!/bin/bash\necho "results: 4096/4096 correct"\n' > "$B/home/gpu/metal/mtlprobe"; chmod +x "$B/home/gpu/metal/mtlprobe"
    printf '#!/bin/bash\necho "[fake nullarc_logs] tag=$1"\n' > "$B/stick/nullarc/gpu/nullarc_logs.sh"
    echo "VCN up and handed to PhxBringup: video decode for clients" >> "$B/G/phxboot.log"
    echo "vcn: adopt -> 0x0" > "$B/G/logs/vcn-boot.txt"
    printf '#!/bin/bash\necho 15.8.1\n' > "$B/fake/sw_vers"; chmod +x "$B/fake/sw_vers"; rm -f "$B/fake/id"   # (update_radv wanted root; the check refuses it)
    sed -e "s|/Users/Shared/gpu|$B/G|g; s|/Users/Shared/nullarc-backup|$B/BK|g; s|/Library/GPUBundles|$B/GB|g" \
        -e "s|/var/log/phxboot.log|$B/G/phxboot.log|g; s|/usr/local/bin/vplay|$B/vplay|g; s|/Applications/VCN Player.app|$B/app/VCN Player.app|g" \
        "$R/tools/phxctl/vcn_boot_check.sh" > "$B/stick/nullarc/gpu/vcn_boot_check.sh"
    chmod +x "$B/vplay"
    HOME=$B/home PATH=$B/fake:$PATH bash "$B/stick/nullarc/gpu/vcn_boot_check.sh" < /dev/null > "$B/vbc.txt" 2>&1
    grep -E '^   |^==' "$B/vbc.txt" | head -30
    check "boot check: VCN held, RADV kept, 3 Metal runs, 3 vplay runs on VCN, idle numbers" "grep -q 'held by PhxBringup since boot: yes' $B/vbc.txt && grep -q 'not on trial (kept)' $B/vbc.txt && [ \$(grep -c 'mtlprobe .*: rc 0' $B/vbc.txt) = 3 ] && [ \$(grep -c 'vplay.log: .*VCN (NV12 frames)' $B/vbc.txt) = 3 ] && grep -q 'MMHUB flushes (mirrored GPU mappings)' $B/vbc.txt"
fi
echo "boot_bench: $([ $fails = 0 ] && echo PASS || echo "FAILED ($fails)")"
exit $fails
