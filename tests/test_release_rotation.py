#!/usr/bin/env python3
"""Schlüsselwechsel Ende zu Ende (tools/release_rotation.py): Brücke, Installation auf einem simulierten Client, Release, Widerruf.

Alles mit Wegwerfschlüsseln in einem eigenen Git-Repository im Temp-Ordner (Kopie der Quellen); das Projekt wird nicht verändert."""
import hashlib, io, json, os, re, shutil, subprocess, sys, tarfile, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_updater import Base  # simulierte Client-Wurzel mit systemctl-Attrappe (Base selbst enthält keine Tests)
TOOL = ROOT / "tools" / "release_rotation.py"
MARKER = b"PRIVATE" + b" KEY-----"  # Ende der PEM-Kopfzeile, wie in tools/release_rotation.py
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def command(*args, cwd=None, ok=True):
    done = subprocess.run([str(a) for a in args], cwd=cwd, env={**GIT_ENV, "SOURCE_DATE": "2026-12-24"}, capture_output=True, text=True, timeout=240)
    if ok and done.returncode != 0:
        raise AssertionError(f"{args}: {done.stdout}{done.stderr}")
    return done


def make_key(directory, name):
    """(privater Schlüssel, öffentliche Datei, Kennung)"""
    private, public = directory / f"{name}.key", directory / f"{name}.pub"
    command("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", private)
    command("openssl", "ec", "-in", private, "-pubout", "-out", public)
    der = subprocess.run(["openssl", "pkey", "-pubin", "-in", str(public), "-outform", "DER"], check=True, capture_output=True).stdout
    return private, public, hashlib.sha256(der).hexdigest()[:16]


class Repo:
    """Kopie der Quellen mit eigenen Wegwerfschlüsseln, Stand „Agent 0.9.15, nur Entwicklungsschlüssel“."""

    def __init__(self, directory):
        self.path, self.keys = directory / "repo", directory / "keys"
        self.keys.mkdir(parents=True)
        for name in ("client", "deployment/client"):
            shutil.copytree(ROOT / name, self.path / name, ignore=shutil.ignore_patterns("__pycache__"))
        (self.path / "tools").mkdir()
        shutil.copy(ROOT / "tools" / "agentpkg.py", self.path / "tools")
        shutil.copy(ROOT / "VERSION", self.path)
        (self.path / "tests").mkdir()  # harmlose Erwähnung wie in den echten Tests: darf den Bau nicht abbrechen
        (self.path / "tests" / "hinweis.py").write_text("assert 'PRIVATE" + " KEY' not in antwort\n")
        self.dev, self.release, self.reserve = (make_key(self.keys, n) for n in ("dev", "release", "reserve"))
        (self.path / "deployment" / "trust").mkdir()
        shutil.copy(self.dev[1], self.path / "deployment" / "trust" / f"{self.dev[2]}.pub")
        (self.path / "deployment" / "dev-keys.txt").write_text(self.dev[2] + "\n")
        (self.path / "deployment" / "release-keys.txt").write_text(f"{self.release[2]}\n{self.reserve[2]}\n")
        self.set_agent("0.9.15")
        self.pkg("build", "--key", self.dev[0])
        self.pkg("deb", "--key", self.dev[0])
        command("git", "init", "-q", cwd=self.path)
        self.commit("Ausgangsstand")

    def set_agent(self, version):
        agent = self.path / "client" / "schullinux-agent"
        agent.write_text(re.sub(r'(?m)^VERSION, PROTOCOL = "[0-9.]+"', f'VERSION, PROTOCOL = "{version}"', agent.read_text()))

    def pkg(self, *args, ok=True):
        return command(sys.executable, "-B", self.path / "tools" / "agentpkg.py", *args, ok=ok)

    def commit(self, message):
        command("git", "add", "-A", cwd=self.path)
        command("git", "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={os.devnull}", "commit", "-qm", message, cwd=self.path)

    def rotate(self, phase, key, staging, *pubs, ok=True):
        options = [x for pub in (pubs or (self.release[1],)) for x in ("--release-pub", pub)]
        return command(sys.executable, "-B", TOOL, phase, "--key", key, "--staging", staging, "--repo", self.path, *options, ok=ok)

    def adopt(self, staging, message):
        """Übernahme wie in der Ausgabe des Werkzeugs beschrieben."""
        shutil.copytree(staging / "ergebnis", self.path, dirs_exist_ok=True)
        if (staging / "loeschen.txt").read_text():
            command("git", "rm", "-r", "--quiet", f"--pathspec-from-file={staging / 'loeschen.txt'}", cwd=self.path)
        self.commit(message)

    def status(self):
        return command("git", "status", "--porcelain", cwd=self.path).stdout


