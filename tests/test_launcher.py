import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

from launcher import bind_loopback


class LauncherTests(unittest.TestCase):
    def test_isolated_launcher_from_another_working_directory(self):
        script = Path(__file__).resolve().parents[1] / 'launcher.py'
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTHONPATH='/should-not-be-imported')
            result = subprocess.run([sys.executable, '-I', str(script), '--help'],
                                    cwd=tmp, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--no-browser', result.stdout)

    def test_loopback_and_port_conflict(self):
        original = bind_loopback(0)
        try:
            host, port = original.getsockname()
            self.assertEqual(host, "127.0.0.1")
            self.assertGreater(port, 0)
            successor = bind_loopback(port)
            try:
                self.assertEqual(successor.getsockname()[0], "127.0.0.1")
                self.assertNotEqual(successor.getsockname()[1], port)
            finally:
                successor.close()
        finally:
            original.close()


if __name__ == "__main__":
    unittest.main()
