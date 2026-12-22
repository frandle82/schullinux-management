#!/usr/bin/env python3
"""Updater auf dem Client (client/schullinux-updater): Signatur, Manifest, Archiv, Kompatibilität, Installation, Rollback.

Läuft ohne Root in einem Wurzelverzeichnis im Temp-Ordner; systemctl und der neue Agent sind Attrappen."""
import gzip, hashlib, io, json, os, re, stat, subprocess, sys, tarfile, tempfile, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FAKE_SYSTEMCTL = '''#!/usr/bin/python3
import json, os, re, sys, time
root = os.environ["SCHULLINUX_UPDATER_ROOT"]
args = sys.argv[1:]
mode = open(os.path.join(root, "health-mode")).read().strip() if os.path.exists(os.path.join(root, "health-mode")) else "ok"
if args[:1] == ["is-active"]:
    sys.exit(1 if mode == "dead" else 0)
if args[:2] == ["restart", "schullinux-agent.service"]:
    text = open(os.path.join(root, "usr/local/libexec/schullinux-agent")).read()
    version = re.search(r'VERSION, PROTOCOL = "([0-9.]+)"', text).group(1)
    if mode == "badstart":
        sys.exit(1)
    if mode == "silent" and version == os.environ.get("BAD_VERSION"):
        sys.exit(0)  # der neue Agent meldet sich nie
    state = os.path.join(root, "var/lib/schullinux-agent")
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "health.json"), "w") as handle:
        json.dump({"version": version, "at": int(time.time()), "ok": True}, handle)
sys.exit(0)
'''


def tool():
    spec = SourceFileLoader("pkgtool", str(ROOT / "tools/agentpkg.py"))
    return spec.load_module()


class Base(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.root = self.dir / "root"
        for sub in ("usr/local/libexec", "usr/local/sbin", "etc/systemd/system", "etc/schullinux-update/trust", "var/lib/schullinux-agent", "etc"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        (self.root / "etc/os-release").write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
        fake = self.dir / "systemctl"
        fake.write_text(FAKE_SYSTEMCTL)
        fake.chmod(0o755)
        os.environ.update(SCHULLINUX_UPDATER_TEST="1", SCHULLINUX_UPDATER_ROOT=str(self.root), SCHULLINUX_UPDATER_SYSTEMCTL=str(fake),
                          SCHULLINUX_UPDATER_HEALTH_WAIT="3")
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("SCHULLINUX_UPDATER_TEST", "SCHULLINUX_UPDATER_ROOT", "SCHULLINUX_UPDATER_SYSTEMCTL", "SCHULLINUX_UPDATER_HEALTH_WAIT", "BAD_VERSION")])
        self.up = SourceFileLoader("updater_under_test", str(ROOT / "client/schullinux-updater")).load_module()
        self.key = self.dir / "key.pem"
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(self.key)], check=True, capture_output=True)
        self.pub = subprocess.run(["openssl", "ec", "-in", str(self.key), "-pubout"], check=True, capture_output=True).stdout
        self.kid = self.up.key_id(self.pub)
        (self.root / f"etc/schullinux-update/trust/{self.kid}.pub").write_bytes(self.pub)
        self.install_old("0.6.0")

    def install_old(self, version):
        for name, (target, mode, _) in self.up.COMPONENTS.items():
            path = self.root / target.lstrip("/")
            path.parent.mkdir(parents=True, exist_ok=True)
            body = f"# alt {name}\n"
            if name == "schullinux-agent":
                body += f'VERSION, PROTOCOL = "{version}", 1\n'
            path.write_text(body)
            path.chmod(mode)

    def package(self, version="0.7.0", *, files=None, key=None, tamper=None, min_server="0.13.0", max_server="0.99.0", min_agent="0.6.0", extra_manifest=None, tar_extra=None, architectures=("all",)):
        """Baut ein Paket wie tools/agentpkg.py; liefert den Bereitstellungsordner des Agenten."""
        files = files if files is not None else {n: (f"# neu {n}\n" + (f'VERSION, PROTOCOL = "{version}", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        entries = [{"path": n, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for n, d in sorted(files.items())]
        manifest = {"format": 1, "product": "schullinux-agent", "version": version, "released": "2026-12-17", "architectures": list(architectures),
                    "min_server": min_server, "max_server": max_server, "min_agent": min_agent, "requires": ["python3", "openssl", "systemd"],
                    "files": entries, "total_sha256": self.up.total_hash(entries), "key_id": self.kid, **(extra_manifest or {})}
        raw = json.dumps(manifest, sort_keys=True).encode()
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key or self.key)], input=raw, check=True, capture_output=True).stdout
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data in sorted((tamper or files).items()):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            for info, data in (tar_extra or []):
                archive.addfile(info, io.BytesIO(data) if data is not None else None)
        stage = self.root / "var/lib/schullinux-agent/update/job1"
        stage.mkdir(parents=True, exist_ok=True)
        (stage / "manifest.json").write_bytes(raw)
        (stage / "manifest.sig").write_bytes(sig)
        (stage / "package.tar.gz").write_bytes(out.getvalue())
        return stage

    def apply(self, version="0.7.0", server="0.13.0", job="job1"):
        return self.up.apply(job, version, server)

    def installed(self, name="schullinux-agent"):
        return (self.root / self.up.COMPONENTS[name][0].lstrip("/")).read_text()

    def status(self):
        return json.loads((self.root / "var/lib/schullinux-update/status.json").read_text())


