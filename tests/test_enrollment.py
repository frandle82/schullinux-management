#!/usr/bin/env python3
"""Geräteregistrierung per Code: Lebenszyklus, Drosselung, Gerätebindung, Funktionsauswahl, Adressübernahme, Doppelte Identität, Client-Paket."""
import gc, io, json, os, re, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server, agent_update
import app

HOSTKEY = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHrQ8hQp3wq8mZqZ0cZ3o8n0eVfWk1m3nU5qJp8s2Y1a'


class EnrollmentTest(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['10.1.1.26']}))
        for p in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'), patch.object(agent_server, 'CFG', cfg),
                  patch.object(agent_update, 'PACKAGES', base / 'pkg')):
            p.start(); self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.base = base
        agent_server.ENROLL_FAILS.clear(); agent_server.ENROLL_LOCKED[0] = 0.0
        agent_server.ENROLL_ADDR.clear(); agent_server.ENROLL_AUDIT[:] = [0.0, 0]
        app.init_db()
        self.admin = self.login('admin', 'SicheresTestpasswort!')

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda s, h: result.extend([s, dict(h)])))
        try:
            return result[0], result[1], json.loads(out)
        except ValueError:
            return result[0], result[1], out

    def login(self, user, password):
        _, h, d = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': h['Set-Cookie'], 'X-CSRF-Token': d['csrf']}

    def csr(self):
        key, out = self.base / 'k', self.base / 'r'
        agent_server.openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=t', '-out', str(out))
        return out.read_text()

    def create(self, **kw):
        status, _, d = self.call('/api/enrollments', 'POST', {'name': 'Terra-01', **kw}, self.admin)
        self.assertEqual(status, '201 Created', d)
        return d

    def enroll(self, code, **kw):
        return self.call('/api/agents/enroll', 'POST', {'code': code, 'csr': self.csr(), **kw})

    def test_code_format_and_storage(self):
        d = self.create()
        self.assertRegex(d['code'], r'^[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}$')
        self.assertTrue(0 < d['expires_at'] - time.time() <= 15 * 60 + 5)
        with app.con() as c:
            blob = str([tuple(r) for r in c.execute('SELECT * FROM enrollment_tokens')]) + str([tuple(r) for r in c.execute('SELECT * FROM audit')])
        self.assertNotIn(d['code'], blob)
        self.assertNotIn(d['code'].replace('-', ''), blob)

    def test_codes_are_unique_and_random(self):
        self.assertEqual(len({agent_server.new_code() for _ in range(500)}), 500)

    def test_single_use_with_normalised_input(self):
        d = self.create()
        status, _, e = self.enroll(d['code'].lower().replace('-', ' '))
        self.assertEqual(status, '201 Created', e)
        self.assertEqual(e['device_id'], d['device_id'])
        self.assertEqual(self.enroll(d['code'])[0], '403 Forbidden')

    def test_expiry_and_revocation(self):
        d = self.create()
        with app.con() as c:
            c.execute('UPDATE enrollment_tokens SET expires_at=?', (int(time.time()) - 1,))
        self.assertEqual(self.enroll(d['code'])[0], '403 Forbidden')
        d = self.create(name='Zwei')
        self.assertEqual(self.call('/api/enrollments/revoke', 'POST', {'device_id': d['device_id']}, self.admin)[0], '200 OK')
        self.assertEqual(self.enroll(d['code'])[0], '403 Forbidden')

    def test_failed_attempts_are_throttled_and_a_valid_code_waits(self):
        d = self.create()
        for _ in range(agent_server.ENROLL_LIMIT):
            self.assertEqual(self.enroll('AAAA-AAAA-AAAA')[0], '403 Forbidden')
        status, headers, _ = self.enroll(d['code'])
        self.assertEqual(status, '429 Too Many Requests')
        self.assertIn('Retry-After', headers)
        agent_server.ENROLL_LOCKED[0] = 0.0
        self.assertEqual(self.enroll(d['code'])[0], '201 Created')

    def enroll_from(self, code, address):
        raw = json.dumps({'code': code, 'csr': self.csr()}).encode()
        result = []
        env = {'REQUEST_METHOD': 'POST', 'PATH_INFO': '/api/agents/enroll', 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_REAL_IP': address}
        b''.join(app.application(env, lambda s, h: result.extend([s, dict(h)])))
        return result[0]

    def test_one_address_is_locked_without_locking_the_school(self):
        d = self.create()
        for _ in range(agent_server.ENROLL_ADDR_LIMIT):
            self.assertEqual(self.enroll_from('AAAA-AAAA-AAAA', '10.1.1.99'), '403 Forbidden')
        self.assertEqual(self.enroll_from(d['code'], '10.1.1.99'), '429 Too Many Requests', 'der Angreifer ist gesperrt')
        self.assertEqual(self.enroll_from(d['code'], '10.1.1.5'), '201 Created', 'ein anderes Gerät kann sich weiter registrieren')

    def test_address_header_is_ignored_unless_it_comes_from_nginx(self):
        self.assertIsNone(app.enroll_address({'REMOTE_ADDR': '10.1.1.7', 'HTTP_X_REAL_IP': '10.1.1.8'}))
        self.assertIsNone(app.enroll_address({'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_REAL_IP': 'kein; DROP'}))
        self.assertEqual(app.enroll_address({'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_REAL_IP': '10.1.1.8'}), '10.1.1.8')

    def test_forwarded_address_is_only_trusted_from_configured_proxies(self):
        env = {'REMOTE_ADDR': '10.1.1.2', 'HTTP_X_REAL_IP': '10.1.1.8'}
        self.assertIsNone(app.enroll_address(env), 'Standard: nur Loopback ist vertrauenswürdig')
        with patch.dict(os.environ, {'SCHULLINUX_TRUSTED_PROXIES': '10.1.1.2, 192.168.0.0/24'}):
            self.assertEqual(app.enroll_address(env), '10.1.1.8')
            self.assertEqual(app.enroll_address({**env, 'REMOTE_ADDR': '192.168.0.9'}), '10.1.1.8')
            self.assertIsNone(app.enroll_address({**env, 'REMOTE_ADDR': '10.1.1.3'}))
            self.assertIsNone(app.enroll_address({**env, 'REMOTE_ADDR': '127.0.0.1'}), 'die Liste ersetzt den Standard')
        with patch.dict(os.environ, {'SCHULLINUX_TRUSTED_PROXIES': 'unsinn,,'}):
            self.assertIsNone(app.enroll_address(env))
            self.assertIsNone(app.enroll_address({'REMOTE_ADDR': '', 'HTTP_X_REAL_IP': '10.1.1.8'}))
        self.assertEqual(app.enroll_address({'REMOTE_ADDR': '::1', 'HTTP_X_REAL_IP': '2001:db8:1:2:aaaa::1'}), '2001:db8:1:2::/64')
        self.assertEqual(app.enroll_address({'REMOTE_ADDR': '::ffff:127.0.0.1', 'HTTP_X_REAL_IP': '::ffff:10.1.1.8'}), '10.1.1.8', 'IPv4 in IPv6-Schreibweise zählt als IPv4')

    def test_failed_attempt_flood_writes_a_bounded_number_of_audit_rows(self):
        for _ in range(20):
            self.enroll('AAAA-AAAA-AAAA')
        with app.con() as c:
            rows = c.execute("SELECT COUNT(*) FROM audit WHERE action='agent_registrierung_fehlgeschlagen'").fetchone()[0]
        self.assertLessEqual(rows, 2)

    def test_features_are_stored_and_returned(self):
        d = self.create(features={'screen': True, 'control': False, 'files': False, 'internet': True, 'maintenance': True, 'auto_update': False})
        _, _, e = self.enroll(d['code'])
        self.assertIs(e['features']['files'], False)
        self.assertIs(e['features']['auto_update'], False)
        self.assertEqual(e['device_name'], 'Terra-01')
        self.assertIn('ssh', e)

    def test_default_features_exclude_remote_control(self):
        d = self.create()
        _, _, e = self.enroll(d['code'])
        self.assertIs(e['features']['control'], False)
        self.assertIs(e['features']['screen'], True)

    def test_pending_address_is_adopted_with_hostkeys(self):
        d = self.create()
        self.assertTrue(self.devices()[0]['host'].startswith('pending-'))
        _, _, e = self.enroll(d['code'], hostname='terra01', ssh_host_keys=[HOSTKEY])
        self.assertEqual(e['device_id'], d['device_id'])
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM device_hostkeys').fetchone()[0], 1)
            fp = c.execute('SELECT certificate_fingerprint FROM agents').fetchone()[0]
        agent_server.heartbeat(app.con, fp, {'protocol': agent_server.PROTOCOL, 'version': '0.7.0', 'capabilities': ['heartbeat'], 'wait': 0}, peer='10.1.1.195')
        self.assertEqual(self.devices()[0]['host'], '10.1.1.195')

    def devices(self):
        return self.call('/api/inventory', headers=self.admin)[2]['devices']

    def known_hosts(self):
        known = self.base / 'known_hosts'
        cfg = self.base / 'transfer-n8.json'
        cfg.write_text(json.dumps({'identity_file': str(self.base / 'id'), 'known_hosts': str(known)}))
        for p in (patch.object(app, 'TRANSFER_CFG', cfg), patch.object(app, 'MAINT_CFG', self.base / 'fehlt.json')):
            p.start(); self.addCleanup(p.stop)
        return known

    def test_n8_known_hosts_entries_of_a_host_are_replaced_not_accumulated(self):
        known = self.known_hosts()
        known.write_text('10.1.1.7 ssh-ed25519 FREMD\n10.1.1.195 ssh-ed25519 ALT\n')
        app.ensure_known_hosts('10.1.1.195', [HOSTKEY])
        lines = known.read_text().splitlines()
        self.assertIn('10.1.1.7 ssh-ed25519 FREMD', lines)
        self.assertNotIn('10.1.1.195 ssh-ed25519 ALT', lines, 'der Schlüssel der früheren Maschine gilt nicht weiter')
        self.assertIn('10.1.1.195 ' + HOSTKEY, lines)
        app.ensure_known_hosts('10.1.1.195', [HOSTKEY])
        self.assertEqual(known.read_text().splitlines().count('10.1.1.195 ' + HOSTKEY), 1)

    def test_n8_deleting_a_device_removes_its_known_hosts_entries(self):
        known = self.known_hosts()
        status, _, made = self.call('/api/devices', 'POST', {'name': 'PC-N8', 'host': '10.1.1.99'}, self.admin)
        self.assertEqual(status, '201 Created', made)
        known.write_text('10.1.1.99 ssh-ed25519 A\n10.1.1.7 ssh-ed25519 B\n# Kommentar\n')
        did = next(d['id'] for d in self.devices() if d['host'] == '10.1.1.99')
        self.assertEqual(self.call(f'/api/devices/{did}', 'DELETE', None, self.admin)[0], '200 OK')
        self.assertEqual(known.read_text().splitlines(), ['10.1.1.7 ssh-ed25519 B', '# Kommentar'])

    def test_b3_a_failed_server_certificate_renewal_keeps_the_working_pair(self):
        directory = agent_server.ensure_pki(self.base, ['10.1.1.26'])
        key, crt = (directory / 'server.key').read_bytes(), (directory / 'server.crt').read_bytes()
        with patch.object(agent_server, 'sign', side_effect=RuntimeError('openssl kaputt')):
            with self.assertRaises(RuntimeError):
                agent_server.ensure_pki(self.base, ['10.1.1.26', '10.1.1.27'])  # andere Namen: Erneuerung nötig
        self.assertEqual((directory / 'server.key').read_bytes(), key)
        self.assertEqual((directory / 'server.crt').read_bytes(), crt)
        agent_server.ensure_pki(self.base, ['10.1.1.26', '10.1.1.27'])  # danach klappt es
        self.assertNotEqual((directory / 'server.crt').read_bytes(), crt)

    def test_invalid_hostkeys_are_dropped(self):
        d = self.create()
        self.enroll(d['code'], ssh_host_keys=['rm -rf /', 'ssh-rsa A\nB', HOSTKEY])
        with app.con() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM device_hostkeys').fetchone()[0], 1)

    def test_duplicate_identity_is_detected(self):
        d = self.create()
        self.enroll(d['code'])
        with app.con() as c:
            fp = c.execute('SELECT certificate_fingerprint FROM agents').fetchone()[0]
        beat = lambda ip: agent_server.heartbeat(app.con, fp, {'protocol': agent_server.PROTOCOL, 'version': '0.7.0', 'capabilities': ['heartbeat'], 'wait': 0}, peer=ip)
        for ip in ('10.1.1.5', '10.1.1.6', '10.1.1.5'):
            beat(ip)
        with app.con() as c:
            self.assertTrue(c.execute('SELECT duplicate_at FROM agents').fetchone()[0])
            self.assertEqual(c.execute("SELECT count(*) FROM audit WHERE action='agent_doppelte_identitaet'").fetchone()[0], 1)

    def test_only_admins_create_and_list(self):
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        teacher = self.login('lehrer', 'LehrerPasswort123')
        for path, method in (('/api/enrollments', 'POST'), ('/api/enrollments', 'GET'), ('/api/server-info', 'GET'), ('/api/enrollments/revoke', 'POST')):
            self.assertEqual(self.call(path, method, {'name': 'x'}, teacher)[0], '403 Forbidden', path)
        self.assertEqual(self.call('/api/enrollments', 'POST', {'name': 'x'}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')

    def test_pending_list_and_server_info(self):
        d = self.create()
        listed = self.call('/api/enrollments', headers=self.admin)[2]['enrollments']
        self.assertEqual([x['device_id'] for x in listed], [d['device_id']])
        self.assertNotIn('code', json.dumps(listed))
        info = self.call('/api/server-info', headers=self.admin)[2]
        self.assertEqual(info['version'], app.VERSION)
        self.assertIsNone(info['client_package'])

    def test_client_package_download_is_restricted(self):
        folder = self.base / 'pkg' / 'client'
        folder.mkdir(parents=True)
        (folder / 'schullinux-client_0.13.0_all.deb').write_bytes(b'deb')
        (folder / 'geheim.txt').write_text('x')
        info = self.call('/api/server-info', headers=self.admin)[2]['client_package']
        self.assertEqual(info['file'], 'schullinux-client_0.13.0_all.deb')
        status, _, body = self.call('/client/schullinux-client_0.13.0_all.deb')
        self.assertEqual((status, body), ('200 OK', b'deb'))
        for name in ('geheim.txt', '..%2Fx', 'schullinux-client_0.13.0_all.deb/../geheim.txt'):
            self.assertEqual(self.call('/client/' + name)[0], '404 Not Found', name)
        (folder / 'schullinux-client_9.9.9_all.deb').symlink_to(folder / 'geheim.txt')
        self.assertEqual(self.call('/client/schullinux-client_9.9.9_all.deb')[0], '404 Not Found')

    def test_tls_fingerprint_shown_when_certificate_exists(self):
        self.assertIn('tls_sha256', self.create())


if __name__ == '__main__':
    unittest.main()
