#!/bin/sh
# test_names: names one kext looks up in another, checked against the other's sources (run from the repo root by make test).
# PhxBringup passes WindowServer's composite marks to PhxAccel by its class name and platform function: build 46 looked
# for "NVAccel", the name in NullMoth's sources, while PhxAccel registers that class as NMXAccel - no mark ever arrived.
set -u
fails=0
check() { if eval "$2"; then echo "PASS: $1"; else echo "FAIL: $1"; fails=$((fails + 1)); fi; }
cls=$(sed -n 's/^#define PHX_ACCEL_CLASS "\(.*\)"/\1/p' src/phxbringup/PhxBringup.cpp)
check "PhxBringup's PHX_ACCEL_CLASS ($cls) is an IOClass in PhxAccel's Info.plist" "[ -n '$cls' ] && grep -q '<key>IOClass</key><string>$cls</string>' src/phxaccel/Info.plist"
check "... and the name NVAccel is compiled as in PhxAccel" "grep -Eq '^#define NVAccel +$cls\$' src/phxaccel/accel/nmx_accel_names.h"
check "that class answers the platform function PhxBringup calls (NVACCEL_SS_FN)" "grep -q 'NVAccel::callPlatformFunction' src/phxaccel/accel/nvrm-accel.cpp && grep -q 'isEqualTo(NVACCEL_SS_FN)' src/phxaccel/accel/nvrm-accel.cpp && grep -q 'withCStringNoCopy(NVACCEL_SS_FN)' src/phxbringup/PhxBringup.cpp"
[ $fails = 0 ] && echo "test_names: all passed"
exit $fails