def deb_trust(deb):
    """Namen der Prüfschlüssel im Installationspaket (ar mit data.tar.gz)."""
    raw, offset = deb.read_bytes(), 8
    while offset < len(raw):
        name, size = raw[offset:offset + 16].decode().strip().rstrip("/"), int(raw[offset + 48:offset + 58])
        if name == "data.tar.gz":
            with tarfile.open(fileobj=io.BytesIO(raw[offset + 60:offset + 60 + size]), mode="r:gz") as archive:
                return sorted(Path(n).name for n in archive.getnames() if "/trust/" in n and n.endswith(".pub"))
        offset += 60 + size + size % 2
    raise AssertionError("data.tar.gz fehlt")


class RotationTest(Base):
    def setUp(self):
        super().setUp()
        self.repo = Repo(self.dir / "projekt")
        self.trust = self.root / "etc/schullinux-update/trust"
        (self.trust / f"{self.kid}.pub").unlink()  # der Client vertraut wie im Ist-Stand nur dem Entwicklungsschlüssel
        shutil.copy(self.repo.dev[1], self.trust / f"{self.repo.dev[2]}.pub")
        self.install_old("0.9.15")

    def deliver(self, packages, version, job):
        stage = self.root / "var/lib/schullinux-agent/update" / job
        stage.mkdir(parents=True)
        for name in ("manifest.json", "manifest.sig", "package.tar.gz"):
            shutil.copy(packages / version / name, stage / name)
        return self.up.apply(job, version, "0.17.0")

    def trusted(self):
        return set(self.up.trusted_keys([self.trust]))

    def bridge(self):
        self.repo.set_agent("0.9.16")
        self.repo.commit("Agent 0.9.16")
        staging = self.dir / "bruecke"
        self.repo.rotate("bridge", self.repo.dev[0], staging, self.repo.release[1], self.repo.reserve[1])
        return staging

    def test_bridge_install_release_and_revocation(self):
        repo, dev, rel, reserve = self.repo, self.repo.dev[2], self.repo.release[2], self.repo.reserve[2]
        bridge = self.bridge()
        self.assertEqual(repo.status(), "", "das Repository wurde nur gelesen")
        repo.adopt(bridge, "Brücke")
        self.assertEqual((bridge / "loeschen.txt").read_text(), "")
        self.assertEqual(deb_trust(repo.path / "agent-packages/client" / self.deb_name()), sorted(f"{k}.pub" for k in (dev, rel, reserve)))

        old_packages = self.dir / "alt"
        shutil.copytree(repo.path / "agent-packages", old_packages)
        self.assertEqual(self.deliver(repo.path / "agent-packages", "0.9.16", "bruecke")["state"], "success")
        self.assertEqual(self.trusted(), {dev, rel, reserve})

        repo.set_agent("0.9.17")
        repo.commit("Agent 0.9.17")
        release = self.dir / "release"
        repo.rotate("release", repo.release[0], release)
        self.assertEqual(repo.status(), "")
        removed = (release / "loeschen.txt").read_text().split()
        self.assertIn(f"deployment/trust/{dev}.pub", removed)
        self.assertIn("agent-packages/0.9.15/manifest.json", removed)
        self.assertIn("agent-packages/0.9.16/manifest.json", removed)
        for staging in (bridge, release):
            for path in staging.rglob("*"):
                if path.is_file():
                    self.assertNotIn(MARKER, path.read_bytes(), f"privater Schlüssel in {path}")
        repo.adopt(release, "Release")
        self.assertEqual(repo.pkg("check", "--release").returncode, 0)
        self.assertEqual(repo.pkg("debcheck", "--release").returncode, 0)
        self.assertEqual(deb_trust(repo.path / "agent-packages/client" / self.deb_name()), sorted(f"{k}.pub" for k in (rel, reserve)))
        packages = repo.path / "agent-packages"
        self.assertEqual(sorted(p.name for p in packages.iterdir()), ["0.9.17", "client"])

        # Ein gescheitertes Release-Paket: zurück auf die Brücke; der Widerruf bleibt, der Release-Schlüssel auch, ein neuer Versuch gelingt.
        os.environ["BAD_VERSION"] = "0.9.17"
        (self.root / "health-mode").write_text("silent")
        self.assertEqual(self.deliver(packages, "0.9.17", "fehl")["state"], "restored")
        self.assertIn('"0.9.16"', self.installed())
        self.assertTrue((self.trust / f"{dev}.pub").exists(), "die Datei ist aus der Sicherung zurück")
        self.assertEqual(self.trusted(), {rel, reserve}, "gilt trotzdem nicht: der Widerruf steht in der Sperrdatei")
        (self.root / "health-mode").unlink()
        self.assertEqual(self.deliver(packages, "0.9.17", "erneut")["state"], "success")
        self.assertEqual(self.trusted(), {rel, reserve})
        self.assertEqual(self.up.restore("zurueck")["state"], "restored")
        self.assertEqual(self.trusted(), {rel, reserve}, "auch eine Wiederherstellung durch den Administrator belebt den Schlüssel nicht")

        # Das alte, mit dem Entwicklungsschlüssel signierte Paket wird auch bei höherer Version abgelehnt.
        repo.set_agent("0.9.18")
        shutil.copy(repo.dev[1], repo.path / "deployment/trust" / f"{dev}.pub")
        repo.pkg("build", "--key", repo.dev[0], "--out", self.dir / "angreifer")
        result = self.deliver(self.dir / "angreifer", "0.9.18", "alt")
        self.assertEqual((result["state"], result["code"]), ("failed", "signature"), result)

    def deb_name(self):
        return f"schullinux-client_{(self.repo.path / 'VERSION').read_text().strip()}_all.deb"

    def test_a_device_that_missed_the_bridge_refuses_the_release_package(self):
        self.repo.adopt(self.bridge(), "Brücke")
        self.repo.set_agent("0.9.17")
        self.repo.commit("Agent 0.9.17")
        self.repo.rotate("release", self.repo.release[0], self.dir / "release")
        result = self.deliver(self.dir / "release/ergebnis/agent-packages", "0.9.17", "verpasst")
        self.assertEqual((result["state"], result["code"]), ("failed", "signature"), result)
        self.assertIn('"0.9.15"', self.installed())

    def test_the_sequence_and_the_inputs_are_enforced(self):
        repo = self.repo

        def refused(expected, phase, key, *pubs):
            staging = Path(tempfile.mkdtemp(dir=self.dir))
            done = repo.rotate(phase, key, staging, *pubs, ok=False)
            self.assertNotEqual(done.returncode, 0, done.stdout)
            self.assertIn(expected, done.stderr + done.stdout)

        refused("nicht höher", "bridge", repo.dev[0])  # 0.9.15 liegt schon vor
        repo.set_agent("0.9.16")
        repo.commit("Agent 0.9.16")
        refused("Brücke fehlt", "release", repo.release[0])
        refused("privaten Schlüssel", "bridge", repo.dev[0], repo.release[0])  # privat statt öffentlich übergeben
        refused("kein freigegebener Release-Schlüssel", "bridge", repo.dev[0], repo.dev[1])
        refused("--key passt nicht zur Phase", "bridge", repo.release[0])
        inside = repo.path / "staging"
        done = repo.rotate("bridge", repo.dev[0], inside, ok=False)
        self.assertIn("Git-Arbeitsbaum", done.stderr)
        self.assertFalse(inside.exists())
        shutil.copy(repo.dev[0], repo.path / "schluessel.key")
        refused("Git-Arbeitsbaum", "bridge", repo.path / "schluessel.key")

    def test_two_builds_of_one_commit_are_identical_except_for_the_signatures(self):
        first = self.bridge()
        second = self.dir / "zweitlauf"
        self.repo.rotate("bridge", self.repo.dev[0], second, self.repo.release[1], self.repo.reserve[1])
        deb = f"agent-packages/client/{self.deb_name()}"
        for name in ("agent-packages/0.9.16/package.tar.gz", "agent-packages/0.9.16/manifest.json", deb, deb + ".sha256"):
            self.assertEqual((first / "quelle" / name).read_bytes(), (second / "quelle" / name).read_bytes(), name)
        for staging in (first, second):  # ECDSA ist nicht deterministisch: die Signaturen unterscheiden sich, beide gelten
            command("openssl", "dgst", "-sha256", "-verify", self.repo.dev[1], "-signature", staging / "quelle" / (deb + ".sig"), staging / "quelle" / deb)
        self.assertEqual(json.loads((first / "quelle/agent-packages/0.9.16/manifest.json").read_text())["released"], "2026-12-24")


