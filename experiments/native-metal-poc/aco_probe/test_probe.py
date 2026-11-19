"""GPU-free tests of the probe's failure/reporting behavior, not ACO codegen."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("probe_aco", ROOT / "scripts/probe_aco.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProbeTests(unittest.TestCase):
    def test_nonzero_exit_is_not_success(self):
        result = probe.run([sys.executable, "-c", "print('real failure'); raise SystemExit(7)"], 5)
        self.assertEqual(result["returncode"], 7)
        self.assertIn("real failure", result["output"])
        self.assertGreaterEqual(result["elapsed_seconds"], 0)

    def test_missing_executable_is_reported(self):
        result = probe.run([str(ROOT / "build/aco-nonexistent-command")], 5)
        self.assertIsNone(result["returncode"])
        self.assertIn("error", result)

    def test_timeout_and_output_bound(self):
        (ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="aco-tests-", dir=ROOT / "build") as tmp:
            path = Path(tmp) / "log.txt"
            result = probe.run([sys.executable, "-c",
                                "import time; print('x'*20000, flush=True); time.sleep(10)"], 0.5, path)
            self.assertTrue(result["timed_out"])
            self.assertNotEqual(result["returncode"], 0)
            self.assertTrue(result["output_truncated"])
            self.assertLessEqual(len(result["output"]), probe.TAIL_BYTES)

    def test_pin_mismatch_blocks_before_meson(self):
        (ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="aco-tests-", dir=ROOT / "build") as tmp:
            def fake_run(argv, timeout, log_path=None):
                self.assertNotEqual(argv[0], "meson")
                output = "wrong-sha\n" if "rev-parse" in argv else ""
                return {"returncode": 0, "output": output, "elapsed_seconds": 0}

            with mock.patch.object(probe, "EVIDENCE", Path(tmp)), \
                 mock.patch.object(probe, "run", side_effect=fake_run), \
                 mock.patch.object(sys, "argv", ["probe_aco.py"]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(probe.main(), 2)
            status = json.loads((Path(tmp) / "status.json").read_text())
            self.assertEqual(status["status"], "blocked_revision")
            self.assertFalse(any(status["gates"].values()))
            self.assertEqual(status["commands"], [])

    def test_invalid_budget_is_rejected(self):
        with mock.patch.object(sys, "argv", ["probe_aco.py", "--budget-seconds", "0"]), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(SystemExit) as exited:
            probe.main()
        self.assertEqual(exited.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
