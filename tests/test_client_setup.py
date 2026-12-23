#!/usr/bin/env python3
"""Client-Einrichtung 0.14.0: Schulkonfiguration, Serveridentität vor dem Senden des Codes, Neuregistrierungsschutz, Image-Vorbereitung,
Diagnose, Polkit-Helfer, Desktop-Integration. Ein echter lokaler TLS-Server ersetzt den Managementserver; Systemdienste werden nicht berührt."""
import contextlib, hashlib, http.server, io, json, os, ssl, stat, subprocess, sys, tarfile, tempfile, threading, unittest, xml.etree.ElementTree as ET
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'client'))
import agent_server, onboarding, agentpkg
import schullinux_school as school
setup = SourceFileLoader('slmc_setup', str(ROOT / 'client/schullinux-client-setup')).load_module()
helper = SourceFileLoader('slmc_helper', str(ROOT / 'client/schullinux-setup-helper')).load_module()
gui = SourceFileLoader('slmc_gui', str(ROOT / 'client/schullinux-setup-gui')).load_module()


def openssl(*args, **kw):
    return subprocess.run(['openssl', *args], check=True, capture_output=True, **kw)


def make_cert(directory, name, key=None):
    """Selbstsigniertes Zertifikat für 127.0.0.1; mit key= wird ein vorhandener Schlüssel wiederverwendet (Erneuerung)."""
    key = key or directory / f'{name}.key'
    if not key.exists():
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
    crt = directory / f'{name}.crt'
    openssl('req', '-x509', '-new', '-key', str(key), '-days', '30', '-subj', f'/CN={name}', '-addext', 'subjectAltName=IP:127.0.0.1', '-out', str(crt))
    return key, crt


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.key, self.crt = make_cert(self.base, 'server')
        self.server_doc = None
        self.httpd = None
        agent_server.ensure_pki(self.base, ['127.0.0.1'])
        trust = self.base / 'trust'
        trust.mkdir()
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(self.base / 'sign.key'))
        (trust / 'abc.pub').write_bytes(openssl('ec', '-in', str(self.base / 'sign.key'), '-pubout').stdout)
        self.trust = trust

    def serve(self, crt=None, key=None, document=None):
        """Lokaler HTTPS-Server: liefert die Schulkonfiguration und weist das Zertifikat crt vor."""
        doc = json.dumps(document).encode() if document is not None else b'{}'

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == '/setup/school-config.json' else 404)
                self.send_header('Content-Length', str(len(self.server.doc)))
                self.end_headers()
                self.wfile.write(self.server.doc if self.path == '/setup/school-config.json' else b'')

            def log_message(self, *args):
                pass
        httpd = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        httpd.doc, self.httpd = doc, httpd
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(crt or self.crt, key or self.key)
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def document(self, port, crt=None):
        ctx = {'version': '0.14.0', 'agent_cfg': {'server_names': ['127.0.0.1'], 'port': 8444}, 'tls_cert': str(crt or self.crt), 'https_port': port,
               'agent_pki': self.base / 'agent-pki', 'trust_dirs': [self.trust]}
        return onboarding.build_school_config(ctx)

    def der(self, crt=None):
        return ssl.PEM_cert_to_DER_cert(Path(crt or self.crt).read_text())


class StatImportTest(unittest.TestCase):
    def test_root_owned_file_runs_on_an_existing_file(self):
        self.assertIn(setup.root_owned_file(__file__), (True, False))


class SchoolModuleTest(Fixture):
    def test_code_formatting_matches_typing_and_pasting(self):
        for text in ('k7mx48pwq9rt', ' K7MX 48PW Q9RT ', 'k7mx-48pw-q9rt', 'K7MX48PWQ9RTXXXXX', 'K7-MX48-PWQ9RT'):
            self.assertEqual(school.format_code(text), 'K7MX-48PW-Q9RT', text)
        self.assertEqual(school.format_code('0O1IL'), '')
        self.assertEqual(school.format_code('K7MX4'), 'K7MX-4')
        self.assertFalse(school.code_complete('K7MX-48PW'))
        self.assertTrue(school.code_complete('k7mx48pwq9rt'))

    def test_server_and_client_use_the_same_verification(self):
        doc = self.document(8443)
        self.assertEqual(school.verify(doc), onboarding.verify_school_config(doc))
        doc['config']['server']['names'] = ['10.0.0.1']
        for check in (school.verify, onboarding.verify_school_config):
            with self.assertRaises(ValueError):
                check(doc)

    def test_identity_accepts_same_key_after_certificate_renewal_and_rejects_a_new_key(self):
        config = school.verify(self.document(8443))
        self.assertTrue(school.identity_matches(config, self.der()))
        _, renewed = make_cert(self.base, 'renewed', key=self.key)
        self.assertNotEqual(self.der(), self.der(renewed))
        self.assertTrue(school.identity_matches(config, self.der(renewed)), 'gleicher Schlüssel, neues Zertifikat')
        _, foreign = make_cert(self.base, 'foreign')
        self.assertFalse(school.identity_matches(config, self.der(foreign)))
        self.assertFalse(school.identity_matches(config, b'kein zertifikat'))


def document_fp(test, port):
    return test.document(port)['config']['server']['tls_sha256']


