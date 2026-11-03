#!/bin/bash
# caches_aside.sh: every on-disk cache of the Metal plugin moved aside (not deleted), so the next start of each process
# begins without them - translated shaders (aircache, spvcache: shared by every plugin build with the same translator),
# lowered shaders and pipeline files (W2b), Mesa's cache folder. After the night of 2026-11-02 the GPU hung ~40 s after
# every login whatever kext and plugin ran: a damaged cache entry that every build reads is one of the things left.
#   sudo bash caches_aside.sh            move them to /Users/Shared/nvmtl-caches-aside-<time> (the log lists each one)
#   sudo bash <that folder>/put_back.sh  put them back where they were
# Log: on the USB stick (nullarc_logs/<time>-caches_aside.txt) when run from it, else in the aside folder.
set -u
[ "$(id -u)" = 0 ] || [ -n "${CACHES_ROOT:-}" ] || exec sudo bash "$0" "$@"
HERE=$(cd "$(dirname "$0")" && pwd)
R=${CACHES_ROOT:-}   # the bench runs it over a fake file system
STAMP=$(date '+%Y%m%d-%H%M%S')
A=$R/Users/Shared/nvmtl-caches-aside-$STAMP
mkdir -p "$A" || exit 1
LOG=$A/caches_aside.txt
[ -d "$HERE/../../nullarc_logs" ] && LOG=$HERE/../../nullarc_logs/$STAMP-caches_aside.txt
echo "== $(date '+%F %T') caches_aside -> $A" | tee "$LOG"
echo '#!/bin/bash' > "$A/put_back.sh"; echo 'set -u' >> "$A/put_back.sh"
n=0
take() {   # take <path>: moved into the aside folder under a numbered name, with its way back
    local p=$1 dst
    [ -e "$p" ] || return 0
    n=$((n + 1)); dst=$A/$n-$(echo "${p#$R}" | tr '/' '_')
    if mv "$p" "$dst"; then
        echo "   moved $(du -sk "$dst" 2>/dev/null | cut -f1) KB: ${p#$R}" | tee -a "$LOG"
        printf 'mkdir -p "%s" && mv "%s" "%s"\n' "$(dirname "$p")" "$dst" "$p" >> "$A/put_back.sh"
    else echo "   COULD NOT MOVE ${p#$R}" | tee -a "$LOG"; fi
}
for d in "$R"/Library/GPUBundles/nvmtl/aircache "$R"/Library/GPUBundles/nvmtl/spvcache; do take "$d"; done
for d in "$R"/Users/*/Library/Caches/nvmtl "$R"/var/root/Library/Caches/nvmtl; do take "$d"; done
# per-user folders of every account, WindowServer's (_windowserver) included: C (caches) and T (temporary)
for d in "$R"/private/var/folders/*/*/C "$R"/private/var/folders/*/*/T; do
    [ -d "$d" ] || continue
    while IFS= read -r p; do take "$p"; done < <(find "$d" -maxdepth 3 \( -name 'nvmtl' -o -name 'nvmtl-mesa' -o -name 'nvmtl-pcache-*.bin*' \) 2>/dev/null)
done
chmod +x "$A/put_back.sh"
echo "== $n moved; back: sudo bash $A/put_back.sh" | tee -a "$LOG"
[ "$LOG" != "$A/caches_aside.txt" ] && cp "$LOG" "$A/caches_aside.txt"
sync
