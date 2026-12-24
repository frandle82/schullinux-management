#!/usr/bin/env python3
"""Client-Installationspaket (.deb): Aufbau, Inhalt, Prüfsummen, Wiederholbarkeit; Einrichtungsprogramm: Fingerabdruck, Eingaben."""
import hashlib, io, json, tarfile, tempfile, unittest, unittest.mock
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import agentpkg
setup = SourceFileLoader('slmc_setup', str(ROOT / 'client/schullinux-client-setup')).load_module()


def ar_members(raw):
    assert raw[:8] == b'!<arch>\n'
    pos, out = 8, {}
    while pos < len(raw):
        header = raw[pos:pos + 60]
        assert header[58:60] == b'`\n'
        name, size = header[:16].decode().strip().rstrip('/'), int(header[48:58])
        out[name] = raw[pos + 60:pos + 60 + size]
        pos += 60 + size + size % 2
    return out


class DebTest(unittest.TestCase):
    def setUp(self):
        self.raw = agentpkg.build_deb('0.13.0')
        self.members = ar_members(self.raw)

    def test_member_order_and_names(self):
        self.assertEqual(list(self.members), ['debian-binary', 'control.tar.gz', 'data.tar.gz'])
        self.assertEqual(self.members['debian-binary'], b'2.0\n')

    def test_control(self):
        with tarfile.open(fileobj=io.BytesIO(self.members['control.tar.gz'])) as t:
            control = t.extractfile('./control').read().decode()
        for line in ('Package: schullinux-client', 'Version: 0.13.0', 'Architecture: all'):
            self.assertIn(line, control)
        self.assertTrue(control.endswith('\n'))

    def test_data_files_and_checksums(self):
        with tarfile.open(fileobj=io.BytesIO(self.members['data.tar.gz'])) as t:
            names = {m.name: m for m in t.getmembers()}
            self.assertEqual({m.type for m in names.values()} - {tarfile.REGTYPE, tarfile.DIRTYPE}, set())
            self.assertTrue(all(not n.startswith('/') and '..' not in n for n in names))
            self.assertEqual(names['./usr/sbin/schullinux-client-setup'].mode, 0o755)
            self.assertIn('./usr/lib/schullinux-client/schullinux-updater', names)
            self.assertIn('./usr/lib/schullinux-client/units/schullinux-agent.service', names)
            self.assertTrue(any(n.startswith('./usr/lib/schullinux-client/trust/') and n.endswith('.pub') for n in names))
            self.assertFalse(any('.key' in n or 'private' in n for n in names))
            data = {n[2:]: t.extractfile(m).read() for n, m in names.items() if m.isfile()}
        with tarfile.open(fileobj=io.BytesIO(self.members['control.tar.gz'])) as t:
            md5 = t.extractfile('./md5sums').read().decode().splitlines()
        self.assertEqual(len(md5), len(data))
        for line in md5:
            digest, name = line.split('  ', 1)
            self.assertEqual(hashlib.md5(data[name]).hexdigest(), digest)

    def test_reproducible(self):
        self.assertEqual(self.raw, agentpkg.build_deb('0.13.0'))


class DamagedPackageTest(unittest.TestCase):
    def test_check_reports_a_damaged_archive_without_a_traceback(self):
        """C17-046."""
        source = ROOT / 'agent-packages' / agentpkg.agent_version()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / source.name
            target.mkdir()
            for part in source.iterdir():
                (target / part.name).write_bytes(part.read_bytes())
            data = bytearray((target / 'package.tar.gz').read_bytes())
            data[200] ^= 1
            (target / 'package.tar.gz').write_bytes(bytes(data))
            out = io.StringIO()
            with unittest.mock.patch('sys.stdout', out):
                self.assertEqual(agentpkg.cmd_check(unittest.mock.Mock(out=directory, release=False)), 1)
            self.assertIn('FEHLER ' + source.name, out.getvalue())


