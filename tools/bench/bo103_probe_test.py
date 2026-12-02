#!/usr/bin/env python3
"""Native diagnostic probe control/transport tests against phxmock, not kernel timing."""
from pathlib import Path
import os
import signal
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix="bo103-probe-", dir="/tmp/opencode") as d:
    exe = str(Path(d) / "probe")
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-DBO103_HOST_TEST", "-DIO_OBJECT_NULL=0",
                    "-Itools/bench/include", "-Isrc/phxbringup", "-Isrc/amd", "tools/mtlprobe/boalloc103.c",
                    "tools/bench/bo103_mock.c", "tools/bench/phxmock.c", "-pthread", "-Wl,--wrap=geteuid",
                    "-Wl,--wrap=IOConnectCallMethod", "-Wl,--wrap=IOConnectCallScalarMethod", "-Wl,--wrap=IOConnectCallStructMethod",
                    "-o", exe], cwd=root, check=True)
    for mode in range(3):
        for path in ("plain", "mapped"):
            for order in ("forward", "reverse"):
                r = subprocess.run([exe, str(mode), path, order], capture_output=True, text=True)
                assert r.returncode == 0, (mode, path, order, r.stdout[-2000:], r.stderr)
                assert sum(l.startswith("sample ") for l in r.stdout.splitlines()) == 96
                assert "profile_restore mode=0 pid=0 ok=1" in r.stdout
                if mode == 2:
                    assert sum(l.startswith("audit_result ") for l in r.stdout.splitlines()) == 12
                print("PASS probe model", mode, path, order)
    for flag in ("BO103_OLD_BUILD", "BO103_FAIL_MAP", "BO103_PROFILE_MISS", "BO103_BUSY", "BO103_UNSTABLE"):
        r = subprocess.run([exe, "1", "mapped", "forward"], env={**os.environ, flag: "1"}, capture_output=True, text=True)
        assert r.returncode != 0, (flag, r.stdout[-1000:])
        if flag in ("BO103_FAIL_MAP", "BO103_PROFILE_MISS", "BO103_UNSTABLE"):
            assert "profile_restore mode=0 pid=0 ok=1" in r.stdout
        print("PASS probe refusal/failure", flag)
    p = subprocess.Popen([exe, "1", "mapped", "forward"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    seen = []
    for line in p.stdout:
        seen.append(line)
        if line.startswith("sample "):
            p.send_signal(signal.SIGTERM)
            break
    out, err = p.communicate(timeout=15)
    assert p.returncode == 143, (p.returncode, out[-1000:], err)
    assert "profile_restore mode=0 pid=0 ok=1" in "".join(seen) + out
    print("PASS probe SIGTERM: finishes current cycle, closes client, restores diagnostics")