class ReleaseGateTest(unittest.TestCase):
    """check/debcheck --release (Gate in .github/workflows/publish.yml) und das Aufräumen der Prüfschlüssel auf dem Server."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.repo = Repo(self.dir)
        self.trust = self.repo.path / "deployment/trust"

    def use(self, *keys):
        for pub in self.trust.glob("*.pub"):
            pub.unlink()
        for key in keys:
            shutil.copy(key[1], self.trust / f"{key[2]}.pub")

    def release_fails(self, expected, *commands):
        for name in commands or ("check",):
            done = self.repo.pkg(name, "--release", ok=False)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn(expected, done.stdout)

    def test_dev_key_and_dev_signed_packages_are_refused(self):
        self.assertEqual(self.repo.pkg("check").returncode, 0)
        self.release_fails("deployment/trust/" + self.repo.dev[2], "check")
        self.release_fails("Entwicklungsschlüssel", "check", "debcheck")
        self.use(self.repo.release)
        self.release_fails("FEHLER 0.9.15", "check")

    def test_release_build_never_ships_a_development_key(self):
        self.use(self.repo.dev, self.repo.release)
        out = self.dir / "out"
        for name in ("build", "deb"):
            done = self.repo.pkg(name, "--release", "--key", self.repo.release[0], "--out", out, ok=False)
            self.assertNotEqual(done.returncode, 0, done.stdout)
            self.assertIn(self.repo.dev[2], done.stderr)
        self.assertFalse(out.exists())
        self.use(self.repo.release)
        self.repo.pkg("build", "--release", "--key", self.repo.release[0], "--out", out)
        manifest = json.loads((out / "0.9.15/manifest.json").read_text())
        self.assertEqual(manifest["revoke_keys"], [self.repo.dev[2]], "ohne --revoke: Entwicklungsschlüssel werden immer widerrufen")

    def test_the_check_looks_at_what_the_package_really_ships(self):
        """Mit dem Release-Schlüssel, aber ohne --release und vor dem Entfernen des Entwicklungsschlüssels gebaut: danach darf die Prüfung nicht grün sein."""
        self.use(self.repo.dev, self.repo.release)
        shutil.rmtree(self.repo.path / "agent-packages")
        self.repo.pkg("build", "--key", self.repo.release[0])
        self.use(self.repo.release)
        self.release_fails("Vertrauensschlüssel im Paket")
        self.repo.pkg("build", "--key", self.repo.release[0])  # richtige Vertrauensbasis, aber ohne Widerruf
        self.release_fails("widerruft die Entwicklungsschlüssel nicht")

    def test_missing_current_package_and_unlisted_keys_are_refused(self):
        other = make_key(self.repo.keys, "fremd")
        self.use(other)
        shutil.rmtree(self.repo.path / "agent-packages")
        self.repo.pkg("build", "--key", other[0])
        self.repo.pkg("deb", "--key", other[0])
        self.release_fails("nicht freigegebenem Schlüssel", "check", "debcheck")
        self.release_fails("kein freigegebener Release-Schlüssel", "check")
        self.repo.set_agent("0.9.99")
        self.release_fails("liegt kein Paket vor", "check")
        (self.repo.path / "VERSION").write_text("0.99.0\n")
        self.release_fails("liegt kein Installationspaket vor", "debcheck")

    def test_server_update_removes_keys_that_left_the_release(self):
        app = self.dir / "app"
        (app / "deployment/trust").mkdir(parents=True)
        (app / "deployment/trust/0123456789abcdef.pub").write_text("alter Schlüssel")
        done = command("bash", "-c", 'set -Eeuo pipefail; . scripts/lib-files.sh; sl_install_release . "$1"', "bash", app, cwd=ROOT)
        self.assertEqual(sorted(p.name for p in (app / "deployment/trust").iterdir()), sorted(p.name for p in (ROOT / "deployment/trust").glob("*.pub")))
        self.assertIn("0123456789abcdef.pub", done.stdout)


if __name__ == "__main__":
    unittest.main()