class TrustTest(Fixture):
    def args(self, **kw):
        values = dict(server=None, port=None, config=None, fingerprint=None, config_fingerprint=None, auto=False)
        values.update(kw)
        return type('A', (), values)()

    def test_config_file_gives_pins_and_server(self):
        port = self.serve()
        path = self.base / 'schulkonfiguration.json'
        path.write_text(json.dumps(self.document(port)))
        trust, document = setup.establish_trust(self.args(config=str(path), config_fingerprint=document_fp(self, port)))
        self.assertEqual((trust.method, trust.server, trust.port), ('config', '127.0.0.1', port))
        self.assertTrue(trust.matches(self.der()))
        self.assertEqual(document['config']['server']['names'], ['127.0.0.1'])

    def test_tampered_or_garbage_config_file_is_refused(self):
        doc = self.document(8443)
        doc['config']['server']['tls_sha256'] = '0' * 64
        path = self.base / 'x.json'
        for content in (json.dumps(doc), 'kein json', '{}', json.dumps({'config': {}, 'signature': 'x'})):
            path.write_text(content)
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                setup.establish_trust(self.args(config=str(path)))

    def test_manual_fingerprint_is_the_expert_path(self):
        fingerprint = hashlib.sha256(self.der()).hexdigest()
        trust, document = setup.establish_trust(self.args(server='127.0.0.1', fingerprint=fingerprint.upper()))
        self.assertEqual((trust.method, document), ('fingerprint', None))
        self.assertTrue(trust.matches(self.der()))
        self.assertFalse(trust.matches(b'anderes'))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            setup.establish_trust(self.args(server='127.0.0.1', fingerprint='abc'))

    def test_https_fetch_uses_only_the_system_trust_store(self):
        port = self.serve(document=self.document(8443))
        with patch.dict(os.environ, {'SSL_CERT_FILE': str(self.crt)}):
            config, document = setup.fetch_config('127.0.0.1', port)
        self.assertEqual(config['server']['names'], ['127.0.0.1'])
        other = self.base / 'other'
        other.mkdir()
        _, unrelated = make_cert(other, 'unrelated')
        with patch.dict(os.environ, {'SSL_CERT_FILE': str(unrelated)}), self.assertRaises(ssl.SSLError):
            setup.fetch_config('127.0.0.1', port)

    def test_untrusted_server_without_config_stops_in_json_mode_without_prompt(self):
        port = self.serve(document=self.document(8443))
        other = self.base / 'other'
        other.mkdir()
        _, unrelated = make_cert(other, 'unrelated')
        out = io.StringIO()
        with patch.object(setup, 'JSON', True), patch.dict(os.environ, {'SSL_CERT_FILE': str(unrelated)}), contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            setup.establish_trust(self.args(server='127.0.0.1', port=port))
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(events[-1]['code'], 'trust-missing')
        self.assertFalse(events[-1]['ok'])


