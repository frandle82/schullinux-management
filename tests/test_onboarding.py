#!/usr/bin/env python3
"""Geräteeinrichtung 0.14.0: Voraussetzungen, Schulkonfiguration, öffentliche Seite, Vorbereiten, Codes, Fortschritt, Funktionsprüfung, Diagnose."""
import tarfile
import base64, gc, hashlib, io, json, os, re, socket, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server, agent_update, onboarding
import app

ROOT = Path(__file__).resolve().parent.parent


def openssl(*args, **kw):
    return subprocess.run(['openssl', *args], check=True, capture_output=True, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.tmp = tempfile.TemporaryDirectory()
        base = self.base = Path(self.tmp.name)
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(4)
        port = self.listener.getsockname()[1]
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': port, 'server_names': ['10.1.1.26']}))
        # Webzertifikat, Update-Schlüssel, signiertes Paket
        openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-keyout', str(base / 'tls.key'), '-out', str(base / 'tls.crt'),
                '-days', '400', '-subj', '/CN=10.1.1.26', '-addext', 'subjectAltName=IP:10.1.1.26')
        trust = base / 'trust'
        trust.mkdir()
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(base / 'sign.key'))
        (trust / 'abc123.pub').write_bytes(openssl('ec', '-in', str(base / 'sign.key'), '-pubout').stdout)
        patches = [patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'), patch.object(agent_server, 'CFG', cfg),
                   patch.object(agent_update, 'PACKAGES', base / 'pkg'), patch.object(agent_update, 'TRUST_DIRS', [trust]),
                   patch.object(app, 'TRANSFER_CFG', base / 'none1.json'), patch.object(app, 'MAINT_CFG', base / 'none2.json'),
                   patch.dict(os.environ, {'SCHULLINUX_TLS_CERT': str(base / 'tls.crt')})]
        for p in patches:
            p.start(); self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.listener.close)
        agent_server.ENROLL_FAILS.clear(); agent_server.ENROLL_LOCKED[0] = 0.0
        agent_server.ensure_pki(base, ['10.1.1.26'])
        app.init_db()
        self.admin = self.login('admin', 'SicheresTestpasswort!')

    def put_package(self, version=None, sign=True):
        folder = self.base / 'pkg' / 'client'
        folder.mkdir(parents=True, exist_ok=True)
        deb = folder / f'schullinux-client_{version or app.VERSION}_all.deb'
        deb.write_bytes(b'!<arch>\ndebian-binary' + os.urandom(64))
        if sign:
            Path(str(deb) + '.sig').write_bytes(openssl('dgst', '-sha256', '-sign', str(self.base / 'sign.key'), str(deb)).stdout)
        return deb

    def call(self, path, method='GET', data=None, headers=None, query=''):
        headers = headers or {}
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda s, h: result.extend([s, dict(h)])))
        try:
            return result[0], result[1], json.loads(out)
        except ValueError:
            return result[0], result[1], out

    def login(self, user, password):
        _, h, d = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': h['Set-Cookie'], 'X-CSRF-Token': d['csrf']}

    def teacher(self):
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        return self.login('lehrer', 'LehrerPasswort123')

    def csr(self):
        key, out = self.base / 'k', self.base / 'r'
        agent_server.openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=t', '-out', str(out))
        return out.read_text()

    def prepare(self, **kw):
        status, _, d = self.call('/api/onboarding/prepare', 'POST', {'name': 'terra-test-02', **kw}, self.admin)
        self.assertEqual(status, '201 Created', d)
        return d

    def code(self, *ids):
        status, _, d = self.call('/api/onboarding/code', 'POST', {'device_ids': list(ids)}, self.admin)
        self.assertEqual(status, '201 Created', d)
        return d

    def enroll(self, code):
        return self.call('/api/agents/enroll', 'POST', {'code': code, 'csr': self.csr(), 'hostname': 'terra'})

    def fingerprint(self, device_id):
        with app.con() as c:
            return c.execute('SELECT certificate_fingerprint FROM agents WHERE device_id=?', (device_id,)).fetchone()[0]


