#!/bin/bash
# Cross-builds PhxBringup.kext, PhxAccel.kext, mesboot and the test clients for macOS x86_64 on Linux.
# usage: tools/cross/build-macos.sh <toolchain env.sh> [out dir]
#
# The toolchain env.sh exports PATH/LD_LIBRARY_PATH for clang + ld64.lld, SDKROOT (MacOSX15.5.sdk), MKSDK
# (acidanthera/MacKernelSDK) and LD64 (cctools-port ld64, the only linker that writes MH_KEXT_BUNDLE).
# Without libtapi that ld64 cannot read the SDK's .tbd stubs, so user tools link with ld64.lld instead.
#
# Two things upstream clang does differently from Apple's, both checked against the kext Xcode built:
#  - global destructors become a __cxa_atexit registration even under -mkernel; the kernel has no __cxa_atexit, so
#    PhxBringup.cpp carries its own and runs the destructors from __mod_term_func (undefined symbols then match);
#  - -fno-use-cxa-atexit is passed explicitly (Apple's driver implies it for kexts).
set -eu
ENV=${1:?usage: build-macos.sh <toolchain env.sh> [out dir]}
. "$ENV"
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${2:-$ROOT/build/macos}
OBJ=$OUT/obj
rm -rf "$OUT"; mkdir -p "$OBJ" "$OUT/PhxBringup.kext/Contents/MacOS"

K="$ROOT/src/phxbringup"
KCF="-target x86_64-apple-macos11.0 -mkernel -fno-builtin -fno-common -nostdinc -fno-use-cxa-atexit
  -fno-asynchronous-unwind-tables -I$MKSDK/Headers -I$ROOT/src/amd -DKERNEL -DKERNEL_PRIVATE -DDRIVER_PRIVATE
  -DAPPLE -DNeXT -Os -Wall"
clang -x c $KCF -c "$K/kmod_info.c" -o "$OBJ/kmod_info.o"
clang++ $KCF -std=c++17 -fapple-kext -fno-rtti -fno-exceptions -c "$K/PhxBringup.cpp" -o "$OBJ/PhxBringup.o"
"$LD64" -arch x86_64 -macos_version_min 11.0 -kext -L"$MKSDK/Library/x86_64" -lkmod \
    "$OBJ/kmod_info.o" "$OBJ/PhxBringup.o" -o "$OUT/PhxBringup.kext/Contents/MacOS/PhxBringup" 2>&1 |
    grep -v "directory not found for option '-F" || true
cp "$K/Info.plist" "$OUT/PhxBringup.kext/Contents/Info.plist"
if x86_64-apple-darwin-nm -u "$OUT/PhxBringup.kext/Contents/MacOS/PhxBringup" | grep -q '___cxa_atexit'; then
    echo "kext still imports __cxa_atexit: it would not load"; exit 1
fi

# PhxAccel for macOS 15 (no NM_TAHOE; src/phxaccel/build.sh is the native Tahoe build). Checked against the binary
# setup_metal.sh installed on the 880M: the same strings and symbols, but for __cxa_atexit (kext_atexit.cpp) and the
# fortified strlcpy upstream clang picks by default (-D_FORTIFY_SOURCE=0).
A="$ROOT/src/phxaccel"
mkdir -p "$OUT/PhxAccel.kext/Contents/MacOS"
ACF="$KCF -O2 -std=c++17 -fapple-kext -fno-rtti -fno-exceptions -D_FORTIFY_SOURCE=0 -I$A -Wno-unused-parameter
  -Wno-inconsistent-missing-override -Wno-unused-function -Wno-unused-variable"
clang++ $ACF -I"$A/accel" -I"$A/accel/iofam" -I"$A/accel/re" -DNMX_ACCEL -DPHX_FB -c "$A/accel/nvrm-accel.cpp" -o "$OBJ/accel.o"
clang++ $ACF -c "$A/accel/phxfb.cpp" -o "$OBJ/phxfb.o"
clang++ $ACF -c "$A/accel/phxagdc.cpp" -o "$OBJ/phxagdc.o"
clang++ $ACF -c "$A/accel/kext_atexit.cpp" -o "$OBJ/kext_atexit.o"
"$LD64" -arch x86_64 -macos_version_min 11.0 -kext -L"$MKSDK/Library/x86_64" -lkmod \
    "$OBJ/accel.o" "$OBJ/phxfb.o" "$OBJ/phxagdc.o" "$OBJ/kext_atexit.o" -o "$OUT/PhxAccel.kext/Contents/MacOS/PhxAccel" 2>&1 |
    grep -v "directory not found for option '-F" || true