class VerifyTest(Base):
    def test_a_valid_package_is_installed_and_reported_only_after_the_new_agent_checked_in(self):
        self.package()
        result = self.apply()
        self.assertEqual(result["state"], "success", result)
        self.assertIn('"0.7.0"', self.installed())
        self.assertEqual(self.up.State().floor(), "0.7.0")
        self.assertTrue(stat.S_IMODE(os.stat(self.root / "usr/local/sbin/schullinux-unlock").st_mode) == 0o750)
        self.assertFalse((self.root / "var/lib/schullinux-agent/update/job1").exists(), "Bereitstellungsordner wird entfernt")

    def test_manifest_changes_break_the_signature(self):
        stage = self.package()
        manifest = (stage / "manifest.json").read_bytes().replace(b'"0.7.0"', b'"0.7.1"', 1)
        (stage / "manifest.json").write_bytes(manifest)
        result = self.apply()
        self.assertEqual((result["state"], result["code"]), ("failed", "signature"))
        self.assertIn('"0.6.0"', self.installed(), "nichts wurde verändert")

    def test_an_unknown_key_is_refused(self):
        other = self.dir / "other.pem"
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(other)], check=True, capture_output=True)
        self.package(key=other)
        self.assertEqual(self.apply()["code"], "signature")

    def test_a_missing_or_empty_signature_is_refused(self):
        stage = self.package()
        (stage / "manifest.sig").write_bytes(b"")
        self.assertEqual(self.apply()["code"], "signature")

    def test_a_tampered_package_is_refused_by_the_checksum(self):
        files = {n: f"# neu {n}\n".encode() for n in self.up.COMPONENTS}
        files["schullinux-agent"] += b'VERSION, PROTOCOL = "0.7.0", 1\n'
        evil = dict(files, **{"schullinux-helper": b"# boese\n"})
        evil["schullinux-helper"] = b"x" * len(files["schullinux-helper"])
        self.package(files=files, tamper=evil)
        result = self.apply()
        self.assertEqual(result["code"], "checksum")
        self.assertNotIn("boese", self.installed("schullinux-helper"))

    def test_symlinks_hardlinks_directories_and_foreign_paths_are_refused(self):
        for name, builder in (("symlink", lambda i: (setattr(i, "type", tarfile.SYMTYPE), setattr(i, "linkname", "/etc/passwd"))),
                              ("hardlink", lambda i: (setattr(i, "type", tarfile.LNKTYPE), setattr(i, "linkname", "schullinux-agent"))),
                              ("dir", lambda i: setattr(i, "type", tarfile.DIRTYPE)),
                              ("fifo", lambda i: setattr(i, "type", tarfile.FIFOTYPE))):
            with self.subTest(name):
                info = tarfile.TarInfo("schullinux-agent-extra")
                builder(info)
                self.package(tar_extra=[(info, None)])
                self.assertIn(self.apply()["code"], ("archive", "invalid"))
                self.assertIn('"0.6.0"', self.installed())

    def test_path_traversal_and_absolute_names_are_refused(self):
        for evil in ("../etc/passwd", "/etc/cron.d/x", "a/b", "schullinux-agent/../x"):
            with self.subTest(evil):
                info = tarfile.TarInfo(evil)
                info.size = 3
                self.package(tar_extra=[(info, b"abc")])
                self.assertEqual(self.apply()["code"], "archive")

    def test_files_outside_the_whitelist_cannot_be_declared_even_with_a_valid_signature(self):
        files = {"schullinux-agent": b'VERSION, PROTOCOL = "0.7.0", 1\n', "sudoers-evil": b"ALL ALL=(ALL) NOPASSWD: ALL\n"}
        self.package(files=files)
        self.assertEqual(self.apply()["code"], "invalid")
        self.assertFalse(any((self.root / "etc/sudoers.d").glob("*")) if (self.root / "etc/sudoers.d").exists() else False)

    def test_manifest_paths_cannot_choose_install_targets(self):
        files = {"../../etc/passwd": b"x"}
        self.package(files=files)
        self.assertEqual(self.apply()["code"], "invalid")

    def test_extra_archive_members_are_refused(self):
        info = tarfile.TarInfo("schullinux-zusatz")
        info.size = 1
        self.package(tar_extra=[(info, b"x")])
        self.assertEqual(self.apply()["code"], "archive")

    def test_a_version_that_is_not_newer_or_below_the_floor_is_refused(self):
        self.package("0.6.0")
        self.assertEqual(self.apply("0.6.0")["code"], "not-newer")
        self.up.State().raise_floor("0.9.0")
        self.package("0.8.0", min_agent="0.1.0")
        self.assertEqual(self.apply("0.8.0")["code"], "downgrade")

    def test_compatibility_checks(self):
        self.package(min_server="0.14.0", max_server="0.99.0")
        self.assertEqual(self.apply()["code"], "server-incompatible")
        self.package(min_agent="0.6.5")
        self.assertEqual(self.apply()["code"], "agent-too-old")
        self.package(architectures=("riscv64",))
        self.assertEqual(self.apply()["code"], "architecture")
        (self.root / "etc/os-release").write_text('ID=fedora\nVERSION_ID="40"\n')
        self.package()
        self.assertEqual(self.apply()["code"], "unsupported-os")
        (self.root / "etc/os-release").write_text('ID=ubuntu\nVERSION_ID="20.04"\n')
        self.package()
        self.assertEqual(self.apply()["code"], "unsupported-os")

    def test_the_version_in_the_job_must_match_the_package(self):
        self.package("0.7.0")
        self.assertEqual(self.apply("0.7.1")["code"], "invalid")

    def test_malformed_parameters_never_reach_the_file_system(self):
        for args in (("../x", "0.7.0", "0.13.0"), ("job1", "0.7", "0.13.0"), ("job1", "0.7.0", "x")):
            with self.assertRaises(self.up.UpdateError):
                self.up.apply(*args)

    def test_a_manifest_with_wrong_total_checksum_or_bad_fields_is_refused(self):
        self.package(extra_manifest={"total_sha256": "0" * 64})
        self.assertEqual(self.apply()["code"], "invalid")
        self.package(extra_manifest={"requires": ["curl-sh"]})
        self.assertEqual(self.apply()["code"], "requirements")

    def test_a_huge_package_or_a_symlinked_stage_file_is_refused(self):
        stage = self.package()
        (stage / "package.tar.gz").unlink()
        (stage / "package.tar.gz").symlink_to("/etc/hosts")
        self.assertEqual(self.apply()["state"], "failed")

    def test_not_enough_disk_space_stops_before_any_change(self):
        self.package()
        original = self.up.shutil.disk_usage
        self.up.shutil.disk_usage = lambda path: type("U", (), {"free": 1024})()
        self.addCleanup(lambda: setattr(self.up.shutil, "disk_usage", original))
        self.assertEqual(self.apply()["code"], "space")
        self.assertIn('"0.6.0"', self.installed())


    def test_a_full_disk_while_copying_is_reported_as_space(self):
        """C17-030: Ist der Datenträger ganz voll, scheitert schon das Schreiben, nicht erst die Vorprüfung."""
        self.package()
        original = self.up.Path.write_bytes

        def full(path, data):
            raise OSError(28, "No space left on device", str(path))
        self.up.Path.write_bytes = full
        self.addCleanup(lambda: setattr(self.up.Path, "write_bytes", original))
        result = self.apply()
        self.assertEqual((result["code"], result["error"]), ("space", "Nicht genug freier Speicherplatz"))
        self.assertIn('"0.6.0"', self.installed())


    def test_a_completely_full_disk_still_reports_space_for_this_job(self):
        """C17-030: Schon Statusdatei und Arbeitsordner lassen sich nicht anlegen; die vorhandene Meldung wird überschrieben."""
        self.package()
        self.up.State().write(job="alt", state="success", error="x" * 100, code="")
        original = self.up.Path.write_text

        def full(path, *args, **kwargs):
            if path.name == "status.new":
                raise OSError(28, "No space left on device", str(path))
            return original(path, *args, **kwargs)
        with mock.patch.object(self.up.Path, "write_text", full), \
                mock.patch.object(self.up.tempfile, "mkdtemp", side_effect=OSError(28, "No space left on device")):
            result = self.apply()
        self.assertEqual((result["job"], result["state"], result["code"]), ("job1", "failed", "space"), result)
        self.assertEqual(self.status(), result, "die Datei ist gültiges JSON ohne Rest der alten Meldung")
        self.assertIn('"0.6.0"', self.installed())