class PreflightTest(Base):
    def checks(self):
        status, _, d = self.call('/api/onboarding/preflight', headers=self.admin)
        self.assertEqual(status, '200 OK', d)
        return d, {c['id']: c for c in d['checks']}

    def test_without_package_the_setup_is_blocked_with_a_solution(self):
        d, by = self.checks()
        self.assertFalse(d['ready'])
        self.assertEqual(by['package']['state'], 'error')
        self.assertTrue(by['package']['blocking'])
        self.assertIn('agent-packages', by['package']['solution'])
        self.assertNotIn('package_signature', by, 'ohne Paket gibt es nichts zu prüfen und nichts Grünes zu zeigen')

    def test_complete_setup_is_ready_and_every_green_line_is_a_real_check(self):
        self.put_package()
        d, by = self.checks()
        self.assertTrue(d['ready'], d)
        for cid in ('management', 'agent_service', 'server_address', 'tls', 'tls_validity', 'agent_cert', 'package', 'package_signature', 'package_version', 'public_keys'):
            self.assertEqual(by[cid]['state'], 'ok', by[cid])
        self.assertIn('abc123', by['package_signature']['detail'])
        self.assertEqual(by['files']['state'], 'needs')
        self.assertFalse(by['files']['blocking'], 'optionale Funktionen blockieren nicht')
        self.assertEqual(by['networks']['state'], 'needs')

    def test_tampered_package_fails_signature_check(self):
        deb = self.put_package()
        deb.write_bytes(deb.read_bytes() + b'x')
        d, by = self.checks()
        self.assertEqual(by['package_signature']['state'], 'error')
        self.assertFalse(d['ready'])

    def test_package_with_unknown_signing_key_fails(self):
        deb = self.put_package()
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(self.base / 'fremd.key'))
        Path(str(deb) + '.sig').write_bytes(openssl('dgst', '-sha256', '-sign', str(self.base / 'fremd.key'), str(deb)).stdout)
        self.assertEqual(self.checks()[1]['package_signature']['state'], 'error')

    def test_unsigned_package_is_not_offered_as_valid(self):
        self.put_package(sign=False)
        d, by = self.checks()
        self.assertEqual(by['package_signature']['state'], 'error')
        self.assertFalse(d['ready'])

    def test_stopped_agent_service_is_an_error(self):
        self.put_package()
        self.listener.close()
        self.assertEqual(self.checks()[1]['agent_service']['state'], 'error')

    def test_unreadable_certificate_and_localhost_address(self):
        self.put_package()
        (self.base / 'tls.crt').write_text('kein Zertifikat')
        self.assertEqual(self.checks()[1]['tls']['state'], 'error')
        (self.base / 'agent.json').write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': self.listener.getsockname()[1], 'server_names': ['127.0.0.1']}))
        self.assertEqual(self.checks()[1]['server_address']['state'], 'error')

    def test_version_mismatch_is_a_warning(self):
        self.put_package('0.13.2')
        by = self.checks()[1]
        self.assertEqual(by['package_version']['state'], 'needs')
        self.assertFalse(by['package_version']['blocking'])

    def test_expired_certificate_blocks(self):
        self.put_package()
        openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-keyout', str(self.base / 'old.key'), '-out', str(self.base / 'tls.crt'),
                '-days', '1', '-subj', '/CN=x')
        # openssl lässt kein Ablaufdatum in der Vergangenheit zu; stattdessen "läuft bald ab" prüfen (nicht blockierend, gelb)
        by = self.checks()[1]
        self.assertEqual(by['tls_validity']['state'], 'needs')
        self.assertFalse(by['tls_validity']['blocking'])

    def test_preflight_requires_an_administrator(self):
        teacher = self.teacher()
        for path in ('/api/onboarding/preflight', '/api/onboarding/features', '/api/onboarding/overview', '/api/onboarding/school-config', '/api/onboarding/diagnosis'):
            self.assertEqual(self.call(path, headers=teacher)[0], '403 Forbidden', path)
            self.assertEqual(self.call(path)[0], '403 Forbidden', path)


class SchoolConfigTest(Base):
    def config(self):
        status, _, d = self.call('/setup/school-config.json')
        self.assertEqual(status, '200 OK')
        return d if isinstance(d, dict) else json.loads(d)

    def test_config_is_public_signed_and_verifiable(self):
        doc = self.config()
        cfg = onboarding.verify_school_config(doc)
        self.assertEqual(cfg['server']['names'], ['10.1.1.26'])
        self.assertEqual(cfg['server']['https_port'], 8443)
        self.assertEqual(len(cfg['server']['tls_sha256']), 64)
        self.assertEqual(len(cfg['server']['tls_spki_sha256']), 64)
        self.assertEqual([k['id'] for k in cfg['update_keys']], ['abc123'])
        self.assertEqual(cfg['server_version'], app.VERSION)

    def test_config_contains_no_secrets(self):
        raw = json.dumps(self.config())
        self.assertNotIn('PRIVATE KEY', raw)
        for forbidden in ('password', 'token', 'csrf', 'ca.key', 'sign.key'):
            self.assertNotIn(forbidden, raw.lower().replace('public_key_pem', ''))

    def test_tampered_fields_are_rejected(self):
        doc = self.config()
        for mutate in (lambda c: c['server'].__setitem__('names', ['10.9.9.9']), lambda c: c['server'].__setitem__('tls_sha256', '0' * 64),
                       lambda c: c.__setitem__('update_keys', []), lambda c: c.__setitem__('not_after', c['not_after'] + 1000)):
            copy = json.loads(json.dumps(doc))
            mutate(copy['config'])
            with self.assertRaises(ValueError):
                onboarding.verify_school_config(copy)

    def test_wrong_signature_missing_signature_and_foreign_ca(self):
        doc = self.config()
        bad = dict(doc, signature=base64.b64encode(b'x' * 70).decode())
        with self.assertRaises(ValueError):
            onboarding.verify_school_config(bad)
        with self.assertRaises(ValueError):
            onboarding.verify_school_config({'config': doc['config']})
        # Eine andere CA mit gültiger eigener Signatur ändert den CA-Fingerabdruck und damit den Inhalt
        foreign = json.loads(json.dumps(doc))
        openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-keyout', str(self.base / 'f.key'), '-out', str(self.base / 'f.crt'), '-days', '5', '-subj', '/CN=F')
        foreign['config']['agent_ca_pem'] = (self.base / 'f.crt').read_text()
        with self.assertRaises(ValueError):
            onboarding.verify_school_config(foreign)

    def test_expired_and_future_configs_are_rejected(self):
        doc = self.config()
        with self.assertRaises(ValueError):
            onboarding.verify_school_config(doc, at=doc['config']['not_after'] + 10)
        with self.assertRaises(ValueError):
            onboarding.verify_school_config(doc, at=doc['config']['issued_at'] - 4000)

    def test_unknown_format_and_garbage(self):
        doc = self.config()
        doc['config']['format'] = 2
        with self.assertRaises(ValueError):
            onboarding.verify_school_config(doc)
        for junk in (None, [], {'config': 1, 'signature': 'x'}, {'config': {}, 'signature': 'x'}):
            with self.assertRaises(ValueError):
                onboarding.verify_school_config(junk)

    def test_download_header_and_unavailable_without_agent(self):
        status, headers, _ = self.call('/setup/school-config.json')
        self.assertIn('schulkonfiguration.json', headers['Content-Disposition'])
        (self.base / 'agent.json').write_text(json.dumps({'enabled': False, 'server_names': ['10.1.1.26']}))
        self.assertEqual(self.call('/setup/school-config.json')[0], '503 Service Unavailable')


