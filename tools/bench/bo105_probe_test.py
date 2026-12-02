#!/usr/bin/env python3
"""Real native probe with modeled transport/counters, not hardware timing/zeroing evidence."""
from pathlib import Path
import os
import signal
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix="bo105-probe-", dir="/tmp/opencode") as d:
    exe = str(Path(d) / "probe")
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-DBO105_HOST_TEST", "-DIO_OBJECT_NULL=0",
                    "-Itools/bench/include", "-Isrc/phxbringup", "-Isrc/amd", "tools/mtlprobe/bozero105.c",
                    "tools/bench/bo105_mock.c", "tools/bench/phxmock.c", "-pthread", "-Wl,--wrap=geteuid",
                    "-Wl,--wrap=IOConnectCallMethod", "-Wl,--wrap=IOConnectCallScalarMethod", "-Wl,--wrap=IOConnectMapMemory64",
                    "-Wl,--wrap=IOConnectUnmapMemory64", "-o", exe], cwd=root, check=True)
    for policy in ("legacy", "check"):
        for order in ("forward", "reverse"):
            for poison in (False, True):
                env = {**os.environ, **({"BO105_FACTORY_NONZERO": "1"} if poison else {})}
                r = subprocess.run([exe, policy, order], env=env, capture_output=True, text=True)
                assert r.returncode == 0, (policy, order, poison, r.stdout[-1800:], r.stderr)
                samples = [line for line in r.stdout.splitlines() if line.startswith("sample ")]
                assert len(samples) == 80 and sum("warmup=0" in s for s in samples) == 64
                assert "DONE samples=80 expected=80 result=0 close_kr=0x0 stopped=0" in r.stdout
                assert "controls_restore zero=0 mode=0 pid=0 ok=1" in r.stdout
                print("PASS zero105 native model", policy, order, "fallback" if poison else "zero")
    for flag in ("BO105_KERNEL_BAD", "BO105_BUSY", "BO105_OLD_BUILD", "BO105_REVOKE", "BO105_UNSTABLE",
                 "BO105_DROPPED", "BO105_BAD_COUNTS", "BO105_FAIL_CREATE", "BO105_FAIL_MAP", "BO105_FAIL_UNMAP", "BO105_FAIL_FREE", "BO105_POSTZERO_BAD"):
        r = subprocess.run([exe, "check", "forward"], env={**os.environ, flag: "1"}, capture_output=True, text=True)
        assert r.returncode != 0, (flag, r.stdout[-1500:])
        if flag not in ("BO105_KERNEL_BAD", "BO105_BUSY", "BO105_OLD_BUILD"):
            assert "controls_restore zero=0 mode=0 pid=0 ok=1" in r.stdout, (flag, r.stdout[-1500:], r.stderr)
        print("PASS zero105 refusal/failure", flag)
    p = subprocess.Popen([exe, "check", "forward"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    seen=[]
    for line in p.stdout:
        seen.append(line)
        if line.startswith("sample "): p.send_signal(signal.SIGTERM); break
    out, err=p.communicate(timeout=20)
    assert p.returncode==143 and "controls_restore zero=0 mode=0 pid=0 ok=1" in ''.join(seen)+out, (p.returncode,out[-1500:],err)
    print("PASS zero105 SIGTERM cleanup")
