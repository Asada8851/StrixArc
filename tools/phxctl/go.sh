#!/bin/bash
# go.sh - every nullarc step on the Mac in one command (no sudo: it asks for the password once):
#   bash /Volumes/<stick>/nullarc/go.sh     (the first run also puts a link on the Desktop: ~/Desktop/nullarc/go.sh)
# The folder is kept current from Linux. go.sh installs whatever in it is newer than what runs (tools, the boot daemon,
# PhxAccel; PhxBringup comes with the stick's EFI) and then either says to reboot or, when everything here is what
# runs, waits for phxboot to finish and runs this round's tests (the file TESTS, one command a line), each of which saves
# its logs on the stick. So: run it; reboot if it says so; run it again.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
G=/Users/Shared/gpu
[ "$(id -u)" != 0 ] || { echo "run it without sudo (it asks for the password itself)"; exit 1; }
say() { echo "== $*"; }
# a link left from another volume (the USB stick, before the folder moved to the boot partition) is pointed here; run
# through the link itself, both sides resolve to the same folder and it stays
REAL=$(cd "$HERE" && pwd -P)
[ -L ~/Desktop/nullarc ] && [ "$(cd ~/Desktop/nullarc 2>/dev/null && pwd -P)" != "$REAL" ] && rm -f ~/Desktop/nullarc
[ -e ~/Desktop/nullarc ] || { ln -s "$REAL" ~/Desktop/nullarc && say "link on the Desktop: ~/Desktop/nullarc"; }
sudo -v || exit 1
( while sleep 50; do sudo -n true 2>/dev/null || exit; done ) >/dev/null 2>&1 & KEEP=$!
trap 'kill $KEEP 2>/dev/null' EXIT
WANT=$(cat "$HERE/BUILD" 2>/dev/null || echo 0)
REBOOT=""
need_reboot() { REBOOT="$REBOOT
   - $*"; }

say "round $(cat "$HERE/ROUND" 2>/dev/null || echo ?): PhxBringup $WANT"
# 1. tools and scripts into ~/gpu
bash "$HERE/install.sh" > /tmp/nullarc-install.log 2>&1 || { cat /tmp/nullarc-install.log; say "STOP: install.sh failed"; exit 1; }
say "tools and scripts in ~/gpu"
# 2. PhxBringup: the stick's EFI carries it
HAVE=$(ioreg -rc PhxBringup -d1 | sed -n 's/.*"phx-build" = \([0-9]*\).*/\1/p' | head -1)
if [ "${HAVE:-0}" -lt "$WANT" ]; then need_reboot "PhxBringup ${HAVE:-not loaded} runs, the stick's EFI has $WANT (boot from the stick)"
else say "PhxBringup $HAVE runs"; fi
# 3. PhxAccel (Aux KC): installed copies are re-signed, so the package binary's checksum is kept in $G/.accel-installed
NEWSUM=$(shasum "$HERE/metal/PhxAccel.kext/Contents/MacOS/PhxAccel" | cut -d' ' -f1)
if [ "$(cat $G/.accel-installed 2>/dev/null)" != "$NEWSUM" ]; then
    say "PhxAccel: installing this folder's build"
    sudo bash "$HERE/update_accel.sh" | tail -3
    if [ "${PIPESTATUS[0]}" = 0 ] && echo "$NEWSUM" | sudo tee $G/.accel-installed >/dev/null; then need_reboot "PhxAccel updated (Aux KC)"
    else say "STOP: update_accel.sh failed (above)"; exit 1; fi
else say "PhxAccel is this folder's build"; fi
# 3b. the Metal plugin's binary: the installed copy is re-signed too, so its package checksum is kept in $G/.plugin-installed
if [ -f "$HERE/metal/NVMTLDriver" ] && [ -f "$HERE/update_plugin.sh" ]; then
    PSUM=$(shasum "$HERE/metal/NVMTLDriver" | cut -d' ' -f1)
    if [ "$(cat $G/.plugin-installed 2>/dev/null)" != "$PSUM" ]; then
        # its self-test first (gpu/surfkeep_test: the wrapper tables against this Mac's Foundation); the output goes to the stick
        if [ -f "$HERE/gpu/surfkeep_test" ]; then   # run from a copy: the stick's file system may not keep the x bit
            ST=/tmp/surfkeep_test.txt; cp "$HERE/gpu/surfkeep_test" /tmp/surfkeep_test && chmod +x /tmp/surfkeep_test
            xattr -d com.apple.quarantine /tmp/surfkeep_test 2>/dev/null; /tmp/surfkeep_test > $ST 2>&1; rc=$?
            mkdir -p "$HERE/../nullarc_logs" 2>/dev/null && cp $ST "$HERE/../nullarc_logs/$(date '+%Y%m%d-%H%M%S')-surfkeep_test.txt" 2>/dev/null
            grep -E '^FAIL|^   [0-9]+ inserts' $ST
            [ $rc = 0 ] || { say "STOP: the plugin's self-test failed (above; saved on the stick): the installed plugin stays"; exit 1; }
            say "plugin self-test passed"
        fi
        say "Metal plugin: installing this folder's build"
        sudo bash "$HERE/update_plugin.sh" | tail -2
        if [ "${PIPESTATUS[0]}" = 0 ] && echo "$PSUM" | sudo tee $G/.plugin-installed >/dev/null; then need_reboot "Metal plugin updated (WindowServer loads it at boot)"
        else say "STOP: update_plugin.sh failed (above)"; exit 1; fi
    else say "Metal plugin is this folder's build"; fi
fi
# 3c. the RADV the plugin runs on (gpu/nvmtl): on trial at the next boot, phxboot keeps it or puts the previous one back;
# the installed copy is re-signed, so the package's checksum is kept in $G/.radv-installed
if [ -f "$HERE/gpu/nvmtl/libvulkan_radeon.dylib" ] && [ -f "$HERE/gpu/update_radv.sh" ]; then
    RSUM=$(shasum "$HERE/gpu/nvmtl/libvulkan_radeon.dylib" | cut -d' ' -f1)
    if [ "$(cat $G/.radv-installed 2>/dev/null)" != "$RSUM" ]; then
        say "RADV: installing this folder's build"
        sudo bash "$HERE/gpu/update_radv.sh" | tail -2
        if [ "${PIPESTATUS[0]}" = 0 ] && echo "$RSUM" | sudo tee $G/.radv-installed >/dev/null; then need_reboot "RADV updated (WindowServer loads it at boot)"
        else say "STOP: update_radv.sh failed (above)"; exit 1; fi
    else say "RADV is this folder's build$([ -e $G/radv.pending ] && echo ', on trial until WindowServer'"'"'s watch passes')"; fi
fi
# 3d. the everyday player (gpu/ffmpeg, vplay, VCN Player.app): no reboot; the checksum of ffplay + vplay kept in
# $G/.player-installed
if [ -f "$HERE/gpu/ffmpeg/bin/ffplay" ] && [ -f "$HERE/gpu/install_player.sh" ]; then
    PLSUM=$(cat "$HERE/gpu/ffmpeg/bin/ffplay" "$HERE/gpu/vplay" "$HERE/gpu/ffmpeg/lib/libavcodec.62.dylib" 2>/dev/null | shasum | cut -d' ' -f1)
    if [ "$(cat $G/.player-installed 2>/dev/null)" != "$PLSUM" ]; then
        say "player: installing this folder's ffplay, vplay and VCN Player.app"
        sudo bash "$HERE/gpu/install_player.sh" | tail -2
        if [ "${PIPESTATUS[0]}" = 0 ]; then echo "$PLSUM" | sudo tee $G/.player-installed >/dev/null
        else say "STOP: install_player.sh failed (above)"; exit 1; fi
    else say "player is this folder's build"; fi
fi
# 4. the boot daemon and the scripts it runs; also the way back from phxboot's kill switch
changed=""
for f in phxboot.sh full.sh bringup5.sh nullarc_logs.sh; do cmp -s "$HERE/gpu/$f" "$G/$f" || changed="$changed $f"; done
cmp -s "$HERE/gpu/phxctl/mesboot" "$G/phxctl/mesboot" || changed="$changed mesboot"
cmp -s "$HERE/gpu/local.phxboot.plist" /Library/LaunchDaemons/local.phxboot.plist || changed="$changed plist"
OFF=""; [ -e $G/phxboot-off ] && OFF=1
if [ -n "$changed" ] || [ -n "$OFF" ]; then
    say "boot daemon:${changed:+ new$changed}${OFF:+ (kill switch was set: cleared)}; WindowServer on the GPU"
    sudo bash "$HERE/install_boot.sh" | tail -1 && sudo bash "$HERE/install_boot.sh" --windowserver --force | tail -1 ||
        { say "STOP: install_boot.sh failed"; exit 1; }
    # the boot daemon's files only matter at the next boot: a reboot is needed now only when the GPU was off
    [ -n "$OFF" ] && need_reboot "the kill switch was set (the GPU is off this boot)"
else say "boot daemon is this folder's"; fi
# 5. 120 Hz at boot ($G/phxboot-120, phxboot switches the panel before WindowServer opens it): turned on once for a round
# whose folder has the file HZ120; phxboot removes it after a failed switch, and go.sh does not put it back that round
ROUND=$(cat "$HERE/ROUND" 2>/dev/null || echo 0)
if [ -f "$HERE/HZ120" ] && [ "$(cat $G/.hz120-round 2>/dev/null)" != "$ROUND" ]; then
    sudo touch $G/phxboot-120 && echo "$ROUND" | sudo tee $G/.hz120-round >/dev/null
    say "120 Hz at boot: on (sudo rm $G/phxboot-120 turns it off)"
fi
# 5a. after a crash turned things off: restore_gpu.sh once for a round folder that has the file RESTORE (the GPU, M2,
# 120 Hz, SDMA copies, VCN at boot back on for the next boot, autorestore on from then)
if [ -f "$HERE/RESTORE" ] && [ -f "$HERE/gpu/restore_gpu.sh" ] && [ "$(cat $G/.restore-round 2>/dev/null)" != "$ROUND" ]; then
    sudo bash "$HERE/gpu/restore_gpu.sh" --no-reboot | head -1 && echo "$ROUND" | sudo tee $G/.restore-round >/dev/null
    say "restored for the next boot: GPU, WindowServer on it, 120 Hz, SDMA copies, VCN; autorestore on"
fi
ioreg -rc PhxAMDFB -d0 | grep -q PhxAMDFB || { [ -e $G/phxboot-m2 ] && need_reboot "WindowServer on the GPU is on, this boot is on the firmware framebuffer"; }
[ -e $G/phxboot-gpucopy ] && [ "$(sysctl -n debug.phxscanout_state 2>/dev/null)" != on ] && [ ! -e /var/db/phxboot.pending ] &&
    need_reboot "SDMA copies at boot are on, this boot copies frames with the CPU"
# 5b. VCN at boot ($G/phxboot-vcn): turned on once for a round whose folder has the file VCNBOOT; phxboot removes it
# after a boot that hung bringing VCN up, and go.sh does not put it back that round
if [ -f "$HERE/VCNBOOT" ] && [ "$(cat $G/.vcnboot-round 2>/dev/null)" != "$ROUND" ]; then
    sudo touch $G/phxboot-vcn && echo "$ROUND" | sudo tee $G/.vcnboot-round >/dev/null
    say "VCN at boot: on (sudo rm $G/phxboot-vcn turns it off)"
fi
# (phxboot brings VCN up at its end, after WindowServer's watch: judged only once its mark is gone)
[ -e $G/phxboot-vcn ] && [ ! -e /var/db/phxboot.pending ] && ! ioreg -rc PhxBringup -d1 | grep -q '"phx-vcn" = 1' &&
    need_reboot "VCN at boot is on, VCN is not up this boot (/Users/Shared/gpu/logs/vcn-boot.txt)"
# 5c. KIQ SET_RESOURCES at bring-up ($G/phxboot-setres, the F1 fix candidate): turned on once for a round whose folder
# has the file SETRES; phxboot removes it after a boot that did not get through, and go.sh does not put it back that
# round. phxboot writes the boot's time to $G/setres.boot when it sent it: another time means this boot ran without.
if [ -f "$HERE/SETRES" ] && [ "$(cat $G/.setres-round 2>/dev/null)" != "$ROUND" ]; then
    sudo touch $G/phxboot-setres && echo "$ROUND" | sudo tee $G/.setres-round >/dev/null
    say "KIQ SET_RESOURCES at bring-up: on (sudo rm $G/phxboot-setres turns it off)"
fi
# 5d. WindowServer's composite marks at boot ($G/phxboot-surfmark, W4): turned on once for a round whose folder has the file
# SURFMARK; phxboot removes it after a boot that froze soon after them, and go.sh does not put it back that round
if [ -f "$HERE/SURFMARK" ] && [ "$(cat $G/.surfmark-round 2>/dev/null)" != "$ROUND" ]; then
    sudo touch $G/phxboot-surfmark && echo "$ROUND" | sudo tee $G/.surfmark-round >/dev/null
    say "composite marks at boot: on from the next boot (sudo rm $G/phxboot-surfmark turns them off)"
    [ "$(sysctl -n debug.phx_surfmark 2>/dev/null)" = 1 ] || need_reboot "composite marks at boot are on, this boot runs without them"
fi
BOOTSEC=$(sysctl -n kern.boottime | sed -n 's/^{ sec = \([0-9]*\),.*/\1/p')
[ -e $G/phxboot-setres ] && { s=$(cat $G/setres.boot 2>/dev/null || echo 0); [ "${s:-0}" -lt "${BOOTSEC:-0}" ]; } &&
    need_reboot "KIQ SET_RESOURCES at bring-up is on, this boot's bring-up ran without it"
HZNOW=$(ioreg -rc PhxAMDFB -d1 | sed -n 's/.*"PhxFBRefreshMilliHz" = \([0-9]*\).*/\1/p' | head -1)
[ -e $G/phxboot-120 ] && [ "${HZNOW:-0}" != 120000 ] && need_reboot "120 Hz at boot is on, the panel runs at ${HZNOW:-?} mHz this boot"
ioreg -rc NMXAccel -d0 | grep -q NMXAccel || need_reboot "the GPU is not up this boot (/var/log/phxboot.log: $(tail -1 /var/log/phxboot.log))"

# phxboot is through its bring-up and WindowServer watch once its mark is gone, and through the SDMA minute once that
# one is gone too (its hang watcher then runs on for good, so the process itself never ends)
phxboot_settled() { [ ! -e /var/db/phxboot.pending ] && [ ! -e $G/gpucopy.pending ]; }
wait_phxboot() {
    local i
    for i in $(seq 1 60); do phxboot_settled && return 0; [ $i = 1 ] && say "waiting for phxboot to finish its watches (up to 5 min)"; sleep 5; done
    return 1
}
if [ -n "$REBOOT" ]; then
    say "a reboot is needed:$REBOOT"
    pgrep -qf "$G/phxboot.sh" && ! phxboot_settled && wait_phxboot
    printf '== reboot now (from the stick)? [Y/n] '; read -r a
    case "$a" in n|N) say "then reboot later and run go.sh again" ;; *) sudo shutdown -r now ;; esac
    exit 0
fi

# 6. everything here runs: wait for this boot's phxboot (SDMA comes on at its end, ~2.5 min after boot), then the tests
wait_phxboot || say "phxboot has not finished in 5 min: testing anyway"
say "phxboot: $(grep -E '^(SDMA:|frames copied|done)' /var/log/phxboot.log | tail -2 | tr '\n' ' ')"
[ -f "$HERE/NOTE" ] && { echo; cat "$HERE/NOTE"; echo; }
while IFS= read -r t; do
    case "$t" in ''|'#'*) continue ;; esac
    say "test: $t"
    eval "bash \"$HERE/\"$t" < /dev/tty
done < "$HERE/TESTS"
say "done: logs are on the stick (nullarc_logs/)"