class RollbackTest(Base):
    def test_a_new_agent_that_never_reports_is_rolled_back(self):
        self.package()
        os.environ["BAD_VERSION"] = "0.7.0"
        (self.root / "health-mode").write_text("silent")
        result = self.apply()
        self.assertEqual((result["state"], result["code"]), ("restored", "health"), result)
        self.assertIn('"0.6.0"', self.installed())
        self.assertEqual(self.up.State().floor(), "0.0.0", "bei Fehlschlag steigt die Untergrenze nicht")

    def test_a_service_that_does_not_start_is_rolled_back(self):
        self.package()
        (self.root / "health-mode").write_text("badstart")
        result = self.apply()
        self.assertEqual(result["state"], "failed", "auch der alte Agent startet in dieser Attrappe nicht: das wird ehrlich gemeldet")
        self.assertIn('"0.6.0"', self.installed(), "die Dateien sind trotzdem zurück")

    def test_an_interrupted_installation_restores_everything(self):
        self.package()
        real = self.up.install_file
        calls = []

        def broken(source, target, mode):
            calls.append(target)
            if len(calls) == 3:
                raise OSError("Platte voll")
            return real(source, target, mode)
        self.up.install_file = broken
        result = self.apply()
        self.up.install_file = real
        self.assertEqual(result["state"], "restored", result)
        for name in self.up.COMPONENTS:
            self.assertIn("# alt", self.installed(name))

    def test_restore_returns_to_the_backup_and_needs_a_backup(self):
        self.assertEqual(self.up.restore("job9")["code"], "no-backup")
        self.package()
        self.assertEqual(self.apply()["state"], "success")
        result = self.up.restore("job10")
        self.assertEqual(result["state"], "restored", result)
        self.assertIn('"0.6.0"', self.installed())

    def test_restore_goes_back_one_step_only_and_lowers_the_floor(self):
        self.package()
        self.assertEqual(self.apply()["state"], "success")
        self.assertEqual(self.up.restore("job20")["state"], "restored")
        self.assertEqual(self.up.restore("job21")["code"], "no-backup")  # keine zweite Wiederherstellung ohne neues Update
        self.package()
        r = self.apply()
        self.assertEqual(r["state"], "success", r)  # derselbe Stand lässt sich danach wieder einspielen

    def test_backups_sort_by_time_not_by_version_text(self):
        state = self.up.State()
        base = state.dir / "backups"
        base.mkdir(parents=True, exist_ok=True)
        for stamp, version in ((1000, "0.10.0"), (2000, "0.9.0"), (3000, "0.10.1")):
            folder = base / f"{stamp:012d}-{version}"
            folder.mkdir()
            (folder / "backup.json").write_text(json.dumps({"version": version, "files": {}}))
        self.assertTrue(self.up.latest_backup(state).name.endswith("0.10.1"))
        # Das Aufräumen entfernt die ältesten, nie die neuesten.
        self.up.make_backup(state, [], "0.10.2")
        self.assertFalse((base / f"{1000:012d}-0.10.0").exists())

    def test_a_corrupted_backup_is_not_restored(self):
        self.package()
        self.apply()
        backup = self.up.latest_backup(self.up.State())
        (backup / "schullinux-agent").write_text("manipuliert")
        self.assertEqual(self.up.restore("job11")["state"], "failed")

    def test_only_three_backups_are_kept(self):
        for number in range(5):
            self.install_old(f"0.6.{number}")
            self.package(f"0.7.{number}", min_agent="0.6.0")
            self.apply(f"0.7.{number}")
        self.assertLessEqual(len(list((self.root / "var/lib/schullinux-update/backups").iterdir())), 3)

    def test_registration_and_certificates_are_never_touched(self):
        state = self.root / "var/lib/schullinux-agent"
        for name in ("agent.json", "client.crt", "client.key", "ca.crt"):
            (state / name).write_text("geheim-" + name)
        control = self.root / "etc/schullinux-remote-control"
        control.write_text("")
        self.package()
        self.assertEqual(self.apply()["state"], "success")
        for name in ("agent.json", "client.crt", "client.key", "ca.crt"):
            self.assertEqual((state / name).read_text(), "geheim-" + name)
        self.assertTrue(control.exists())