class MainFlowTest(Fixture):
    """setup.main() mit echtem TLS-Server; nur Systemzugriffe sind ersetzt."""

    def setUp(self):
        super().setUp()
        lib = self.base / 'lib'
        lib.mkdir()
        (lib / 'install-agent-client.sh').write_text('#!/bin/bash\n')
        self.calls = []
        self.registered = False
        school_file = self.base / 'school.json'
        for p in (patch.object(setup, 'LIB', lib), patch.object(setup, 'SCHOOL', school_file), patch.object(setup, 'STATE', self.base / 'state'),
                  patch.object(setup.os, 'geteuid', lambda: 0), patch.object(setup, 'os_ok', lambda: (True, 'Xubuntu')), patch.object(setup, 'prerequisites', lambda: (True, '')),
                  patch.object(setup, 'registered', lambda: self.registered), patch.object(setup, 'device_id', lambda: 7),
                  patch.object(setup, 'enroll', self.fake_enroll), patch.object(setup, 'extras', lambda: {'features': {'files': True}}),
                  patch.object(setup, 'install_feature_scripts', lambda *a: self.calls.append(('install',)) or True),
                  patch.object(setup, 'wait_for_agent', lambda since: True), patch.object(setup, 'report', lambda **kw: True),
                  patch.object(setup, 'diagnose', lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        self.school_file = school_file
        setup.results.clear()

    def fake_enroll(self, url, fingerprint, code):
        self.calls.append(('enroll', url, fingerprint, code))
        return True, ''

    def main(self, *argv, stdin='', confirm=True):
        argv = list(argv)
        if confirm and '--config' in argv and '--config-fingerprint' not in argv:
            document = json.loads(Path(argv[argv.index('--config') + 1]).read_text())
            argv += ['--config-fingerprint', document['config']['server']['tls_sha256']]
        out = io.StringIO()
        with patch.object(sys, 'argv', ['setup', *argv]), patch.object(sys, 'stdin', io.StringIO(stdin)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = setup.main()
            except SystemExit as exit_:
                code = exit_.code
        setup.JSON = False
        setup.results.clear()
        return code, out.getvalue()

    def config_file(self, port, crt=None):
        path = self.base / 'schulkonfiguration.json'
        path.write_text(json.dumps(self.document(port, crt)))
        return str(path)

    def test_success_with_config_sends_code_only_after_identity_and_saves_the_config(self):
        port = self.serve()
        code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', stdin='k7mx-48pw-q9rt\n')
        self.assertEqual(code, 0, out)
        enroll = [c for c in self.calls if c[0] == 'enroll']
        self.assertEqual(len(enroll), 1)
        self.assertEqual(enroll[0][1], f'https://127.0.0.1:{port}')
        self.assertEqual(enroll[0][2], hashlib.sha256(self.der()).hexdigest(), 'dem Agenten wird das tatsächlich geprüfte Zertifikat übergeben')
        self.assertEqual(enroll[0][3], 'K7MX-48PW-Q9RT')
        self.assertNotIn('K7MX', out, 'der Code erscheint nie in der Ausgabe')
        events = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(events[-1]['event'], 'result')
        self.assertTrue(events[-1]['ok'])
        self.assertTrue(self.school_file.is_file())
        self.assertEqual(stat.S_IMODE(self.school_file.stat().st_mode), 0o644)
        saved = json.loads(self.school_file.read_text())
        self.assertEqual(school.verify(saved)['server']['names'], ['127.0.0.1'])
        self.assertNotIn('PRIVATE', self.school_file.read_text())

    def test_wrong_server_certificate_sends_nothing(self):
        other = self.base / 'other'
        other.mkdir()
        key, crt = make_cert(other, 'evil')
        port = self.serve(crt=crt, key=key)  # Server weist ein anderes Zertifikat vor als die Schulkonfiguration festlegt
        code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 1)
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'], [], 'ohne bestätigte Serveridentität wird kein Code gesendet')
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'identity-mismatch')
        self.assertFalse(self.school_file.exists())

    def test_renewed_certificate_with_same_key_is_accepted(self):
        port = self.serve()
        config = self.config_file(port)
        _, renewed = make_cert(self.base, 'renewed', key=self.key)
        port2 = self.serve(crt=renewed)
        doc = json.loads(Path(config).read_text())
        doc['config']['server']['https_port'] = port2  # Port ändert Konfiguration; neu signieren
        Path(config).write_text(json.dumps(self.document(port2)))
        code, out = self.main('--json', '--config', config, '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 0, out)

    def test_a_config_file_needs_the_fingerprint_confirmed_before_anything_is_sent_or_stored(self):
        port = self.serve()
        config = self.config_file(port)
        code, out = self.main('--json', '--config', config, '--code-stdin', stdin='K7MX-48PW-Q9RT\n', confirm=False)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'config-unconfirmed')
        self.assertEqual(self.calls, [])
        self.assertFalse(setup.SCHOOL.exists())
        code, out = self.main('--json', '--config', config, '--config-fingerprint', '0' * 64, '--code-stdin', stdin='K7MX-48PW-Q9RT\n', confirm=False)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'config-unconfirmed')
        self.assertEqual(self.calls, [])

    def test_repair_trusts_only_the_root_owned_school_config_not_the_agent_directory(self):
        port = self.serve()
        document = self.document(port)
        config = school.verify(document)
        state = self.base / 'state'
        state.mkdir(exist_ok=True)
        (state / 'agent.json').write_text(json.dumps({'agent_url': 'https://boese.example:8444'}))
        (state / 'ca.crt').write_text('-----BEGIN CERTIFICATE-----\nFAKE\n-----END CERTIFICATE-----\n')
        with patch.object(setup, 'STATE', state), patch.object(setup, 'stored_config', lambda: None):
            with self.assertRaises(ValueError):
                setup.trusted_target()
        with patch.object(setup, 'STATE', state), patch.object(setup, 'stored_config', lambda: config):
            with self.assertRaises(ValueError):
                setup.trusted_target()  # lokale CA weicht vom Fingerabdruck der Schulkonfiguration ab
            (state / 'ca.crt').unlink()
            host, agent_port, ca_pem = setup.trusted_target()
        self.assertEqual(host, config['server']['names'][0])
        self.assertEqual(agent_port, int(config['server']['agent_port']))
        self.assertEqual(ca_pem, config['agent_ca_pem'])
        source = (ROOT / 'client/schullinux-client-setup').read_text()
        self.assertIn('mtls("GET", "/v1/setup-extras", trusted=True)', source)

    def repair_env(self):
        self.registered = True
        (self.base / 'state').mkdir(exist_ok=True)
        (self.base / 'state' / 'agent.json').write_text(json.dumps({'agent_url': 'https://127.0.0.1:8444'}))
        server_cert = self.base / 'server-cert.pem'
        server_cert.write_text(self.crt.read_text() if hasattr(self.crt, 'read_text') else Path(self.crt).read_text())
        return patch.object(setup, 'SERVER_CERT', server_cert), patch.object(setup, 'mtls', lambda *a, **k: {})

    def test_repair_without_any_stored_config_asks_for_one_and_changes_nothing(self):
        env = self.repair_env()
        with env[0], env[1]:
            code, out = self.main('--json', '--repair')
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'config-needed')
        self.assertFalse(self.school_file.exists())
        self.assertEqual(self.calls, [])

    def test_repair_adopts_a_confirmed_config_file_and_keeps_the_registration(self):
        port = self.serve()
        env = self.repair_env()
        with env[0], env[1]:
            code, out = self.main('--json', '--repair', '--config', self.config_file(port))
        self.assertEqual(code, 0, out)
        self.assertTrue(self.school_file.is_file(), 'Vertrauensanker wurde gespeichert')
        self.assertIn(('install',), self.calls)
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'], [])

    def serve_config(self):
        port = self.serve()
        self.httpd.doc = json.dumps(self.document(port)).encode()
        return port, hashlib.sha256(self.der()).hexdigest()

    def test_enrollment_by_fingerprint_stores_the_school_config(self):
        port, fingerprint = self.serve_config()
        code, out = self.main('--json', '--server', '127.0.0.1', '--port', str(port), '--fingerprint', fingerprint, '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 0, out)
        self.assertEqual(school.verify(json.loads(self.school_file.read_text()))['server']['tls_sha256'], fingerprint)

    def test_repair_by_fingerprint_stores_the_config_and_refuses_a_wrong_one(self):
        port, fingerprint = self.serve_config()
        env = self.repair_env()
        with env[0], env[1]:
            code, out = self.main('--json', '--repair', '--port', str(port), '--fingerprint', '0' * 64)
            self.assertEqual(code, 1)
            self.assertFalse(self.school_file.exists())
            code, out = self.main('--json', '--repair', '--port', str(port), '--fingerprint', fingerprint)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.school_file.is_file())
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'], [])

    def autosetup(self, port):
        path = self.base / 'autosetup.json'
        path.write_text(json.dumps({'config': self.document(port), 'code': 'K7MX-48PW-Q9RT'}))
        os.chmod(path, 0o600)
        return path, patch.object(setup, 'AUTOSETUP', path), None

    def test_setup_package_enrolls_without_any_input_and_removes_the_code(self):
        port = self.serve()
        path, place, user = self.autosetup(port)
        with place, patch.object(setup.os, 'geteuid', lambda: 0), patch.object(setup.os, 'stat', self.root_stat()):
            code, out = self.main('--auto')
        self.assertEqual(code, 0, out)
        self.assertFalse(path.exists())
        self.assertNotIn('K7MX', out)
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'][0][3], 'K7MX-48PW-Q9RT')
        self.assertTrue(self.school_file.is_file())

    def root_stat(self):
        real = os.stat

        def fake(path, *a, **k):
            info = real(path, *a, **k)
            if str(path).endswith('autosetup.json'):
                return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, 0, 0, info.st_size, info.st_atime, info.st_mtime, info.st_ctime))
            return info
        return fake

    def test_setup_package_with_a_spent_code_repairs_the_existing_registration(self):
        port = self.serve()
        path, place, _user = self.autosetup(port)
        env = self.repair_env()
        with place, env[0], env[1], patch.object(setup.os, 'stat', self.root_stat()), patch.object(setup, 'enroll', lambda *a: (False, 'Code verbraucht')):
            code, out = self.main('--auto')
        self.assertEqual(code, 0, out)
        self.assertTrue(self.school_file.is_file())
        self.assertIn(('install',), self.calls)

    def test_repair_refuses_an_unconfirmed_file_and_a_foreign_server(self):
        port = self.serve()
        env = self.repair_env()
        with env[0], env[1]:
            code, out = self.main('--json', '--repair', '--config', self.config_file(port), confirm=False)
            self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'config-unconfirmed')
            foreign_key, foreign = make_cert(self.base, 'foreign')
            port2 = self.serve(crt=foreign, key=foreign_key)
            code, out = self.main('--json', '--repair', '--config', self.config_file(port2))  # Konfiguration pinnt self.crt, der Server weist ein fremdes Zertifikat vor
            self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'identity-mismatch')
        self.assertFalse(self.school_file.exists())
        self.assertEqual(self.calls, [])

    def test_unreachable_server_is_reported_without_sending(self):
        port = self.serve()
        config = self.config_file(port + 1 if port < 65000 else port - 1)
        code, out = self.main('--json', '--config', config, '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'server-unreachable')
        self.assertEqual(self.calls, [])

    def test_invalid_code_formats_are_refused_before_contacting_enroll(self):
        port = self.serve()
        for bad in ('', 'kurz', 'K7MX-48PW', 'K7MX-48PW-Q9R0', 'K7MX-48PW-Q9RT-XXXX'):
            code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', stdin=bad + '\n')
            self.assertEqual(code, 1, bad)
            self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'code-format', bad)
        self.assertEqual(self.calls, [])

    def test_registered_device_is_not_registered_again_by_accident(self):
        port = self.serve()
        self.registered = True
        code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'already-registered')
        self.assertEqual(self.calls, [])
        code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', '--reenroll', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 0, out)
        self.assertEqual(len([c for c in self.calls if c[0] == 'enroll']), 1)

    def test_stored_school_config_is_used_without_further_input(self):
        port = self.serve()
        self.school_file.write_text(Path(self.config_file(port)).read_text())
        code, out = self.main('--json', '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'][0][1], f'https://127.0.0.1:{port}')

    def test_migrate_does_not_need_a_code_and_never_enrolls(self):
        port = self.serve()
        self.registered = True
        code, out = self.main('--json', '--migrate', '--config', self.config_file(port))
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in self.calls if c[0] == 'enroll'], [])

    def test_repair_requires_a_registration_and_keeps_the_identity(self):
        code, out = self.main('--json', '--repair')
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.splitlines()[-1])['code'], 'not-registered')

    def test_failed_enrollment_reports_the_server_refusal_not_success(self):
        port = self.serve()
        with patch.object(setup, 'enroll', lambda *a: (False, 'Registrierungscode ungültig')):
            code, out = self.main('--json', '--config', self.config_file(port), '--code-stdin', stdin='K7MX-48PW-Q9RT\n')
        self.assertEqual(code, 1)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((last['ok'], last['code']), (False, 'enroll-refused'))
        self.assertFalse(self.school_file.exists(), 'bei abgelehntem Code wird nichts gespeichert')

    def test_status_is_json_and_needs_no_code(self):
        with patch.object(setup, 'stored_config', lambda: None):
            code, out = self.main('--status', '--json')
        self.assertEqual(code, 0)
        event = json.loads(out)
        self.assertEqual((event['event'], event['registered'], event['device_id']), ('status', False, 7))


class ImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = self.base = Path(self.tmp.name)
        (base / 'state' / 'update').mkdir(parents=True)
        (base / 'ssh').mkdir()
        for name in ('client.key', 'client.crt', 'ca.crt', 'agent.json', 'health.json', 'enrollment.json', 'client.key.pending', 'client.csr'):
            (base / 'state' / name).write_text('x')
        (base / 'state' / 'update' / 'job').write_text('x')
        for name in ('ssh_host_ed25519_key', 'ssh_host_ed25519_key.pub', 'ssh_host_rsa_key', 'sshd_config'):
            (base / 'ssh' / name).write_text('x')
        (base / 'machine-id').write_text('0123456789abcdef0123456789abcdef\n')
        (base / 'school.json').write_text('{"public": true}')
        self.cmds = []
        self.student = False
        self.registered = True

        def fake_run(args, **kw):
            self.cmds.append(list(args))
            if args[0] == 'pgrep':
                return subprocess.CompletedProcess(args, 0 if self.student else 1, stdout='')
            return subprocess.CompletedProcess(args, 0, stdout='enabled' if 'is-enabled' in args else '')
        for p in (patch.object(setup, 'STATE', base / 'state'), patch.object(setup, 'SSH_DIR', base / 'ssh'), patch.object(setup, 'MACHINE_ID', base / 'machine-id'),
                  patch.object(setup, 'SCHOOL', base / 'school.json'), patch.object(setup, 'run', fake_run), patch.object(setup.socket, 'gethostname', lambda: 'terra-ref'),
                  patch.object(setup, 'registered', lambda: all((base / 'state' / n).exists() for n in ('agent.json', 'client.crt', 'client.key', 'ca.crt'))),
                  patch.object(setup, 'device_id', lambda: 9)):
            p.start()
            self.addCleanup(p.stop)
        setup.results.clear()
        self.addCleanup(setup.results.clear)

    def prepare(self, **kw):
        args = type('A', (), {'yes': False, 'confirm_hostname': None, **kw})()
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            try:
                code = setup.prepare_image(args)
            except SystemExit as exit_:
                code = exit_.code
        setup.results.clear()
        return code, out.getvalue()

    def untouched(self):
        return all((self.base / 'state' / n).exists() for n in ('client.key', 'client.crt')) and (self.base / 'machine-id').read_text().strip() != '' and (self.base / 'ssh' / 'ssh_host_ed25519_key').exists()

    def test_registered_device_needs_the_hostname_and_yes_is_not_enough(self):
        for kw in ({}, {'yes': True}, {'confirm_hostname': 'falscher-name'}, {'yes': True, 'confirm_hostname': ''}):
            with patch('builtins.input', return_value='nein'):
                code, _ = self.prepare(**kw)
            self.assertEqual(code, 1, kw)
            self.assertTrue(self.untouched(), kw)
        self.assertNotIn(['systemctl', 'disable', 'schullinux-agent.service'], self.cmds)

    def test_logged_in_student_blocks_image_preparation(self):
        self.student = True
        code, _ = self.prepare(confirm_hostname='terra-ref')
        self.assertEqual(code, 1)
        self.assertTrue(self.untouched())

    def test_confirmed_preparation_removes_every_device_identity_and_keeps_the_public_config(self):
        code, out = self.prepare(confirm_hostname='terra-ref')
        self.assertEqual(code, 0, out)
        state = {p.name for p in (self.base / 'state').iterdir()}
        self.assertEqual(state, set(), 'Schlüssel, Zertifikate, Registrierung, Anträge, Update-Reste')
        self.assertEqual(list((self.base / 'ssh').glob('ssh_host_*')), [])
        self.assertTrue((self.base / 'ssh' / 'sshd_config').exists(), 'Konfiguration bleibt, nur Hostschlüssel gehen')
        self.assertEqual((self.base / 'machine-id').read_text(), '')
        self.assertEqual((self.base / 'school.json').read_text(), '{"public": true}')
        self.assertIn(['systemctl', 'disable', 'schullinux-agent.service'], self.cmds)
        self.assertIn(['systemctl', 'enable', 'schullinux-firstboot.service'], self.cmds, 'Neuerzeugung der Hostschlüssel beim ersten Start')

    def test_unregistered_reference_machine_only_needs_a_confirmation(self):
        for name in ('client.key', 'client.crt', 'ca.crt', 'agent.json'):
            (self.base / 'state' / name).unlink()
        with patch('builtins.input', return_value='nein'):
            self.assertEqual(self.prepare()[0], 1)
        self.assertTrue((self.base / 'machine-id').read_text())
        self.assertEqual(self.prepare(yes=True)[0], 0)
        self.assertEqual((self.base / 'machine-id').read_text(), '')