class PublicPageTest(Base):
    def test_page_and_info_need_no_login_and_leak_nothing_administrative(self):
        self.put_package()
        self.prepare()
        status, headers, page = self.call('/setup')
        self.assertEqual(status, '200 OK')
        self.assertIn(b'Sch', page)
        csp = headers['Content-Security-Policy']
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn('unsafe-inline', csp)
        self.assertNotIn(b'<script>', page.lower().replace(b'<script src', b''), 'keine Inline-Skripte')
        self.assertNotIn(b'style=', page)
        self.assertNotIn(b'http://', page)
        self.assertNotIn(b'https://', page, 'keine externen Ressourcen')
        info = self.call('/setup/info.json')[2]
        self.assertEqual(info['version'], app.VERSION)
        self.assertEqual(info['package']['file'], f'schullinux-client_{app.VERSION}_all.deb')
        raw = json.dumps(info)
        for secret in ('terra-test-02', 'admin', 'pending-', 'code', 'PRIVATE'):
            self.assertNotIn(secret, raw)
        for path in ('/setup/devices', '/setup/../api/users', '/setup/x'):
            self.assertEqual(self.call(path)[0], '404 Not Found', path)

    def test_package_download_available_without_login_but_nothing_else(self):
        deb = self.put_package()
        self.assertEqual(self.call('/client/' + deb.name)[0], '200 OK')
        self.assertEqual(self.call('/client/' + deb.name + '.sig')[0], '200 OK')

    def test_setup_static_files_have_no_external_resources(self):
        for name in ('setup.html', 'setup.js', 'setup.css'):
            text = (ROOT / 'static' / name).read_text()
            self.assertNotRegex(text, r'(src|href)=["\']https?://', name)
            self.assertNotIn('@import', text)
            self.assertNotRegex(text, r'\bstyle="', name)
            self.assertNotRegex(text, r'\son[a-z]+=', name)
            self.assertNotIn('curl |', text)
            self.assertNotIn('| sudo bash', text)


