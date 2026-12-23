"""C17-052: Der Root-Helfer endet ohne Fehler, wenn der Aufrufer die Verbindung schon geschlossen hat."""
import os, subprocess, sys, unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "client/schullinux-helper"


class ClosedCallerTest(unittest.TestCase):
    def test_closed_stdout_is_not_a_failure(self):
        read, write = os.pipe()
        os.close(read)
        try:
            done = subprocess.run([sys.executable, str(HELPER)], input=b"{}\n", stdout=write, stderr=subprocess.PIPE, timeout=30)
        finally:
            os.close(write)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(b"Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