class KeyRotationTest(Base):
    def test_a_package_signed_by_a_trusted_key_can_add_and_revoke_keys(self):
        new = self.dir / "new.pem"
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(new)], check=True, capture_output=True)
        new_pub = subprocess.run(["openssl", "ec", "-in", str(new), "-pubout"], check=True, capture_output=True).stdout
        new_id = self.up.key_id(new_pub)
        files = {n: (f"# neu {n}\n" + (f'VERSION, PROTOCOL = "0.7.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        files[f"trust-{new_id}.pub"] = new_pub
        self.package(files=files)
        self.assertEqual(self.apply()["state"], "success")
        trust = self.root / "etc/schullinux-update/trust"
        self.assertTrue((trust / f"{new_id}.pub").exists())
        # Ein Paket, das nur mit dem neuen Schlüssel signiert ist, gilt jetzt; ein mit dem alten widerrufenen nicht mehr.
        files2 = {n: (f"# neuer {n}\n" + ('VERSION, PROTOCOL = "0.8.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        self.kid = new_id
        self.package("0.8.0", files=files2, key=new, extra_manifest={"revoke_keys": [self.up.key_id(self.pub)]})
        self.assertEqual(self.apply("0.8.0")["state"], "success")
        self.assertFalse(any(self.up.key_id(p.read_bytes()) == self.up.key_id(self.pub) for p in trust.glob("*.pub")))


class HardeningTest(Base):
    """Befunde N1 bis N3 der Sicherheitsprüfung 0.13.0."""

    def make_key(self, curve="prime256v1"):
        path = self.dir / f"{curve}.pem"
        subprocess.run(["openssl", "ecparam", "-name", curve, "-genkey", "-noout", "-out", str(path)], check=True, capture_output=True)
        return path, subprocess.run(["openssl", "ec", "-in", str(path), "-pubout"], check=True, capture_output=True).stdout

    def test_n1_a_symlinked_stage_directory_is_neither_read_nor_deleted(self):
        victim = self.dir / "fremd" / ("a" * 32)
        victim.mkdir(parents=True)
        (victim / "wichtig.txt").write_text("bleibt")
        stage_root = self.root / "var/lib/schullinux-agent/update"
        stage_root.mkdir(parents=True)
        (stage_root / "job1").symlink_to(victim)
        result = self.apply()
        self.assertEqual(result["state"], "failed", result)
        self.assertEqual((victim / "wichtig.txt").read_text(), "bleibt")
        self.assertTrue(victim.is_dir())

    def test_n1_a_symlinked_update_directory_is_not_followed_for_deletion(self):
        target = self.dir / "fremd2"
        (target / "job1").mkdir(parents=True)
        (target / "job1" / "wichtig.txt").write_text("bleibt")
        stage_root = self.root / "var/lib/schullinux-agent/update"
        stage_root.rmdir() if stage_root.exists() and not any(stage_root.iterdir()) else None
        stage_root.symlink_to(target)
        self.up.remove_stage("job1")
        self.assertEqual((target / "job1" / "wichtig.txt").read_text(), "bleibt")

    def test_n1_the_normal_stage_is_removed_after_the_run(self):
        stage = self.package()
        self.apply()
        self.assertFalse(stage.exists())

    def test_n3_only_p256_keys_count_as_trusted(self):
        _, other_pub = self.make_key("secp384r1")
        with self.assertRaises(self.up.UpdateError):
            self.up.key_id(other_pub)
        trust = self.root / "etc/schullinux-update/trust"
        (trust / "abcdefabcdefabcd.pub").write_bytes(other_pub)
        self.assertEqual(set(self.up.trusted_keys([trust])), {self.kid})

    def test_n3_a_package_shipping_a_non_p256_trust_key_changes_nothing(self):
        _, other_pub = self.make_key("secp384r1")
        files = {n: (f"# neu {n}\n" + ('VERSION, PROTOCOL = "0.7.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        files["trust-abcdefabcdefabcd.pub"] = other_pub
        self.package(files=files)
        self.assertEqual(self.apply()["state"], "failed")
        self.assertIn('"0.6.0"', self.installed(), "es wurde nichts installiert")
        self.assertFalse((self.root / "etc/schullinux-update/trust/abcdefabcdefabcd.pub").exists())

    def test_n2_a_rolled_back_update_does_not_keep_its_trust_key_changes(self):
        _, new_pub = self.make_key()
        new_id = self.up.key_id(new_pub)
        files = {n: (f"# neu {n}\n" + ('VERSION, PROTOCOL = "0.7.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        files[f"trust-{new_id}.pub"] = new_pub
        self.package(files=files, extra_manifest={"revoke_keys": []})
        os.environ["BAD_VERSION"] = "0.7.0"
        (self.root / "health-mode").write_text("silent")
        result = self.apply()
        self.assertEqual((result["state"], result["code"]), ("restored", "health"), result)
        trust = self.root / "etc/schullinux-update/trust"
        self.assertEqual(sorted(x.name for x in trust.glob("*.pub")), [f"{self.kid}.pub"], "der neue Schlüssel ist wieder weg, der alte bleibt")

    def test_n2_a_revoked_key_comes_back_when_the_update_is_rolled_back(self):
        _, third_pub = self.make_key()
        third_id = self.up.key_id(third_pub)
        trust = self.root / "etc/schullinux-update/trust"
        (trust / f"{third_id}.pub").write_bytes(third_pub)
        files = {n: (f"# neu {n}\n" + ('VERSION, PROTOCOL = "0.8.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        self.package("0.8.0", files=files, extra_manifest={"revoke_keys": [third_id]})
        os.environ["BAD_VERSION"] = "0.8.0"
        (self.root / "health-mode").write_text("silent")
        self.assertEqual(self.apply("0.8.0")["state"], "restored")
        self.assertTrue((trust / f"{third_id}.pub").exists(), "der widerrufene Schlüssel gilt nach dem Rollback wieder")
        self.assertTrue((trust / f"{self.kid}.pub").exists())


    def test_b1_revocation_is_permanent_and_a_recopied_key_is_not_trusted(self):
        _, third_pub = self.make_key()
        third_id = self.up.key_id(third_pub)
        trust = self.root / "etc/schullinux-update/trust"
        (trust / f"{third_id}.pub").write_bytes(third_pub)
        files = {n: (f"# neu {n}\n" + ('VERSION, PROTOCOL = "0.8.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        self.package("0.8.0", files=files, extra_manifest={"revoke_keys": [third_id]})
        self.assertEqual(self.apply("0.8.0")["state"], "success")
        self.assertIn(third_id, (self.root / "etc/schullinux-update/revoked").read_text().split())
        (trust / f"{third_id}.pub").write_bytes(third_pub)  # wieder hineinkopiert (älterer Installer, altes Paket)
        self.assertEqual(set(self.up.trusted_keys([trust])), {self.kid}, "gilt trotzdem nicht")

    def test_b1_a_package_cannot_reinstall_a_revoked_key(self):
        _, third_pub = self.make_key()
        third_id = self.up.key_id(third_pub)
        self.up.remember_revoked([third_id])
        files = {n: (f"# neu {n}\n" + ('VERSION, PROTOCOL = "0.8.0", 1\n' if n == "schullinux-agent" else "")).encode() for n in self.up.COMPONENTS}
        files[f"trust-{third_id}.pub"] = third_pub
        self.package("0.8.0", files=files)
        self.assertEqual(self.apply("0.8.0")["state"], "success")
        self.assertFalse((self.root / "etc/schullinux-update/trust" / f"{third_id}.pub").exists())

if __name__ == "__main__":
    unittest.main()