class OldPackageHintTest(unittest.TestCase):
    def test_release_check_names_the_way_out_for_an_old_unverifiable_package(self):
        """C17-047."""
        source = sorted((ROOT / 'agent-packages').glob('*.*.*'))[0]  # irgendein Paket; nach einem Schlüsselwechsel fehlen die alten
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / '0.0.1'  # ein „altes“ Paket: nicht die aktuelle Agent-Version
            target.mkdir()
            for part in source.iterdir():
                (target / part.name).write_bytes(part.read_bytes())
            (target / 'manifest.sig').write_bytes(b'ungueltig')
            out = io.StringIO()
            with unittest.mock.patch('sys.stdout', out):
                self.assertEqual(agentpkg.cmd_check(unittest.mock.Mock(out=directory, release=True)), 1)
            self.assertIn('aus agent-packages/ entfernen', out.getvalue())


class SignedPackagesTest(unittest.TestCase):
    """Die im Repository liegenden, signierten Pakete sind echt gültig und entsprechen client/."""

    def test_committed_agent_package_and_deb_verify(self):
        self.assertEqual(agentpkg.cmd_check(unittest.mock.Mock(out=str(ROOT / 'agent-packages'))), 0)
        self.assertEqual(agentpkg.cmd_debcheck(unittest.mock.Mock(out=str(ROOT / 'agent-packages'))), 0)


class SetupTest(unittest.TestCase):
    def test_fingerprint_normalisation(self):
        digest = hashlib.sha256(b'x').hexdigest()
        colon = ':'.join(digest[i:i + 2] for i in range(0, 64, 2)).upper()
        self.assertEqual(setup.normalize(colon), digest)
        self.assertEqual(setup.normalize('SHA256:' + digest), digest)
        for bad in ('', 'abc', digest[:-1], digest + '00'):
            with self.assertRaises(ValueError):
                setup.normalize(bad)

    def test_untrusted_enrollment_file_cannot_inject_ssh_keys(self):
        with tempfile.TemporaryDirectory() as work, unittest.mock.patch.object(setup, 'STATE', Path(work)):
            good = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHrQ8hQp3wq8mZqZ0cZ3o8n0eVfWk1m3nU5qJp8s2Y1a'
            Path(work, 'enrollment.json').write_text(json.dumps({'ssh': {'transfer_public_key': good, 'maintenance_public_key': 'ssh-rsa AAAA\ncommand="x" evil'}}))
            ssh = setup.extras()['ssh']
            self.assertEqual(ssh, {'transfer_public_key': good})

    def test_fails_without_root(self):
        import os
        if os.geteuid() != 0:
            with unittest.mock.patch.object(sys, 'argv', ['x']):
                self.assertEqual(setup.main(), 1)


class SigningToolTest(unittest.TestCase):
    """Befunde B1 und B4 der Nachprüfung: Schlüssel nie lesbar für andere; Widerruf im Paket."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        trust = self.base / 'trust'
        patcher = unittest.mock.patch.object(agentpkg, 'TRUST', trust)
        patcher.start()
        self.addCleanup(patcher.stop)

    def keygen(self):
        keys = self.base / 'keys'
        keys.mkdir(mode=0o755)
        keys.chmod(0o755)  # schon vorhanden und für andere offen
        agentpkg.cmd_keygen(unittest.mock.Mock(dir=str(keys)))
        return keys

    def test_b4_key_and_directory_are_private(self):
        import os, stat
        keys = self.keygen()
        self.assertEqual(stat.S_IMODE(os.stat(keys).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(keys / 'update-signing.key').st_mode), 0o600)

    def test_b1_build_writes_revoke_keys_and_refuses_a_revoked_key_still_in_trust(self):
        keys = self.keygen()
        out = self.base / 'out'
        gone = 'a' * 16
        agentpkg.cmd_build(unittest.mock.Mock(key=str(keys / 'update-signing.key'), out=str(out), revoke=[gone]))
        manifest = json.loads(next(out.glob('*/manifest.json')).read_text())
        self.assertEqual(manifest['revoke_keys'], [gone])
        (agentpkg.TRUST / f'{gone}.pub').write_text('x')
        with self.assertRaises(SystemExit):
            agentpkg.cmd_build(unittest.mock.Mock(key=str(keys / 'update-signing.key'), out=str(out), revoke=[gone]))
        with self.assertRaises(SystemExit):  # der eigene Signaturschlüssel kann nicht widerrufen werden
            own = next(agentpkg.TRUST.glob('*.pub')).stem
            agentpkg.cmd_build(unittest.mock.Mock(key=str(keys / 'update-signing.key'), out=str(out), revoke=[own]))


if __name__ == '__main__':
    unittest.main()