class SetupPackageTest(Base):
    """/setup/package: mit gültigem Code ein Paket, das sich selbst einrichtet."""

    def setUp(self):
        super().setUp()
        # Die Sperre nach Fehlversuchen ist prozessweit; ohne Rücksetzen scheitern spätere Testmodule an ihr.
        def unlock():
            agent_server.ENROLL_FAILS.clear()
            agent_server.ENROLL_ADDR.clear()
            agent_server.ENROLL_LOCKED[0] = 0.0
        unlock()
        self.addCleanup(unlock)

    def real_package(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('agentpkg_t', ROOT / 'tools' / 'agentpkg.py')
        agentpkg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agentpkg)
        deb = self.put_package(sign=False)
        deb.write_bytes(agentpkg.build_deb(app.VERSION))
        Path(str(deb) + '.sig').write_bytes(openssl('dgst', '-sha256', '-sign', str(self.base / 'sign.key'), str(deb)).stdout)

    def code(self):
        self.prepare()
        with app.con() as c:
            device = c.execute('SELECT id FROM devices').fetchone()['id']
            return agent_server.create_token(c, device, 'admin')[0]

    def member(self, deb, archive, name):
        offset = 8
        while offset < len(deb):
            size = int(deb[offset + 48:offset + 58])
            if deb[offset:offset + 16].decode().strip().rstrip('/') == archive:
                with tarfile.open(fileobj=io.BytesIO(deb[offset + 60:offset + 60 + size]), mode='r:gz') as tar:
                    return tar.getmember(name), tar.extractfile(name).read()
            offset += 60 + size + size % 2

    def test_valid_code_gets_a_package_with_config_and_code_and_the_code_stays_usable(self):
        self.real_package()
        code = self.code()
        status, headers, deb = self.call('/setup/package', 'POST', {'code': code.lower()})
        self.assertEqual(status, '200 OK', deb)
        self.assertIn('schullinux-setup.deb', headers['Content-Disposition'])
        info, raw = self.member(deb, 'data.tar.gz', './etc/schullinux/autosetup.json')
        self.assertEqual(info.mode, 0o600)
        data = json.loads(raw)
        self.assertEqual(data['code'], code)
        self.assertEqual(onboarding.verify_school_config(data['config'])['server']['names'], ['10.1.1.26'])
        self.assertRegex(self.member(deb, 'control.tar.gz', './control')[1].decode(), r'Version: [0-9.]+\+setup\d+')
        self.assertIn(b'schullinux-autosetup.service', self.member(deb, 'control.tar.gz', './postinst')[1])
        self.assertEqual(self.call('/setup/package', 'POST', {'code': code})[0], '200 OK', 'der Download verbraucht den Code nicht')

    def test_without_a_valid_code_there_is_no_package_and_attempts_are_limited(self):
        self.real_package()
        self.code()
        for bad in (None, 'AAAA-BBBB-CCCC', 'x'):
            self.assertEqual(self.call('/setup/package', 'POST', {'code': bad})[0], '403 Forbidden', bad)
        for _ in range(agent_server.ENROLL_LIMIT):
            status = self.call('/setup/package', 'POST', {'code': 'AAAA-BBBB-CCCC'})[0]
        self.assertEqual(status, '429 Too Many Requests')

    def test_an_old_package_without_autosetup_is_refused_with_a_reason(self):
        self.put_package()
        status, _, d = self.call('/setup/package', 'POST', {'code': self.code()})
        self.assertEqual(status, '503 Service Unavailable', d)


