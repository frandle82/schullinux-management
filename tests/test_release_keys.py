"""Release-Schlüsselkonzept: Entwicklungsschlüssel signiert kein Release, private Schlüssel nie im Repository."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import agentpkg

MARKER = b"PRIVATE" + b" KEY-----"  # getrennt geschrieben, damit diese Datei sich nicht selbst findet
TOOL = ROOT / "tools" / "agentpkg.py"


def run(*args, home=None):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, cwd=ROOT)


class ReleaseKeyTest(unittest.TestCase):
    def test_key_inside_repository_is_refused(self):
        with self.assertRaises(SystemExit):
            agentpkg.refuse_key_in_repository(ROOT / "agent-packages" / "x.key")
        with self.assertRaises(SystemExit):
            agentpkg.refuse_key_in_repository(ROOT)
        agentpkg.refuse_key_in_repository(Path(tempfile.gettempdir()) / "x.key")

    def test_build_refuses_a_key_in_the_repository(self):
        result = run("build", "--key", str(ROOT / "ein.key"), "--out", tempfile.mkdtemp())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("liegt im Repository", result.stderr)

    def test_dev_key_list_names_the_current_signing_key(self):
        self.assertIn("5ea374e86d65911c", agentpkg.dev_key_ids())

    def test_release_build_needs_a_key_on_the_allow_list(self):
        with self.assertRaises(SystemExit) as caught:
            agentpkg.refuse_dev_key_for_release("5ea374e86d65911c", True)
        self.assertIn("Entwicklungsschlüssel", str(caught.exception))
        agentpkg.refuse_dev_key_for_release("5ea374e86d65911c", False)  # kein Release: erlaubt
        with self.assertRaises(SystemExit) as caught:
            agentpkg.refuse_dev_key_for_release("0123456789abcdef", True)
        self.assertIn("release-keys.txt", str(caught.exception), "unbekannter Schlüssel steht nicht auf der Erlaubnisliste")
        with tempfile.TemporaryDirectory() as directory:
            allowed = Path(directory) / "release-keys.txt"
            allowed.write_text("# Kommentar\n0123456789abcdef  # Release\n")
            with mock.patch.object(agentpkg, "RELEASE_KEYS", allowed):
                agentpkg.refuse_dev_key_for_release("0123456789abcdef", True)
            with mock.patch.object(agentpkg, "RELEASE_KEYS", Path(directory) / "fehlt.txt"), self.assertRaises(SystemExit):
                agentpkg.refuse_dev_key_for_release("0123456789abcdef", True)  # fehlende Liste: nie stillschweigend erlaubt

    def test_repository_check_ignores_letter_case_and_other_working_trees(self):
        swapped = Path(str(ROOT).swapcase()) / "x.key"
        if swapped.parent.exists() and os.path.samefile(swapped.parent, ROOT):  # nur auf Dateisystemen ohne Groß-/Kleinschreibung (macOS)
            with self.assertRaises(SystemExit):
                agentpkg.refuse_key_in_repository(swapped)
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / ".git").mkdir()
            with self.assertRaises(SystemExit):
                agentpkg.refuse_key_in_repository(Path(directory) / "unter" / "x.key")

    def test_release_check_rejects_a_development_key_in_the_trust_directory(self):
        result = run("check", "--release")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("deployment/trust/", result.stdout)

    def test_release_check_flags_the_current_package_signed_with_the_dev_key(self):
        plain, release = run("check"), run("check", "--release")
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        current = (ROOT / "client" / "schullinux-agent").read_text()
        version = next(l for l in current.splitlines() if l.startswith("VERSION")).split('"')[1]
        if (ROOT / "agent-packages" / version).is_dir():
            self.assertEqual(release.returncode, 1, release.stdout)
            self.assertIn("Entwicklungsschlüssel", release.stdout)

    def test_no_private_key_is_tracked_or_present_in_the_repository(self):
        listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], capture_output=True, text=True, cwd=ROOT)
        if listed.returncode:
            self.skipTest("kein Git-Arbeitsbaum")
        for name in listed.stdout.splitlines():
            path = ROOT / name
            if path.is_file() and path.stat().st_size < 200000 and path.suffix not in {".gz", ".deb", ".png", ".ico", ".woff2", ".sig"}:
                self.assertNotIn(MARKER, path.read_bytes(), f"{name} enthält einen privaten Schlüssel")


if __name__ == "__main__":
    unittest.main()
