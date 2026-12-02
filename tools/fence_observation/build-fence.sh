#!/bin/bash
# Cross-build the macOS-side tools for the variant-A fence observation.
# usage: tools/fence_observation/build-fence.sh [toolchain-env.sh] [out-dir]
set -eu
ENV=${1:-/home/asada/opt/nullarc-cross/env.sh}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${2:-$ROOT/tools/fence_observation/dist}
mkdir -p "$OUT"
. "$ENV"
CFLAGS="-target x86_64-apple-macos12.0 -isysroot $SDKROOT -fuse-ld=lld -Wl,-adhoc_codesign -O2 -Wall"
clang $CFLAGS -I"$ROOT/src/amd" "$ROOT/tools/phxctl/mesboot.c" \
    -framework IOKit -framework CoreFoundation -o "$OUT/mesboot"
clang $CFLAGS "$ROOT/tools/fence_observation/fence_read.c" \
    -framework IOKit -framework CoreFoundation -o "$OUT/fence_read"
chmod +x "$OUT/mesboot" "$OUT/fence_read"
shasum -a 256 "$OUT/mesboot" "$OUT/fence_read"
echo "built: $OUT/mesboot $OUT/fence_read"