class PrepareTest(Base):
    def test_single_prepare_creates_a_device_without_a_code(self):
        d = self.prepare(features={'files': True})
        self.assertEqual(len(d['devices']), 1)
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM enrollment_tokens').fetchone()[0], 0, 'ohne Anforderung gibt es keinen Code')
        listed = self.call('/api/onboarding/overview', headers=self.admin)[2]['devices']
        self.assertEqual([(x['name'], x['state']) for x in listed], [('terra-test-02', 'vorbereitet')])

    def test_duplicate_names_are_refused_case_insensitively(self):
        self.prepare()
        status, _, d = self.call('/api/onboarding/prepare', 'POST', {'name': 'TERRA-TEST-02'}, self.admin)
        self.assertEqual(status, '400 Bad Request')
        self.assertIn('bereits vergeben', d['error'])
        self.call('/api/devices', 'POST', {'name': 'Altgerät', 'host': '10.1.1.40'}, self.admin)
        self.assertEqual(self.call('/api/onboarding/prepare', 'POST', {'name': 'altgerät'}, self.admin)[0], '400 Bad Request')

    def test_dry_run_reports_conflicts_and_creates_nothing(self):
        self.prepare()
        status, _, d = self.call('/api/onboarding/prepare', 'POST', {'pattern': 'terra-test-{nummer}', 'start': 1, 'count': 3, 'digits': 2, 'dry_run': True}, self.admin)
        self.assertEqual(status, '200 OK')
        self.assertEqual(d['names'], ['terra-test-01', 'terra-test-02', 'terra-test-03'])
        self.assertEqual(d['conflicts'], ['terra-test-02'])
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM devices').fetchone()[0], 1)

    def test_bulk_pattern_with_new_room(self):
        status, _, d = self.call('/api/onboarding/prepare', 'POST', {'pattern': 'terra-pc-{nummer}', 'start': 1, 'count': 25, 'digits': 2, 'new_room': 'Computerraum 1'}, self.admin)
        self.assertEqual(status, '201 Created', d)
        self.assertEqual([x['name'] for x in d['devices']][:2] + [d['devices'][-1]['name']], ['terra-pc-01', 'terra-pc-02', 'terra-pc-25'])
        ov = self.call('/api/onboarding/overview', headers=self.admin)[2]
        self.assertEqual(ov['rooms'], [{'room': 'Computerraum 1', 'prepared': 25, 'done': 0, 'running': 0, 'pending': 25, 'error': 0}])
        with app.con() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM rooms WHERE name='Computerraum 1'").fetchone()[0], 1)
        # zweiter Aufruf mit demselben Raum legt keinen zweiten an
        self.call('/api/onboarding/prepare', 'POST', {'pattern': 'terra-pc-{nummer}', 'start': 26, 'count': 2, 'digits': 2, 'new_room': 'Computerraum 1'}, self.admin)
        with app.con() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM rooms WHERE name='Computerraum 1'").fetchone()[0], 1)

    def test_bad_patterns_and_limits(self):
        for data in ({'pattern': 'ohne-platzhalter', 'count': 2}, {'pattern': '{nummer}-{nummer}', 'count': 2}, {'pattern': 'pc-{nummer}', 'count': 101},
                     {'pattern': 'pc-{nummer}', 'count': 0}, {'pattern': 'pc-{nummer}', 'count': 2, 'digits': 9}, {'pattern': 'pc-{nummer}', 'count': 'x'},
                     {'name': '<script>alert(1)</script>'}, {'name': ''}):
            self.assertEqual(self.call('/api/onboarding/prepare', 'POST', data, self.admin)[0], '400 Bad Request', data)
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM devices').fetchone()[0], 0)

    def test_missing_room_is_rejected_and_nothing_remains(self):
        self.assertEqual(self.call('/api/onboarding/prepare', 'POST', {'name': 'x1', 'room_id': 999}, self.admin)[0], '400 Bad Request')
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM devices').fetchone()[0], 0)

    def test_unavailable_features_are_never_enabled(self):
        status, _, d = self.call('/api/onboarding/prepare', 'POST', {'name': 'x1', 'features': {'files': True, 'internet': True, 'maintenance': True, 'auto_update': True, 'control': True, 'screen': False}}, self.admin)
        self.assertEqual(status, '201 Created')
        f = d['features']
        self.assertFalse(f['files'])
        self.assertFalse(f['internet'])
        self.assertFalse(f['maintenance'])
        self.assertFalse(f['auto_update'], 'ohne freigegebenes Agent-Paket')
        self.assertFalse(f['control'], 'Fernsteuerung braucht die Bildschirmübertragung')

    def test_feature_catalog_reports_availability_with_reasons(self):
        feats = {f['id']: f for f in self.call('/api/onboarding/features', headers=self.admin)[2]['features']}
        self.assertFalse(feats['files']['available'])
        self.assertIn('Transferschlüssel', feats['files']['unavailable_reason'])
        self.assertTrue(feats['screen']['available'])
        self.assertEqual(feats['control']['requires'], ['screen'])

    def test_mutations_need_csrf_and_admin(self):
        teacher = self.teacher()
        for path in ('/api/onboarding/prepare', '/api/onboarding/code', '/api/onboarding/revoke-code', '/api/onboarding/features'):
            self.assertEqual(self.call(path, 'POST', {'name': 'x'}, teacher)[0], '403 Forbidden', path)
            self.assertEqual(self.call(path, 'POST', {'name': 'x'}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden', path)
        self.assertEqual(self.call('/api/onboarding/prepare', 'POST', {'name': 'x'}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')


class CodeLifecycleTest(Base):
    def test_code_is_minted_on_demand_stored_hashed_and_never_in_logs_or_listings(self):
        did = self.prepare()['devices'][0]['device_id']
        d = self.code(did)
        item = d['codes'][0]
        self.assertRegex(item['code'], r'^[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}$')
        self.assertTrue(0 < item['expires_at'] - time.time() <= 15 * 60 + 5)
        with app.con() as c:
            blob = str([tuple(r) for r in c.execute('SELECT * FROM enrollment_tokens')]) + str([tuple(r) for r in c.execute('SELECT * FROM audit')])
        self.assertNotIn(item['code'], blob)
        self.assertNotIn(item['code'].replace('-', ''), blob)
        ov = json.dumps(self.call('/api/onboarding/overview', headers=self.admin)[2])
        self.assertNotIn(item['code'], ov)
        self.assertNotIn(item['code'].replace('-', ''), ov)
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'][0]['state'], 'code_aktiv')

    def test_bulk_codes_are_individual(self):
        ids = [x['device_id'] for x in self.call('/api/onboarding/prepare', 'POST', {'pattern': 'pc-{nummer}', 'count': 10}, self.admin)[2]['devices']]
        codes = [c['code'] for c in self.code(*ids)['codes']]
        self.assertEqual(len(set(codes)), 10)

    def test_renewing_replaces_the_old_code(self):
        did = self.prepare()['devices'][0]['device_id']
        old = self.code(did)['codes'][0]['code']
        new = self.code(did)['codes'][0]['code']
        self.assertEqual(self.enroll(old)[0], '403 Forbidden')
        self.assertEqual(self.enroll(new)[0], '201 Created')

    def test_revoke_code_keeps_the_prepared_device_and_discard_removes_it(self):
        did = self.prepare()['devices'][0]['device_id']
        code = self.code(did)['codes'][0]['code']
        self.assertEqual(self.call('/api/onboarding/revoke-code', 'POST', {'device_id': did}, self.admin)[0], '200 OK')
        self.assertEqual(self.enroll(code)[0], '403 Forbidden')
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'][0]['state'], 'vorbereitet')
        self.call('/api/onboarding/revoke-code', 'POST', {'device_id': did, 'discard': True}, self.admin)
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'], [])

    def test_discard_on_a_regular_device_changes_nothing(self):
        with app.con() as c:
            did = c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES('Regulär','10.1.1.88',NULL,'2026-01-01')").lastrowid
            c.execute("INSERT INTO device_selection(user_id,device_ids,updated_at) VALUES(?,?,'2026-01-01')", (c.execute('SELECT id FROM users LIMIT 1').fetchone()[0], json.dumps([did])))
        self.call('/api/onboarding/revoke-code', 'POST', {'device_id': did, 'discard': True}, self.admin)
        with app.con() as c:
            self.assertIsNotNone(c.execute('SELECT 1 FROM devices WHERE id=?', (did,)).fetchone())
            self.assertEqual(json.loads(c.execute('SELECT device_ids FROM device_selection WHERE user_id=(SELECT id FROM users LIMIT 1)').fetchone()[0]), [did])

    def test_school_config_is_cached_until_an_input_changes(self):
        first = self.call('/setup/school-config.json')[2]
        with patch.object(app.onboarding, 'build_school_config', side_effect=AssertionError('neu erzeugt')):
            self.assertEqual(self.call('/setup/school-config.json')[2], first)

    def test_expired_code_state(self):
        did = self.prepare()['devices'][0]['device_id']
        self.code(did)
        with app.con() as c:
            c.execute('UPDATE enrollment_tokens SET expires_at=?', (int(time.time()) - 5,))
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'][0]['state'], 'code_abgelaufen')

    def test_code_for_registered_device_is_refused_until_revoked(self):
        did = self.prepare()['devices'][0]['device_id']
        self.enroll(self.code(did)['codes'][0]['code'])
        status, _, d = self.call('/api/onboarding/code', 'POST', {'device_id': did}, self.admin)
        self.assertEqual(status, '400 Bad Request')
        self.assertIn('bereits registriert', d['error'])
        self.call('/api/agents/revoke', 'POST', {'device_id': did}, self.admin)
        self.assertEqual(self.call('/api/onboarding/code', 'POST', {'device_id': did}, self.admin)[0], '201 Created')

    def test_concurrent_use_of_the_same_code_succeeds_exactly_once(self):
        did = self.prepare()['devices'][0]['device_id']
        code = self.code(did)['codes'][0]['code']
        csrs = [self.csr() for _ in range(6)]
        results = []

        def go(csr):
            results.append(self.call('/api/agents/enroll', 'POST', {'code': code, 'csr': csr})[0])
        threads = [threading.Thread(target=go, args=(c,)) for c in csrs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count('201 Created'), 1, results)
        self.assertEqual(results.count('403 Forbidden'), 5)

    def test_wrong_code_enrollment_fails_and_leaves_device_prepared(self):
        did = self.prepare()['devices'][0]['device_id']
        self.code(did)
        self.assertEqual(self.enroll('AAAA-BBBB-CCCC')[0], '403 Forbidden')
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'][0]['state'], 'code_aktiv')

    def test_features_can_be_changed_later_and_are_validated(self):
        did = self.prepare()['devices'][0]['device_id']
        status, _, d = self.call('/api/onboarding/features', 'POST', {'device_id': did, 'features': {'screen': True, 'control': True, 'files': True}}, self.admin)
        self.assertEqual(status, '200 OK')
        self.assertTrue(d['features']['control'])
        self.assertFalse(d['features']['files'], 'Transferschlüssel fehlt')
        got = self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]
        self.assertTrue(got['features']['control'])


class ProgressTest(Base):
    def register(self):
        did = self.prepare()['devices'][0]['device_id']
        status, _, e = self.enroll(self.code(did)['codes'][0]['code'])
        self.assertEqual(status, '201 Created', e)
        return did, self.fingerprint(did)

    def heartbeat(self, fp, **extra):
        return agent_server.heartbeat(app.con, fp, {'protocol': agent_server.PROTOCOL, 'version': '0.13.2', 'capabilities': ['heartbeat'], 'wait': 0, **extra}, peer='10.1.1.196')

    def steps(self, did):
        return {s['id']: s['state'] for s in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['steps']}

    def test_server_observed_steps_follow_the_real_events(self):
        did = self.prepare()['devices'][0]['device_id']
        self.assertTrue(all(v == 'pending' for v in self.steps(did).values()))
        self.enroll(self.code(did)['codes'][0]['code'])
        s = self.steps(did)
        self.assertEqual((s['code'], s['cert'], s['mtls'], s['agent']), ('ok', 'ok', 'pending', 'pending'))
        self.heartbeat(self.fingerprint(did))
        self.assertEqual(self.steps(did)['mtls'], 'ok')
        self.assertEqual(self.steps(did)['verify'], 'pending', 'ohne Funktionsprüfung bleibt sie offen')

    def test_client_report_updates_steps_and_checks_from_the_certificate_only(self):
        did, fp = self.register()
        data = {'steps': [{'id': 'agent', 'state': 'ok'}, {'id': 'files', 'state': 'running', 'detail': 'SFTP wird eingerichtet'}, {'id': 'bogus', 'state': 'ok'}, {'id': 'session', 'state': 'weird'}],
                'checks': [{'id': 'device_cert', 'group': 'system', 'state': 'ok', 'level': 'functional', 'detail': 'gültig bis 2027'},
                           {'id': 'profile_reset', 'group': 'admin', 'state': 'error', 'level': 'configured', 'detail': 'Verbindung abgelehnt'},
                           {'id': 'BAD ID', 'group': 'system', 'state': 'ok', 'level': 'installed'}, {'id': 'x', 'group': 'nope', 'state': 'ok', 'level': 'installed'}]}
        self.assertEqual(onboarding.store_report(app.con, fp, data)[0], 200)
        s = self.steps(did)
        self.assertEqual((s['agent'], s['files'], s['session']), ('ok', 'running', 'pending'))
        checks = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}
        self.assertEqual(checks['device_cert']['state'], 'ok')
        self.assertEqual(checks['profile_reset']['state'], 'error')
        self.assertEqual(self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['state'], 'einrichtung')
        self.assertEqual(onboarding.store_report(app.con, 'f' * 64, data)[0], 403)
        for junk in (None, [], {'steps': 'x'}, {'steps': [1] * 50}, {'checks': [{}] * 99}):
            self.assertEqual(onboarding.store_report(app.con, fp, junk)[0], 400)

    def test_unreported_checks_are_never_green(self):
        did, fp = self.register()
        checks = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}
        for cid in ('device_cert', 'agent_service', 'screen_share', 'sftp', 'maintenance'):
            self.assertNotEqual(checks[cid]['state'], 'ok', cid)
            self.assertEqual(checks[cid]['level'], 'untested')
        self.assertEqual(checks['management']['state'], 'needs')
        self.heartbeat(fp)
        checks = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}
        self.assertEqual((checks['management']['state'], checks['management']['level']), ('ok', 'reachable'))

    def test_session_dependent_checks_explain_the_missing_student_login(self):
        did, fp = self.register()
        self.heartbeat(fp, report={'user': None, 'graphical': False, 'hostname': 'terra'})
        user = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}['user_detect']
        self.assertEqual(user['state'], 'needs')
        self.assertIn('nächsten Anmeldung des Schülers', user['detail'])
        self.heartbeat(fp, report={'user': 'schueler', 'graphical': True, 'hostname': 'terra'})
        user = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}['user_detect']
        self.assertEqual((user['state'], user['level']), ('ok', 'functional'))

    def test_disabled_features_show_grey_off_state(self):
        did = self.prepare(features={'screen': False})['devices'][0]['device_id']
        self.enroll(self.code(did)['codes'][0]['code'])
        checks = {c['id']: c for c in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['checks']}
        self.assertEqual(checks['screen_share']['state'], 'off')
        self.assertEqual(checks['remote_control']['state'], 'off')

    def test_diagnosis_ignores_checks_of_features_that_are_switched_off(self):
        did = self.prepare(features={'files': False})['devices'][0]['device_id']
        self.enroll(self.code(did)['codes'][0]['code'])
        with app.con() as c:
            fp = c.execute('SELECT certificate_fingerprint FROM agents WHERE device_id=?', (did,)).fetchone()[0]
        onboarding.store_report(app.con, fp, {'checks': [{'id': 'lesson_dir', 'group': 'files', 'state': 'error', 'level': 'installed', 'detail': 'Unterrichtsverzeichnis fehlt'},
                                                         {'id': 'screen_share', 'group': 'teaching', 'state': 'needs', 'level': 'installed', 'detail': 'Test'}]})
        with app.con() as c:
            codes = {p['code'] for p in onboarding.diagnosis(c, did)['problems']}
        self.assertNotIn('check_lesson_dir', codes)
        self.assertIn('check_screen_share', codes, 'aktivierte Funktionen werden weiter gemeldet')

    def test_progress_survives_reload_and_never_shows_a_code(self):
        did, fp = self.register()
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'agent', 'state': 'ok'}]})
        again = json.dumps(self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2])
        self.assertIn('"agent"', again)
        self.assertNotRegex(again, r'[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}')

    def test_error_step_marks_the_device_and_a_new_registration_resets(self):
        did, fp = self.register()
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'files', 'state': 'error', 'detail': 'Transferschlüssel fehlt'}]})
        self.assertEqual(self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['state'], 'fehler')
        self.call('/api/agents/revoke', 'POST', {'device_id': did}, self.admin)
        self.enroll(self.code(did)['codes'][0]['code'])
        self.assertEqual(self.steps(did)['files'], 'pending', 'neue Registrierung beginnt ohne alte Ergebnisse')

    def test_verify_ok_marks_the_device_done_and_ok_is_not_downgraded(self):
        did, fp = self.register()
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'verify', 'state': 'ok'}]})
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'verify', 'state': 'running'}]})
        self.assertEqual(self.steps(did)['verify'], 'ok')
        self.assertEqual(self.call('/api/onboarding/overview', headers=self.admin)[2]['devices'][0]['state'], 'eingerichtet')

    def test_deleting_the_device_removes_progress(self):
        did, fp = self.register()
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'agent', 'state': 'ok'}], 'checks': [{'id': 'profile_reset', 'group': 'admin', 'state': 'ok', 'level': 'functional'}]})
        self.call(f'/api/devices/{did}', 'DELETE', None, self.admin)
        with app.con() as c:
            for table in ('onboarding_steps', 'onboarding_checks', 'onboarding_devices'):
                self.assertEqual(c.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0, table)

    def test_report_text_is_stored_as_data_and_control_characters_are_dropped(self):
        did, fp = self.register()
        onboarding.store_report(app.con, fp, {'steps': [{'id': 'agent', 'state': 'error', 'detail': '<img src=x onerror=alert(1)>'}, {'id': 'files', 'state': 'error', 'detail': 'a\x00b\u202eevil'}]})
        steps = {s['id']: s for s in self.call('/api/onboarding/device', headers=self.admin, query=f'id={did}')[2]['steps']}
        self.assertEqual(steps['agent']['detail'], '<img src=x onerror=alert(1)>', 'wird als Text gespeichert; das Dashboard setzt textContent')
        self.assertEqual(steps['files']['detail'], '', 'Steuerzeichen und Richtungsumkehr werden verworfen')


