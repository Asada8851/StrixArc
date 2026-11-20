# SPDX-License-Identifier: MIT
"""Host-only identity checks for known PhxBringup.kext binaries; no hardware required."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "kext_identity.py"
LIVE_EFI = Path("/home/asada/git/nullarc/EFI-Kexts/PhxBringup.kext/Contents/MacOS/PhxBringup")
R95_LOCAL = Path("/home/asada/git/StrixArc/build/r95/PhxBringup.kext/Contents/MacOS/PhxBringup")
LIVE_EFI_SHA = "04cacc569e1aad8fa385f5240f0981061e51981d09ad483ba25da12462962897"


def setUpModule():
    for path in (LIVE_EFI, R95_LOCAL):
        if not path.is_file():
            raise unittest.SkipTest(f"required kext binary absent: {path}")


class KextIdentityTests(unittest.TestCase):
    def run_probe(self, binary):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), str(binary)],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_live_provenance_binary_is_build_58(self):
        out = self.run_probe(LIVE_EFI)
        self.assertIn(LIVE_EFI_SHA, out)
        self.assertIn("PHX_KEXT_BUILD=58", out)

    def test_local_r95_binary_is_build_53(self):
        out = self.run_probe(R95_LOCAL)
        self.assertIn("PHX_KEXT_BUILD=53", out)
        self.assertNotIn("PHX_KEXT_BUILD=58", out)


if __name__ == "__main__":
    unittest.main()