class DiagnoseTest(unittest.TestCase):
    def test_diagnose_reports_only_known_checks_and_never_green_for_missing_things(self):
        with patch.object(setup, 'registered', lambda: False), patch.object(setup, 'run', lambda args, **kw: subprocess.CompletedProcess(args, 1, stdout='')), \
                patch.object(setup, 'STATE', Path('/nonexistent-state')):
            checks = setup.diagnose()
        ids = [c['id'] for c in checks]
        self.assertEqual(len(ids), len(set(ids)))
        server = (ROOT / 'onboarding.py').read_text()
        for c in checks:
            self.assertIn(c['group'], onboarding.CHECK_GROUPS)
            self.assertIn(c['state'], onboarding.CHECK_STATES)
            self.assertIn(c['level'], onboarding.CHECK_LEVELS)
            self.assertRegex(c['id'], onboarding.CHECK_ID.pattern)
            self.assertIn(f'"{c["id"]}"', server, 'der Server kennt diese Prüfung')
            self.assertLessEqual(len(c['detail']), 200)
        by = {c['id']: c for c in checks}
        self.assertEqual(by['device_cert']['state'], 'error')
        self.assertEqual(by['agent_service']['state'], 'error')
        self.assertNotEqual(by['sftp']['state'], 'ok')

    def test_diagnose_changes_nothing(self):
        source = (ROOT / 'client/schullinux-client-setup').read_text()
        body = source[source.index('def diagnose():'):source.index('def run_diagnose')]
        for forbidden in ('restart', 'reboot', 'poweroff', 'xdotool', 'systemctl", "start', 'unlink', 'write_text', 'rmtree', 'nft", "add'):
            self.assertNotIn(forbidden, body, forbidden)

    def test_session_agent_check_is_a_proc_check_not_a_name_search(self):
        source = (ROOT / 'client/schullinux-client-setup').read_text()
        self.assertNotIn('"pgrep", "-f"', source)

    def test_report_gives_up_after_two_failures_so_setup_never_waits_on_a_dead_server(self):
        calls = []

        def fail(*a, **k):
            calls.append(1)
            raise OSError('weg')
        with patch.object(setup, 'registered', lambda: True), patch.object(setup, 'mtls', fail), patch.object(setup, 'REPORT_FAILS', [0]):
            for _ in range(6):
                setup.report(steps=[{'id': 'agent', 'state': 'ok'}])
        self.assertEqual(len(calls), 2)

    def test_clean_extras_drops_foreign_keys_and_non_boolean_switches(self):
        good = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHrQ8hQp3wq8mZqZ0cZ3o8n0eVfWk1m3nU5qJp8s2Y1a'
        clean = setup.clean_extras({'ssh': {'transfer_public_key': good, 'maintenance_public_key': 'command="x" ssh-ed25519 AAAA'}, 'features': {'files': True, 'internet': 'ja'},
                                    'school_networks': ['10.1.0.0/16', '; rm -rf /']})
        self.assertEqual(clean['ssh'], {'transfer_public_key': good})
        self.assertEqual(clean['features'], {'files': True})
        self.assertEqual(clean['school_networks'], ['10.1.0.0/16'])