cp "$A/Info.plist" "$OUT/PhxAccel.kext/Contents/Info.plist"
if x86_64-apple-darwin-nm -u "$OUT/PhxAccel.kext/Contents/MacOS/PhxAccel" | grep -q -E '___cxa_atexit|_chk$'; then
    echo "PhxAccel imports __cxa_atexit or a fortified libc call: it would not load"; exit 1
fi

UCF="-target x86_64-apple-macos12.0 -isysroot $SDKROOT -fuse-ld=lld -Wl,-adhoc_codesign -O2 -Wall"
clang $UCF -I"$ROOT/src/amd" "$ROOT/tools/phxctl/mesboot.c" -framework IOKit -framework CoreFoundation \
    -o "$OUT/mesboot"
# test clients: yuvprobe (YUV surfaces through the Metal plugin), vcnjob (VCN jobs through PhxBringup 42+)
clang $UCF -fobjc-arc "$ROOT/tools/yuvprobe/yuvprobe.m" -framework Foundation -framework Metal -framework CoreVideo \
    -framework IOSurface -framework CoreMedia -framework AVFoundation -framework VideoToolbox -framework QuartzCore \
    -framework AppKit -framework CoreAudio -o "$OUT/yuvprobe"
clang $UCF -I"$ROOT/src/phxbringup" -I"$ROOT/src/amd" "$ROOT/tools/vcnjob/vcnjob.c" -framework IOKit -o "$OUT/vcnjob"
# hostimport_probe: which kinds of memory PhxBringup takes as a host import (W0b)
clang $UCF -I"$ROOT/src/phxbringup" "$ROOT/tools/hostimport_probe/hostimport_probe.c" -framework IOKit -framework IOSurface \
    -framework CoreFoundation -o "$OUT/hostimport_probe"
# fpsanim: the moving square ws_perf and fps_check count frames of (timer or display-link paced; availability.c: its
# @available needs the runtime call upstream clang does not bring)
clang $UCF -fobjc-arc "$ROOT/tools/fpsanim/fpsanim.m" "$ROOT/tools/cross/availability.c" -framework Cocoa -framework QuartzCore -o "$OUT/fpsanim"
# uiauto: the input events ws_perf repeats (a Launchpad folder opened and closed)
clang $UCF "$ROOT/tools/uiauto/uiauto.c" -framework ApplicationServices -o "$OUT/uiauto"
# surfkeep_test: the plugin's IOSurface wrapper tables against Foundation (go.sh runs it before installing a plugin build)
clang $UCF -fobjc-arc -I"$ROOT/src/nmplugin" "$ROOT/tests/surfkeep/surfkeep_test.m" -framework Foundation -framework IOSurface \
    -o "$OUT/surfkeep_test"
# vkvideo: RADV's Vulkan Video decode without a loader; the Vulkan headers come from the build host (vulkan-headers),
# only those two directories, next to the macOS SDK
VKH=$OBJ/vkinclude; mkdir -p "$VKH"
for d in vulkan vk_video; do [ -d /usr/include/$d ] && ln -sfn /usr/include/$d "$VKH/$d"; done
if [ -e "$VKH/vulkan/vulkan.h" ]; then clang $UCF -I"$VKH" "$ROOT/tools/vkvideo/vkvideo.c" -o "$OUT/vkvideo"
else echo "no /usr/include/vulkan: vkvideo not built"; fi
echo "built: $OUT/PhxBringup.kext $OUT/PhxAccel.kext $OUT/mesboot $OUT/yuvprobe $OUT/vcnjob $OUT/hostimport_probe $OUT/surfkeep_test $OUT/uiauto $OUT/fpsanim $OUT/vkvideo"
