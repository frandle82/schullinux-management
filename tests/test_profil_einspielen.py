import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import agentpkg

SOURCE = ROOT / "deployment" / "client"


class ProfilEinspielenTest(unittest.TestCase):
    """Das Skript läuft gegen ein Prüfverzeichnis: absolute Pfade umgeschrieben, systemctl als Attrappe."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.src = self.root / "src"
        self.src.mkdir()
        for name in ("profilctl", "schulprofil.service", "lightdm-reset.conf"):
            shutil.copy(SOURCE / name, self.src / name)
        script = (SOURCE / "profil-einspielen.sh").read_text()
        script = script.replace("[[ $EUID == 0 ]] || { echo 'Als root ausführen' >&2; exit 1; }\n", "")
        for prefix in ("/usr/local/sbin", "/var/lib/schulprofil", "/etc/"):
            script = script.replace(prefix, str(self.root) + prefix)
        (self.src / "run.sh").write_text(script)
        for folder in ("usr/local/sbin", "var/lib", "etc/systemd/system", "bin"):
            (self.root / folder).mkdir(parents=True)
        stub = self.root / "bin" / "systemctl"
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)

    def run_script(self):
        env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}
        return subprocess.run(["bash", str(self.src / "run.sh")], env=env, capture_output=True, text=True)

    def test_replaces_old_tool_and_keeps_it(self):
        tool = self.root / "usr/local/sbin/schulprofil"
        tool.write_text("alt\n")
        flag = self.root / "etc/schulprofil-aktiv"
        done = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(tool.read_text(), (SOURCE / "profilctl").read_text())
        kept = list((self.root / "var/lib/schulprofil").glob("vorher-*/schulprofil"))
        self.assertEqual([p.read_text() for p in kept], ["alt\n"])
        self.assertFalse(flag.exists())  # der Reset wird nie nebenbei eingeschaltet

    def test_new_tool_satisfies_the_installer_check(self):
        installer = (ROOT / "client" / "install-transfer-client.sh").read_text()
        tool = (SOURCE / "profilctl").read_text()
        for mark in ("/run/schullinux-transfer/lock", "zurueckholen", "Arbeitsdateien", "abgaben-reset"):
            self.assertIn(f"grep -q '{mark}' /usr/local/sbin/schulprofil", installer)
            self.assertIn(mark, tool)

    def test_installer_replaces_only_after_student_is_logged_out(self):
        installer = (ROOT / "client" / "install-transfer-client.sh").read_text()
        self.assertLess(installer.index("pgrep -u schueler"), installer.index('bash "$profil/profil-einspielen.sh"'))

    def test_client_package_contains_the_files(self):
        files = agentpkg.deb_payload()
        for name in ("profil-einspielen.sh", "profilctl", "schulprofil.service", "lightdm-reset.conf"):
            self.assertEqual(files[agentpkg.LIBDIR + "profil/" + name][0], (SOURCE / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