class SessionAgentProcTest(unittest.TestCase):
    """Gefälschte /proc-Struktur: nur der installierte Sitzungs-Agent des Schülers zählt, nicht jeder Prozess mit dem Namen im Text."""
    STUDENT_UID = 1500

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        self.proc = self.base / 'proc'
        self.proc.mkdir()
        self.agent = self.base / 'libexec' / 'schullinux-session-agent'
        self.agent.parent.mkdir()
        self.agent.write_text('x')
        (self.base / 'usr-bin').mkdir()
        (self.base / 'usr-bin' / 'python3').write_text('x')
        (self.base / 'home').mkdir()
        (self.base / 'home' / 'python3').write_text('x')
        self.n = 100
        patcher = patch.object(setup, 'root_owned_file', lambda path: True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, args, exe=None, uid=None):
        self.n += 1
        d = self.proc / str(self.n)
        d.mkdir()
        uid = self.STUDENT_UID if uid is None else uid
        (d / 'status').write_text(f'Name:\tx\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n')
        (d / 'cmdline').write_bytes(b'\0'.join(a.encode() for a in args) + b'\0')
        os.symlink(exe or self.base / 'usr-bin' / 'python3', d / 'exe')

    def running(self, agent=None):
        ok = lambda path: str(path).startswith(str(self.base / 'usr-bin'))
        return setup.session_agent_running(proc=str(self.proc), agent=agent or self.agent, uid=self.STUDENT_UID, interpreter_ok=ok)

    def test_real_supervisor_is_found(self):
        self.assertFalse(self.running())
        self.add(['/usr/bin/python3', '-I', str(self.agent)])
        self.assertTrue(self.running())

    def test_child_form_is_found(self):
        self.add(['/usr/bin/python3', '-I', str(self.agent), '--child'])
        self.assertTrue(self.running())

    def test_name_in_any_other_process_does_not_count(self):
        self.add(['sleep', 'schullinux-session-agent'])
        self.add(['grep', '-f', 'schullinux-session-agent'])
        self.add(['/usr/bin/python3', '-I', '/home/schueler/schullinux-session-agent'])
        self.add(['/usr/bin/python3', '-I', str(self.agent), '--other'])
        self.add(['/usr/bin/python3', '-I', str(self.agent), '--child', 'x'])
        self.add(['/usr/bin/python3', '-c', 'import time', str(self.agent)])
        self.assertFalse(self.running())

    def test_copied_interpreter_in_student_directory_does_not_count(self):
        self.add(['/home/schueler/python3', '-I', str(self.agent)], exe=self.base / 'home' / 'python3')
        self.assertFalse(self.running())

    def test_other_user_does_not_count(self):
        self.add(['/usr/bin/python3', '-I', str(self.agent)], uid=0)
        self.add(['/usr/bin/python3', '-I', str(self.agent)], uid=1501)
        self.assertFalse(self.running())

    def test_mixed_real_and_effective_uid_does_not_count(self):
        self.add(['/usr/bin/python3', '-I', str(self.agent)])
        (self.proc / str(self.n) / 'status').write_text(f'Uid:\t{self.STUDENT_UID}\t0\t0\t0\n')
        self.assertFalse(self.running())

    def test_agent_file_must_be_root_owned_and_not_a_symlink(self):
        self.add(['/usr/bin/python3', '-I', str(self.agent)])
        with patch.object(setup, 'root_owned_file', lambda path: False):
            self.assertFalse(self.running())
        link = self.base / 'libexec' / 'link'
        os.symlink(self.agent, link)
        self.add(['/usr/bin/python3', '-I', str(link)])
        self.assertFalse(self.running(agent=link))

    def test_vanished_or_unreadable_process_is_skipped(self):
        broken = self.proc / '7'
        broken.mkdir()
        (broken / 'status').write_text(f'Uid:\t{self.STUDENT_UID}\t{self.STUDENT_UID}\t{self.STUDENT_UID}\t{self.STUDENT_UID}\n')
        self.add(['/usr/bin/python3', '-I', str(self.agent)])
        self.assertTrue(self.running())

    def test_interpreter_must_live_in_a_system_directory(self):
        self.assertFalse(setup.system_interpreter(str(self.base / 'home' / 'python3')))
        self.assertFalse(setup.system_interpreter('/home/schueler/python3'))
        self.assertFalse(setup.system_interpreter('/tmp/usr/bin/python3'))


class UpdateKeyCompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.trust = self.base / 'trust'
        self.trust.mkdir()
        self.revoked = self.base / 'revoked'

    def key(self, name):
        key = self.base / f'{name}.key'
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        return openssl('ec', '-in', str(key), '-pubout').stdout.decode()

    def install(self, name, pem):
        (self.trust / f'{name}.pub').write_text(pem)
        return school.update_key_id(pem)

    def config(self, *pems, ids=None):
        return {'update_keys': [{'id': (ids or ['k%d' % i for i in range(len(pems))])[i], 'public_key_pem': p} for i, p in enumerate(pems)]}

    def compare(self, config):
        with patch.object(setup, 'UPDATE_TRUST', self.trust), patch.object(setup, 'UPDATE_REVOKED', self.revoked):
            return setup.update_key_state(config)

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.trust.iterdir()}

    def test_same_keys_are_ok(self):
        a, b = self.key('a'), self.key('b')
        self.install('a', a), self.install('b', b)
        self.assertEqual(self.compare(self.config(a, b))[:2], ('ok', 'update_keys_ok'))

    def test_unknown_key_in_the_school_config_is_an_error_and_is_not_adopted(self):
        a, rogue = self.key('a'), self.key('rogue')
        self.install('a', a)
        before = self.snapshot()
        state, code, text = self.compare(self.config(a, rogue))
        self.assertEqual((state, code), ('error', 'update_keys_mismatch'))
        self.assertIn(school.update_key_id(rogue), text)
        self.assertIn('Nicht übernommen', text)
        self.assertEqual(self.snapshot(), before)

    def test_config_label_cannot_pass_for_an_installed_key(self):
        a, rogue = self.key('a'), self.key('rogue')
        self.install('a', a)
        self.assertEqual(self.compare(self.config(rogue, ids=['a']))[:2], ('error', 'update_keys_mismatch'))

    def test_client_with_additional_keys_only_gets_a_hint(self):
        a, b = self.key('a'), self.key('b')
        self.install('a', a), self.install('b', b)
        self.assertEqual(self.compare(self.config(a))[:2], ('needs', 'update_keys_extra'))

    def test_revoked_key_in_the_config_is_an_error_even_if_the_file_is_still_there(self):
        a, b = self.key('a'), self.key('b')
        self.install('a', a)
        gone = self.install('b', b)
        self.revoked.write_text(gone + '\n')
        state, code, text = self.compare(self.config(a, b))
        self.assertEqual((state, code), ('error', 'update_keys_mismatch'))
        self.assertIn('widerrufen', text)

    def test_invalid_entries_are_an_error(self):
        a = self.key('a')
        self.install('a', a)
        rsa = self.base / 'rsa.key'
        openssl('genrsa', '-out', str(rsa), '2048')
        rsa_pub = openssl('rsa', '-in', str(rsa), '-pubout').stdout.decode()
        for bad in ({'update_keys': 'x'}, {}, self.config(a, 'kein Schlüssel'), self.config(a, rsa_pub), {'update_keys': [None]}):
            self.assertEqual(self.compare(bad)[:2], ('error', 'update_keys_invalid'), bad)

    def test_empty_trust_directory_with_keys_in_config_is_an_error(self):
        self.assertEqual(self.compare(self.config(self.key('a')))[:2], ('error', 'update_keys_mismatch'))

    def diagnose(self, stored):
        with patch.object(setup, 'registered', lambda: False), patch.object(setup, 'run', lambda args, **kw: subprocess.CompletedProcess(args, 1, stdout='')), \
                patch.object(setup, 'STATE', Path('/nonexistent-state')), patch.object(setup, 'UPDATE_TRUST', self.trust), patch.object(setup, 'UPDATE_REVOKED', self.revoked), \
                patch.object(setup, 'stored_config', lambda: stored), patch.object(Path, 'is_file', lambda path, real=Path.is_file: real(path) or str(path).endswith('schullinux-updater')):
            return {c['id']: c for c in setup.diagnose()}

    def test_diagnose_reports_the_mismatch_with_a_code_and_never_touches_the_trust_anchor(self):
        a, rogue = self.key('a'), self.key('rogue')
        self.install('a', a)
        before = self.snapshot()
        by = self.diagnose(self.config(a, rogue))
        self.assertEqual(by['auto_updates']['state'], 'error')
        self.assertTrue(by['auto_updates']['detail'].startswith('update_keys_mismatch:'), by['auto_updates']['detail'])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.revoked.exists())

    def test_diagnose_without_stored_config_keeps_the_old_result(self):
        self.install('a', self.key('a'))
        self.assertEqual(self.diagnose(None)['auto_updates']['state'], 'ok')

    def test_the_client_setup_never_writes_the_trust_anchor(self):
        source = (ROOT / 'client/schullinux-client-setup').read_text()
        for line in (l for l in source.splitlines() if 'UPDATE_TRUST' in l or 'UPDATE_REVOKED' in l or 'schullinux-update/trust' in l):
            for forbidden in ('write', 'copy', 'move', 'replace', 'symlink', 'mkdir', 'chmod', 'unlink'):
                self.assertNotIn(forbidden, line, line)


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs = []

        def fake_run(args, **kw):
            self.runs.append((list(args), kw.get('input')))
            return subprocess.CompletedProcess(args, 0)
        for p in (patch.object(helper.os, 'geteuid', lambda: 0), patch.object(helper, 'RUN_DIR', self.tmp.name), patch.object(helper.subprocess, 'run', fake_run)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, action, request):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['helper'] + ([action] if action else [])), patch.object(sys, 'stdin', io.StringIO(json.dumps(request) if not isinstance(request, str) else request)), contextlib.redirect_stdout(out):
            return helper.main(), out.getvalue()

    def test_only_fixed_actions_are_possible(self):
        for action in ('', 'sh', 'enroll; id', '../enroll', 'ENROLL', 'prepare-image', 'config'):
            code, _ = self.call(action, {})
            self.assertEqual(code, 2, action)
        self.assertEqual(self.runs, [])
        with patch.object(sys, 'argv', ['helper', 'status', 'extra']):
            self.assertEqual(helper.main(), 2)

    def test_requires_root(self):
        with patch.object(helper.os, 'geteuid', lambda: 1000):
            self.assertEqual(self.call('status', {})[0], 2)
        self.assertEqual(self.runs, [])

    def test_enroll_passes_the_code_by_stdin_never_on_the_command_line(self):
        code, _ = self.call('enroll', {'code': 'k7mx-48pw-q9rt', 'args': ['--evil'], 'extra': 'x'})
        self.assertEqual(code, 0)
        args, stdin = self.runs[0]
        self.assertEqual(args, ['/usr/sbin/schullinux-client-setup', '--json', '--code-stdin'])
        self.assertEqual(stdin, 'K7MX-48PW-Q9RT\n')
        self.assertFalse(any('K7MX' in a for a in args))

    def test_bad_codes_never_reach_the_setup_program(self):
        for bad in ('', 'abc', 'K7MX-48PW-Q9R0', 'K7MX-48PW-Q9RT; id', '$(id)', 'K7MX-48PW-Q9RT-XXXX', None, 12):
            code, out = self.call('enroll', {'code': bad})
            self.assertEqual(code, 2, bad)
            self.assertEqual(json.loads(out)['code'], 'code-format')
        self.assertEqual(self.runs, [])

    def test_server_and_fingerprint_are_validated_and_only_forwarded_for_enrollment(self):
        self.call('enroll', {'code': 'K7MX-48PW-Q9RT', 'server': '10.1.1.26', 'fingerprint': 'AB' * 32})
        args = self.runs[-1][0]
        self.assertEqual(args[args.index('--server') + 1], '10.1.1.26')
        self.assertEqual(args[args.index('--fingerprint') + 1], 'ab' * 32)
        self.runs.clear()
        self.call('enroll', {'code': 'K7MX-48PW-Q9RT', 'server': '10.1.1.26; id', 'fingerprint': 'zz'})
        args = self.runs[-1][0]
        self.assertNotIn('--server', args)
        self.assertNotIn('--fingerprint', args)
        self.runs.clear()
        self.call('diagnose', {'server': '10.1.1.26', 'fingerprint': 'ab' * 32})
        self.assertEqual(self.runs[-1][0], ['/usr/sbin/schullinux-client-setup', '--json', '--diagnose', '--report'])

    def test_config_arrives_as_data_in_a_private_temporary_file_and_is_not_a_user_path(self):
        seen = {}

        def capture(args, **kw):
            path = Path(args[args.index('--config') + 1])
            seen['mode'] = stat.S_IMODE(path.stat().st_mode)
            seen['content'] = json.loads(path.read_text())
            seen['path'] = path
            return subprocess.CompletedProcess(args, 0)
        with patch.object(helper.subprocess, 'run', capture):
            self.call('enroll', {'code': 'K7MX-48PW-Q9RT', 'config': {'config': {'a': 1}, 'signature': 'x'}, 'config_path': '/etc/shadow'})
        self.assertEqual(seen['mode'], 0o600)
        self.assertEqual(seen['content']['config'], {'a': 1})
        self.assertTrue(str(seen['path']).startswith(self.tmp.name))
        self.assertFalse(seen['path'].exists(), 'die temporäre Datei wird entfernt')

    def test_environment_is_minimal(self):
        captured = {}
        with patch.object(helper.subprocess, 'run', lambda args, **kw: captured.update(kw) or subprocess.CompletedProcess(args, 0)):
            with patch.dict(os.environ, {'SCHULLINUX_CLIENT_LIB': '/tmp/evil', 'PYTHONPATH': '/tmp/evil', 'LD_PRELOAD': '/tmp/x'}):
                self.call('status', {})
        self.assertEqual(set(captured['env']), {'PATH', 'LC_ALL'})


