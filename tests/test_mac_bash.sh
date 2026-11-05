#!/bin/sh
# test_mac_bash: the scripts that run on the Mac parse under its bash, 3.2.57 (~/opt/nullarc-cross/bash-3.2, see
# tools/bench/ws_perf_bench.sh; skipped without it). Round 84's case inside $() did not, and Linux's bash never said so.
B=${WS_BENCH_BASH:-$HOME/opt/nullarc-cross/bash-3.2/bin/bash}
[ -x "$B" ] || { echo "test_mac_bash: skipped (no $B)"; exit 0; }
fails=0
for f in tools/phxctl/*.sh; do "$B" -n "$f" || { echo "FAIL: $f"; fails=$((fails + 1)); }; done
[ $fails = 0 ] && echo "test_mac_bash: all passed"
exit $fails
