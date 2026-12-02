#!/bin/bash
# restore_gpu.sh: everything the fail-safes turned off after a crash, back on for the next boot - the GPU itself (the
# kill switch), WindowServer on the GPU (M2: $G/phxboot-m2 + NVRAM phxfb-boot), 120 Hz ($G/phxboot-120), SDMA copies
# ($G/phxboot-gpucopy), VCN at boot ($G/phxboot-vcn) - and autorestore on ($G/phxboot-autorestore): from then on phxboot
# turns on again by itself what a fail-safe turns off, for the boot after the next one that gets far enough, at most
# twice in a row and once a day per thing (a hang that keeps coming back still ends with those things off and a Mac
# that boots).
#   bash restore_gpu.sh           all of it on for the next boot (asks for the password, then whether to reboot)
#   bash restore_gpu.sh --status  what is on and what phxboot did lately
#   bash restore_gpu.sh --no-autorestore   only autorestore off (the fail-safes then stay as they leave things)
#   (go.sh runs it once for a round folder that has the file RESTORE, with --no-reboot)
set -u
G=/Users/Shared/gpu
MODE=${1:-restore}
status() {
    echo "== $(date '+%F %T') flags in $G:"
    for f in phxboot-off phxboot-m2 phxboot-120 phxboot-gpucopy phxboot-vcn phxboot-autorestore; do
        printf '   %-22s %s\n' "$f" "$([ -e $G/$f ] && echo set || echo -)"; done
    echo "   NVRAM phxfb-boot:      $(nvram phxfb-boot 2>/dev/null | awk '{print $2}' || echo -)"
    echo "   autorestore attempts in a row: $(cat $G/autorestore.count 2>/dev/null || echo 0); waiting to come back: $(tr '\n' ' ' < $G/autorestore.wanted 2>/dev/null)"
    for f in $G/autorestore.at.*; do [ -f "$f" ] || continue
        echo "   turned back on by autorestore $(( ($(date +%s) - $(cat "$f")) / 60 )) min ago (fails again within a day: stays off): ${f##*.}"; done
    echo "   this boot: panel $(ioreg -rc PhxAMDFB -d1 | sed -n 's/.*"PhxFBRefreshMilliHz" = \([0-9]*\).*/\1/p' | head -1) mHz, PhxAMDFB on the panel: $(ioreg -rc PhxAMDFB -d0 | grep -q PhxAMDFB && echo yes || echo no), SDMA copies $(sysctl -n debug.phxscanout_state 2>/dev/null || echo -)"
    echo "== /var/log/phxboot.log, last boots:"
    grep -E '^== |off|120 Hz|SDMA|M2|kill|autorestore|WindowServer pid|VCN|RADV' /var/log/phxboot.log 2>/dev/null | tail -14 | sed 's/^/   /'
}
if [ "$MODE" = --status ]; then status; exit 0; fi
[ "$(id -u)" = 0 ] || exec sudo bash "$0" "$@"
[ -f /Library/LaunchDaemons/local.phxboot.plist ] || echo "!! the boot daemon is not installed (go.sh / install_boot.sh): nothing brings the GPU up at boot"
if [ "$MODE" = --no-autorestore ]; then
    rm -f $G/phxboot-autorestore $G/autorestore.wanted $G/autorestore.count $G/autorestore.at.*; sync; echo "autorestore off"; exit 0
fi
mkdir -p $G
# the marks a hang leaves, and the kill switch: the next boot starts clean
rm -f $G/phxboot-off /var/db/phxboot.pending $G/hz120.pending $G/gpucopy.pending $G/vcn.pending
touch $G/phxboot-m2 $G/phxboot-120 $G/phxboot-gpucopy $G/phxboot-vcn $G/phxboot-autorestore
rm -f $G/autorestore.wanted $G/autorestore.at.*; echo 0 > $G/autorestore.count   # by hand: every thing gets its day again
nvram phxfb-boot=1 || echo "!! NVRAM phxfb-boot could not be set"
sync
echo "== on for the next boot: the GPU, WindowServer on the GPU, 120 Hz, SDMA copies, VCN at boot; autorestore on"
status
if [ "${1:-}" != --no-reboot ] && [ "${2:-}" != --no-reboot ] && { : > /dev/tty; } 2>/dev/null; then
    printf '== reboot now? [y/N] ' > /dev/tty; read -r a < /dev/tty
    case "$a" in y|Y) shutdown -r now ;; *) echo "then at the next reboot" ;; esac
fi