class GuiLogicTest(Fixture):
    def test_read_document_verifies_and_rejects_oversize_and_tampering(self):
        path = self.base / 'c.json'
        doc = self.document(8443)
        path.write_text(json.dumps(doc))
        config, document = gui.read_document(path)
        self.assertEqual(config['server']['names'], ['127.0.0.1'])
        doc['config']['server']['names'] = ['evil.example']
        path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):
            gui.read_document(path)
        path.write_text(' ' * 200001)
        with self.assertRaises(ValueError):
            gui.read_document(path)

    def test_identity_probe_distinguishes_unreachable_changed_and_confirmed(self):
        port = self.serve()
        config = school.verify(self.document(port))
        self.assertEqual(gui.probe_identity(config)[:2], (True, True))
        other = self.base / 'other'
        other.mkdir()
        key, crt = make_cert(other, 'evil')
        port2 = self.serve(crt=crt, key=key)
        config2 = school.verify(self.document(port2))  # Pins des ursprünglichen Zertifikats, Server weist ein anderes vor
        self.assertEqual(gui.probe_identity(config2)[:2], (True, False))
        config3 = school.verify(self.document(port))
        config3['server']['https_port'] = 1
        self.assertEqual(gui.probe_identity(config3)[:2], (False, False))

    def test_gui_runs_privileged_work_only_through_the_fixed_helper(self):
        source = (ROOT / 'client/schullinux-setup-gui').read_text()
        self.assertIn('HELPER = str(LIB / "schullinux-setup-helper")', source)
        self.assertEqual(source.count('"pkexec"'), 1)
        for forbidden in ('sudo', 'shell=True', 'os.system', 'chmod', 'rmtree'):
            self.assertNotIn(forbidden, source, forbidden)
        self.assertNotIn('Gtk.main()', source.split('def main')[0], 'keine Dauerschleife beim Import')


class DesktopIntegrationTest(unittest.TestCase):
    def test_polkit_action_is_bound_to_the_helper_and_needs_an_administrator(self):
        root = ET.parse(ROOT / 'client/desktop/de.schullinux.setup.policy').getroot()
        action = root.find('action')
        self.assertEqual(action.get('id'), 'de.schullinux.setup.run')
        self.assertEqual(action.find('defaults/allow_active').text, 'auth_admin')
        self.assertEqual(action.find('defaults/allow_any').text, 'no')
        self.assertEqual(action.find('defaults/allow_inactive').text, 'no')
        self.assertEqual(action.find("annotate[@key='org.freedesktop.policykit.exec.path']").text, '/usr/lib/schullinux-client/schullinux-setup-helper')
        self.assertIsNone(action.find("annotate[@key='org.freedesktop.policykit.exec.allow_gui']"))

    def test_desktop_entry_is_in_the_system_category_and_has_no_privileges(self):
        text = (ROOT / 'client/desktop/schullinux-setup.desktop').read_text()
        self.assertIn('Exec=/usr/bin/schullinux-setup-gui', text)
        self.assertIn('Categories=System;', text)
        self.assertIn('Name=SchulLinux Einrichtung', text)
        self.assertNotIn('pkexec', text)
        self.assertNotIn('sudo', text)

    def test_firstboot_unit_regenerates_host_keys_only_when_missing_and_before_ssh(self):
        text = (ROOT / 'client/desktop/schullinux-firstboot.service').read_text()
        self.assertIn('ConditionPathExists=!/etc/ssh/ssh_host_ed25519_key', text)
        self.assertIn('Before=ssh.service', text)
        self.assertIn('ExecStart=/usr/bin/ssh-keygen -A', text)

    def test_deb_ships_the_wizard_the_policy_and_the_school_module(self):
        files = agentpkg.deb_payload()
        modes = {name: mode for name, (_, mode) in files.items()}
        self.assertEqual(modes['usr/bin/schullinux-setup-gui'], 0o755)
        self.assertEqual(modes['usr/lib/schullinux-client/schullinux-setup-helper'], 0o755)
        self.assertEqual(modes['usr/lib/schullinux-client/schullinux_school.py'], 0o644)
        self.assertEqual(modes['usr/share/applications/schullinux-setup.desktop'], 0o644)
        self.assertEqual(modes['usr/share/polkit-1/actions/de.schullinux.setup.policy'], 0o644)
        self.assertEqual(modes['usr/lib/systemd/system/schullinux-firstboot.service'], 0o644)
        self.assertFalse(any('.key' in n or 'private' in n for n in files))
        self.assertIn('gir1.2-gtk-3.0', agentpkg.DEB_DEPENDS)
        self.assertIn('pkexec', agentpkg.DEB_DEPENDS)
        self.assertNotIn('school.json', ' '.join(files), 'keine feste Schulkonfiguration im Paket: sie ist installationsspezifisch')

    def test_sources_compile(self):
        for name in ('schullinux-client-setup', 'schullinux-setup-helper', 'schullinux-setup-gui', 'schullinux_school.py'):
            compile((ROOT / 'client' / name).read_text(), name, 'exec')


if __name__ == '__main__':
    unittest.main()
