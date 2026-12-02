#!/usr/bin/env python3
"""Exercise real dirty probe flow against test-only transport/sysctl model, not real PFNs."""
from pathlib import Path
import os
import signal
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix="dirty104-probe-", dir="/tmp/opencode") as d:
    exe = str(Path(d) / "probe")
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-DBO104_HOST_TEST", "-DIO_OBJECT_NULL=0",
                    "-Itools/bench/include", "-Isrc/phxbringup", "-Isrc/amd", "tools/mtlprobe/bodirty104.c",
                    "tools/bench/dirty104_mock.c", "tools/bench/phxmock.c", "-pthread", "-Wl,--wrap=geteuid",
                    "-Wl,--wrap=IOConnectCallMethod", "-Wl,--wrap=IOConnectCallScalarMethod", "-Wl,--wrap=IOConnectMapMemory64",
                    "-Wl,--wrap=IOConnectUnmapMemory64", "-o", exe], cwd=root, check=True)
    for flag in (None, "DIRTY104_NO_REUSE", "DIRTY104_PARTIAL", "DIRTY104_NONZERO"):
        for order in ("forward", "reverse"):
            env = {**os.environ, **({flag: "1"} if flag else {})}
            r = subprocess.run([exe, order], env=env, capture_output=True, text=True)
            assert r.returncode == 0, (flag, order, r.stdout[-2000:], r.stderr)
            pairs = [dict(x.split("=", 1) for x in l.split()[1:]) for l in r.stdout.splitlines() if l.startswith("pair ")]
            assert len(pairs) == 96
            for row in pairs:
                n = int(row["previous_pages"])
                expected = 0 if flag == "DIRTY104_NO_REUSE" else n // 2 if flag == "DIRTY104_PARTIAL" else n
                assert int(row["reused_pages"]) == expected
                assert int(row["reused_nonzero"]) == (expected if flag == "DIRTY104_NONZERO" else 0)
            assert "profile_restore mode=0 pid=0 ok=1" in r.stdout
            print("PASS dirty probe", flag or "full-reuse", order)
    for flag in ("DIRTY104_OLD_BUILD", "DIRTY104_BUSY", "DIRTY104_FAIL_MAP", "DIRTY104_FAIL_UNMAP",
                 "DIRTY104_FAIL_FREE", "DIRTY104_REJECT", "DIRTY104_UNSTABLE", "DIRTY104_POSTZERO_BAD", "DIRTY104_REVOKE"):
        r = subprocess.run([exe, "forward"], env={**os.environ, flag: "1"}, capture_output=True, text=True)
        assert r.returncode != 0, (flag, r.stdout[-1500:])
        if flag not in ("DIRTY104_OLD_BUILD", "DIRTY104_BUSY"):
            assert "profile_restore mode=0 pid=0 ok=1" in r.stdout, (flag, r.stdout[-1500:])
        print("PASS dirty probe refusal/failure", flag)
    p = subprocess.Popen([exe, "forward"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    seen = []
    for line in p.stdout:
        seen.append(line)
        if line.startswith("pair "):
            p.send_signal(signal.SIGTERM); break
    out, err = p.communicate(timeout=20)
    assert p.returncode == 143, (p.returncode, out[-1500:], err)
    assert "profile_restore mode=0 pid=0 ok=1" in "".join(seen) + out
    print("PASS dirty probe SIGTERM / mapped-resource cleanup / diagnostic restore")