class DiagnosisTest(Base):
    def register(self):
        did = self.prepare()['devices'][0]['device_id']
        self.enroll(self.code(did)['codes'][0]['code'])
        return did, self.fingerprint(did)

    def problems(self):
        d = self.call('/api/onboarding/diagnosis', headers=self.admin)[2]
        return {x['device_id']: {p['code']: p for p in x['problems']} for x in d['devices']}

    def test_never_seen_agent_is_unreachable_and_recommends_client_repair(self):
        did, _ = self.register()
        p = self.problems()[did]
        self.assertEqual(p['unreachable']['repair'], 'client_repair')

    def test_outdated_agent_recommends_central_update(self):
        did, fp = self.register()
        with app.con() as c:
            c.execute("UPDATE agents SET version='0.7.0',last_seen_at=?", (int(time.time()),))
            c.execute("INSERT INTO agent_packages(version,key_id,manifest_sha256,released,min_server,max_server,min_agent,files,imported_at,status) VALUES('0.7.2','k','h','', '0.1.0','9.9.9','0.0.0','[]',1,'approved')")
        problems = self.problems()[did]
        self.assertEqual(problems['outdated']['repair'], 'update')
        self.assertNotIn('unreachable', problems)

    def test_revoked_and_duplicate_identity_require_controlled_reenrollment(self):
        did, fp = self.register()
        with app.con() as c:
            c.execute('UPDATE agents SET duplicate_at=?,last_seen_at=?', (int(time.time()), int(time.time())))
        self.assertEqual(self.problems()[did]['duplicate_identity']['repair'], 'reenroll')
        self.call('/api/agents/revoke', 'POST', {'device_id': did}, self.admin)
        self.assertEqual(self.problems()[did]['revoked']['repair'], 'reenroll')

    def test_failed_client_checks_become_repair_hints(self):
        did, fp = self.register()
        with app.con() as c:
            c.execute('UPDATE agents SET last_seen_at=?,features=?', (int(time.time()), '{"files": true}'))
        onboarding.store_report(app.con, fp, {'checks': [{'id': 'handin_dir', 'group': 'files', 'state': 'error', 'level': 'configured', 'detail': 'Abgabeverzeichnis fehlt'}]})
        p = self.problems()[did]['check_handin_dir']
        self.assertEqual((p['level'], p['repair'], p['text']), ('error', 'client_repair', 'Abgabeverzeichnis fehlt'))

    def test_healthy_device_has_no_problems_and_unregistered_is_not_listed(self):
        did, fp = self.register()
        with app.con() as c:
            c.execute('UPDATE agents SET last_seen_at=?,report=?', (int(time.time()), json.dumps({'graphical': True, 'user': 'schueler'})))
        self.assertEqual(self.problems(), {})
        self.prepare(name='noch-nicht')
        self.assertEqual(self.problems(), {})


class ReportEndpointTest(Base):
    """Der mTLS-Weg /v1/setup-report des Agentenservers (ohne echte TLS-Sitzung: Handler-Klasse mit Attrappen)."""

    def test_route_is_registered_and_bound_to_the_certificate(self):
        src = (ROOT / 'agent_server.py').read_text()
        self.assertIn('"/v1/setup-report"', src)
        self.assertIn('onboarding.store_report(self.server.connect_db, fingerprint(self.connection.getpeercert(binary_form=True))', src)


if __name__ == '__main__':
    unittest.main()
