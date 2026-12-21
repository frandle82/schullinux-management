#!/usr/bin/env python3
"""Agent-Registrierung, mTLS-Empfang und zentrale Geräteauswahl. Echtes openssl, nur 127.0.0.1."""
import gc, socket, sqlite3, io, json, os, ssl, tempfile, threading, time, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server
import app

ROOT = Path(__file__).resolve().parents[1]
client = SourceFileLoader('slmc_agent', str(ROOT / 'client/schullinux-agent')).load_module()


class LiveModules:
    count = 0


class AgentTest(unittest.TestCase):
    def setUp(self):
        # sqlite3-Verbindungen aus "with app.con()" schließt erst die Speicherbereinigung; select() im Client
        # verträgt nur Deskriptoren unter 1024, und hier laufen Server und Client im selben Prozess.
        gc.collect()
        # Die bisherigen Tests prüfen die HTTP-Langabfrage; der persistente Kanal hat eigene Tests (tests/test_agent_channel.py).
        patcher = patch.dict(os.environ, {'SCHULLINUX_NO_CHANNEL': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(client.close_channel)
        self.modes = {}
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['127.0.0.1', 'localhost']}))
        for patcher in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'),
                        patch.object(agent_server, 'CFG', cfg), patch.object(client, 'STATE', base / 'client')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.base = base
        app.init_db()
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'PC-1','pc1',1),(2,'PC-2','pc2',1)")
        self.admin = self.login('admin', 'SicheresTestpasswort!')

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)),
               'wsgi.input': io.BytesIO(raw), 'HTTP_COOKIE': headers.get('Cookie', ''),
               'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
        return result[0], result[1], json.loads(out)

    def login(self, user, password):
        _, headers, data = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': headers['Set-Cookie'], 'X-CSRF-Token': data['csrf']}

    def teacher(self):
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        return self.login('lehrer', 'LehrerPasswort123')

    def token(self, device=1):
        status, _, data = self.call('/api/agents/tokens', 'POST', {'device_id': device}, self.admin)
        self.assertEqual(status, '201 Created', data)
        return data['token']

    def csr(self, curve='prime256v1'):
        key, out = self.base / 'k', self.base / 'r'
        agent_server.openssl('ecparam', '-name', curve, '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=test', '-out', str(out))
        return out.read_text()

    def enroll(self, token, csr=None):
        return self.call('/api/agents/enroll', 'POST', {'token': token, 'csr': csr or self.csr()})

    def agents(self, headers=None):
        return self.call('/api/agents', headers=headers or self.admin)[2]['agents']

    # Registrierung

    def test_token_is_single_use_and_stored_hashed(self):
        token = self.token()
        status, _, data = self.enroll(token)
        self.assertEqual((status, data['device_id'], data['agent_url']), ('201 Created', 1, 'https://127.0.0.1:8444'))
        self.assertEqual(self.enroll(token)[0], '403 Forbidden')
        with app.con() as c:
            self.assertNotIn(token, str([tuple(r) for r in c.execute('SELECT * FROM enrollment_tokens')]))
            self.assertNotIn(token, str([tuple(r) for r in c.execute('SELECT * FROM audit')]))

    def test_expired_replaced_and_unknown_tokens_are_rejected(self):
        old = self.token()
        new = self.token()
        self.assertEqual(self.enroll(old)[0], '403 Forbidden')
        self.assertEqual(self.enroll('x' * 43)[0], '403 Forbidden')
        with app.con() as c:
            c.execute('UPDATE enrollment_tokens SET expires_at=?', (int(time.time()) - 1,))
        self.assertEqual(self.enroll(new)[0], '403 Forbidden')

    def test_bad_request_does_not_consume_token(self):
        token = self.token()
        self.assertEqual(self.enroll(token, 'kein Antrag')[0], '400 Bad Request')
        self.assertEqual(self.enroll(token, self.csr('secp384r1'))[0], '400 Bad Request')
        self.assertEqual(self.enroll(token)[0], '201 Created')

    def test_only_admin_creates_tokens_and_revokes_and_csrf_is_required(self):
        teacher = self.teacher()
        for path in ('/api/agents/tokens', '/api/agents/revoke'):
            self.assertEqual(self.call(path, 'POST', {'device_id': 1}, teacher)[0], '403 Forbidden')
            self.assertEqual(self.call(path, 'POST', {'device_id': 1}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call('/api/agents')[0], '403 Forbidden')
        self.assertEqual(self.enroll(self.token())[0], '201 Created')
        self.assertNotIn('certificate_fingerprint', self.agents(teacher)[0])
        self.assertIn('certificate_fingerprint', self.agents()[0])

    def test_disabled_by_default(self):
        token = self.token()
        agent_server.CFG.unlink()
        self.assertEqual(self.enroll(token)[0], '403 Forbidden')
        self.assertEqual(self.call('/api/agents/tokens', 'POST', {'device_id': 1}, self.admin)[0], '400 Bad Request')
        self.assertFalse(self.call('/api/agents', headers=self.admin)[2]['enabled'])
        self.assertIsNone(agent_server.start(self.base, app.con))

    def test_deleted_device_leaves_no_agent_token_or_selection_behind(self):
        self.enroll(self.token(2))
        pending = self.token(2)
        self.call('/api/device-selection', 'PUT', {'device_ids': [1, 2]}, self.admin)
        self.assertEqual(self.call('/api/devices/2', 'DELETE', {}, self.admin)[0], '200 OK')
        self.assertEqual(self.agents(), [])
        self.assertEqual(self.enroll(pending)[0], '403 Forbidden')
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host) VALUES(2,'Neu','neu')")
        self.assertEqual(self.call('/api/device-selection', headers=self.admin)[2]['device_ids'], [1])

    # mTLS mit dem echten Client

    def start_server(self):
        server = agent_server.make_server({'bind': '127.0.0.1', 'port': 0, 'server_names': ['127.0.0.1', 'localhost']}, app.DATA, app.con)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def install_client(self, port, device=1):
        data = self.enroll(self.token(device), self.client_csr())[2]
        client.write('client.crt', data['certificate'])
        client.write('ca.crt', data['ca_certificate'])
        client.write('agent.json', json.dumps({'agent_url': f'https://127.0.0.1:{port}', 'device_id': device}))

    def client_csr(self):
        client.STATE.mkdir(parents=True, exist_ok=True)
        key, out = client.STATE / 'client.key', self.base / 'client.csr'
        agent_server.openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=pc', '-out', str(out))
        return out.read_text()

    def test_heartbeat_over_mtls_then_revocation(self):
        port = self.start_server()
        self.install_client(port)
        self.assertEqual(self.agents()[0]['state'], 'getrennt')
        self.assertEqual(client.beat()['commands'], [])
        agent = self.agents()[0]
        self.assertEqual((agent['state'], agent['version'], agent['capabilities']), ('verbunden', client.VERSION, ['heartbeat', 'cert-renew/1']))
        self.assertEqual(self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)[2]['revoked'], 1)
        self.assertRaisesRegex(ValueError, 'nicht .*zugelassen', client.beat)
        self.assertEqual(self.agents()[0]['state'], 'gesperrt')

    def test_reenrollment_replaces_the_old_certificate(self):
        port = self.start_server()
        self.install_client(port)
        old = [(client.STATE / n).read_text() for n in ('client.crt', 'client.key')]
        self.install_client(port)
        client.beat()
        client.write('client.crt', old[0])
        client.write('client.key', old[1])
        self.assertRaises(ValueError, client.beat)

    def test_connection_without_or_with_foreign_certificate_is_refused(self):
        port = self.start_server()
        self.install_client(port)
        context = ssl.create_default_context(cafile=str(client.STATE / 'ca.crt'))
        body = {'protocol': 1, 'version': '1', 'capabilities': []}
        url = f'https://127.0.0.1:{port}'
        with self.assertRaises((OSError, client.http.client.HTTPException)):
            client.post(url, '/v1/heartbeat', body, context)
        key, crt = self.base / 'f.key', self.base / 'f.crt'
        agent_server.openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-x509', '-new', '-key', str(key), '-subj', '/CN=fremd', '-days', '1', '-out', str(crt))
        context.load_cert_chain(crt, key)
        with self.assertRaises((OSError, client.http.client.HTTPException)):
            client.post(url, '/v1/heartbeat', body, context)

    def test_dribbling_connections_cannot_block_agents(self):
        with patch.object(agent_server, 'DEADLINE', 1), patch.object(agent_server, 'MAX_CONNECTIONS', 4), \
                patch.object(agent_server, 'PER_ADDRESS', 99):
            port = self.start_server()
            self.install_client(port)
            stop = threading.Event()
            socks = [client.socket.create_connection(('127.0.0.1', port)) for _ in range(4)]

            def dribble():
                # Anfang eines großen ClientHello, danach häppchenweise: das Socket-Timeout greift nie.
                data = b'\x16\x03\x01\x40\x00' + b'\x00' * 100
                for byte in data:
                    for s in socks:
                        try:
                            s.send(bytes([byte]))
                        except OSError:
                            pass
                    if stop.wait(0.2):
                        return
            thread = threading.Thread(target=dribble)
            thread.start()
            try:
                time.sleep(2)
                self.assertEqual(client.beat()['commands'], [])
            finally:
                stop.set()
                thread.join()
                for s in socks:
                    s.close()

    def test_one_address_cannot_take_all_connections(self):
        with patch.object(agent_server, 'PER_ADDRESS', 2):
            port = self.start_server()
            socks = [client.socket.create_connection(('127.0.0.1', port), timeout=5) for _ in range(3)]
            try:
                self.assertEqual(socks[2].recv(1), b'')
            finally:
                for s in socks:
                    s.close()

    def test_key_type_cannot_be_faked_through_the_request_name(self):
        token = self.token()
        key, out = self.base / 'rsa.key', self.base / 'rsa.csr'
        agent_server.openssl('genrsa', '-out', str(key), '2048')
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=prime256v1', '-out', str(out))
        self.assertEqual(self.enroll(token, out.read_text())[0], '400 Bad Request')
        self.assertEqual(self.enroll(token)[0], '201 Created')

    # Internetsperre

    def fake_client(self, port):
        """Echter Agent und echter Root-Helfer; nur das Sperrskript selbst ist eine Attrappe."""
        helper = SourceFileLoader('slmc_helper_agent_test', str(ROOT / 'client/schullinux-helper')).load_module()
        state = {'blocked': False, 'calls': []}
        real = helper.subprocess.run

        def run(args, **kwargs):
            if args[0] != helper.INTERNET:
                return real(args, **kwargs)
            state['calls'].append((args[1], kwargs['input'].decode()))
            if args[1] != 'status':
                state['blocked'] = args[1] == 'on'
            answer = {'ok': True, 'blocked': state['blocked'], 'filter_running': True}
            return type('Done', (), {'stdout': json.dumps(answer).encode() + b'\n'})()
        for patcher in (patch.object(helper.subprocess, 'run', run),
                        patch.object(client, 'helper', lambda request: helper.handle(json.dumps(request))),
                        patch.object(client, 'capabilities', lambda: ['heartbeat', 'internet-lock'])):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.install_client(port)
        return state

    def agent_loop(self):
        stop = threading.Event()

        def loop():
            result = None
            while not stop.is_set():
                result, _ = client.step(result, wait=1)
        thread = threading.Thread(target=loop)
        thread.start()

        def end():
            stop.set()
            thread.join(10)
        self.addCleanup(end)
        for _ in range(100):
            if self.agents() and self.agents()[0]['state'] == 'verbunden':
                return
            time.sleep(0.1)
        self.fail('Agent nicht verbunden')

    def states(self):
        return self.call('/api/internet-lock/status', headers=self.admin)[2]['states']

    def test_lock_and_unlock_through_the_agent(self):
        state = self.fake_client(self.start_server())
        self.agent_loop()
        self.call('/api/internet/whitelist', 'POST', {'domains': ['wikipedia.org']}, self.admin)
        teacher = self.teacher()
        for path, blocked in (('/api/internet-lock', True), ('/api/internet-unlock', False)):
            status, _, data = self.call(path, 'POST', {'device_ids': [1]}, teacher)
            self.assertEqual(status, '200 OK', data)
            self.assertEqual((data['results'][0]['ok'], data['results'][0]['blocked'], state['blocked']), (True, blocked, blocked), data)
            self.assertEqual((self.states()[0]['blocked'], self.states()[0]['pending']), (blocked, False))
        self.assertIn(('on', '["wikipedia.org"]'), state['calls'])
        with app.con() as c:
            actions = [r[0] for r in c.execute("SELECT action FROM audit WHERE action LIKE 'internet_%' ORDER BY id")]
        self.assertEqual(actions, ['internet_whitelist', 'internet_sperren', 'internet_freigeben'])

    def test_unanswered_command_expires_and_unlock_overtakes_lock(self):
        self.install_client(self.start_server())
        with app.con() as c:
            c.execute('UPDATE agents SET last_seen_at=?,capabilities=?', (int(time.time()), '["internet-lock"]'))
        with patch.object(app, 'INTERNET_WAIT', 0):
            first = self.call('/api/internet-lock', 'POST', {'device_ids': [1]}, self.admin)[2]['results'][0]
            self.call('/api/internet/networks', 'POST', {'networks': ['10.9.0.0/16']}, self.admin)
            with app.con() as c:
                self.assertEqual(agent_server.pending_commands(c, 1)[0]['domains']['networks'], ['10.9.0.0/16'])
            self.assertFalse(first['ok'])
            self.assertIn('Noch keine Rückmeldung', first['error'])
            self.call('/api/internet-unlock', 'POST', {'device_ids': [1]}, self.admin)
        with app.con() as c:
            self.assertEqual([x['action'] for x in agent_server.pending_commands(c, 1)], ['internet-unlock'])
            c.execute('UPDATE internet_lock_states SET command_expires=0')
            self.assertEqual(agent_server.pending_commands(c, 1), [])
        self.assertEqual((self.states()[0]['pending'], self.states()[0]['error']), (False, 'Gerät nicht erreicht'))

    def test_old_agent_command_never_overrides_a_later_failed_intent(self):
        self.install_client(self.start_server())

        def agent_seen(ago):
            with app.con() as c:
                c.execute('UPDATE agents SET last_seen_at=?,capabilities=?', (int(time.time()) - ago, '["internet-lock"]'))

        def failing_ssh(host, action, data=None):
            raise RuntimeError('nicht erreichbar')
        for configured in (True, False):
            agent_seen(0)
            with patch.object(app, 'INTERNET_WAIT', 0):
                self.call('/api/internet-unlock', 'POST', {'device_ids': [1]}, self.admin)
            agent_seen(3600)
            with patch.object(app, 'maint_ssh', failing_ssh):
                if configured:
                    with patch.object(app, 'maintenance_config', lambda: {}):
                        self.assertFalse(self.call('/api/internet-lock', 'POST', {'device_ids': [1]}, self.admin)[2]['results'][0]['ok'])
                else:
                    self.assertEqual(self.call('/api/internet-lock', 'POST', {'device_ids': [1]}, self.admin)[0], '400 Bad Request')
            with app.con() as c:
                self.assertEqual(agent_server.pending_commands(c, 1), [], configured)

    def test_without_capable_agent_the_maintenance_channel_is_used(self):
        calls = []

        def ssh(host, action, data=None):
            calls.append((host, action))
            return {'ok': True, 'blocked': True, 'filter_running': True}
        with patch.object(app, 'maintenance_config', lambda: {}), patch.object(app, 'maint_ssh', ssh):
            data = self.call('/api/internet-lock', 'POST', {'device_ids': [2]}, self.admin)[2]
        self.assertEqual((calls, data['results'][0]['ok']), ([('pc2', 'internet-on')], True))
        self.assertEqual((self.states()[0]['device_id'], self.states()[0]['blocked']), (2, True))

    def test_lock_endpoints_require_csrf(self):
        for path in ('/api/internet-lock', '/api/internet-unlock'):
            self.assertEqual(self.call(path, 'POST', {'device_ids': [1]}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call('/api/internet-lock/status')[0], '403 Forbidden')

    def test_helper_accepts_only_the_fixed_actions(self):
        helper = SourceFileLoader('slmc_helper_fixed', str(ROOT / 'client/schullinux-helper')).load_module()
        with patch.object(helper.subprocess, 'run', side_effect=AssertionError('darf nicht laufen')):
            for line in (b'', b'x', b'[]', b'{"action":"apply"}', b'{"action":"internet-lock"}', b'{"action":["internet-status"]}',
                         b'{"action":"internet-status; reboot"}'):
                self.assertEqual(helper.handle(line), {'ok': False, 'error': 'Aktion nicht erlaubt'}, line)

    def test_heartbeat_rejects_malformed_reports(self):
        for data in ({}, [], {'protocol': 2}, {'protocol': 1, 'version': 'x' * 21, 'capabilities': []},
                     {'protocol': 1, 'version': '1', 'capabilities': ['rm -rf']}):
            self.assertEqual(agent_server.heartbeat(app.con, 'x', data)[0], 400)

    def test_enroll_pins_the_web_certificate(self):
        # Der Empfangsport dient hier nur als beliebiger TLS-Server mit bekanntem Zertifikat.
        port = self.start_server()
        other = self.base / 'agent-pki' / 'ca.crt'
        with self.assertRaises((ValueError, OSError)):
            client.enroll(f'https://127.0.0.1:{port}', str(other), 'x' * 43)
        self.assertFalse((client.STATE / 'client.key').exists())

    # Zentrale Auswahl

    def test_selection_is_per_user_filtered_and_expires(self):
        teacher = self.teacher()
        status, _, data = self.call('/api/device-selection', 'PUT', {'device_ids': [2, 1, 2, 99]}, self.admin)
        self.assertEqual((status, data['device_ids']), ('200 OK', [2, 1]))
        self.assertEqual(self.call('/api/device-selection', headers=teacher)[2]['device_ids'], [])
        self.assertEqual(self.call('/api/device-selection', headers=self.admin)[2]['device_ids'], [2, 1])
        with app.con() as c:
            c.execute('UPDATE device_selection SET updated_at=?', (int(time.time()) - app.TTL - 1,))
        self.assertEqual(self.call('/api/device-selection', headers=self.admin)[2]['device_ids'], [])

    def test_selection_requires_csrf_and_valid_ids(self):
        self.assertEqual(self.call('/api/device-selection')[0], '403 Forbidden')
        self.assertEqual(self.call('/api/device-selection', 'PUT', {'device_ids': [1]}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        for bad in (None, 'x', [0], ['1'], [True], [2 ** 70], list(range(1, 502))):
            self.assertEqual(self.call('/api/device-selection', 'PUT', {'device_ids': bad}, self.admin)[0], '400 Bad Request', bad)


    # Live-Ansicht

    OFFER = 'v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n'

    def live_setup(self, old=False):
        """Echter Agent und echtes Protokoll des Sitzungs-Agenten; nur GStreamer ist eine Attrappe."""
        # Eigenes Modul je Test: Übrig gebliebene serve-Threads früherer Tests läsen sonst den neuen SOCKET.
        LiveModules.count += 1
        session = SourceFileLoader(f'slmc_session_live{LiveModules.count}', str(ROOT / 'client/schullinux-session-agent')).load_module()
        running, modes = {}, self.modes
        real = session.handle
        self.reported = False  # was der Sitzungs-Agent beim Abgleich meldet

        def handle(request, streams):
            # Steuerungen hier selbst starten: es zählt das Protokoll, nicht die Pipeline.
            if request.get('op') == 'start' and request.get('mode') == 'steuern':
                return {'ok': True, 'answer': streams.start(request['session'], request['offer'], 'steuern')}
            answer = real(request, streams)
            if old:
                answer.pop('preview', None)
            if request.get('op') == 'sync':
                answer['control'] = self.reported
            return answer

        class Streams:
            def start(self, sid, offer, mode='ansehen'):
                modes[sid] = mode
                if 'kaputt' in offer:
                    raise RuntimeError('keine Anzeige')
                running[sid] = offer
                return 'v=0 antwort'

            def keep(self, sids):
                for sid in set(running) - sids:
                    del running[sid]

            def ids(self):
                return list(running)

        short = tempfile.TemporaryDirectory(dir='/tmp')  # AF_UNIX-Pfade sind kurz begrenzt
        self.addCleanup(short.cleanup)
        path = short.name + '/s'
        for patcher in (patch.object(client, 'peer_allowed', lambda connection: True),
                        patch.object(client, 'INTERNET_CONF', self.base / 'fehlt'),
                        patch.object(session, 'handle', handle), patch.object(client, 'MODES', {}),
                        patch.object(client, 'CONTROL_FILE', self.base / 'remote-control'),
                        patch.object(client, 'STREAMS', []), patch.object(session, 'SOCKET', path)):
            patcher.start()
            self.addCleanup(patcher.stop)
        link = client.SessionLink(path)
        patcher = patch.object(client, 'LINK', link)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(link.server.close)
        threading.Thread(target=session.serve, args=(Streams(),), daemon=True).start()
        self.install_client(self.start_server())
        self.agent_loop()
        for _ in range(100):
            if ('live' if old else 'preview') in self.agents()[0]['capabilities']:
                return running
            time.sleep(0.1)
        self.fail('Sitzungs-Agent nicht gemeldet')

    def until(self, condition):
        for _ in range(100):
            if condition():
                return
            time.sleep(0.1)
        self.fail('Bedingung nicht erreicht')

    def start_live(self, who, offer=None):
        return self.call('/api/live-sessions', 'POST', {'device_id': 1, 'offer': offer or self.OFFER}, who)

    def test_live_view_from_offer_to_end(self):
        running = self.live_setup()
        teacher = self.teacher()
        status, _, data = self.start_live(teacher)
        self.assertEqual((status, data.get('answer')), ('201 Created', 'v=0 antwort'), data)
        first = data['id']
        self.assertIn(first, running)
        path = '/api/live-sessions/' + first
        self.assertEqual(self.call(path, 'POST', {}, teacher)[0], '200 OK')
        self.assertEqual(self.call(path, 'POST', {}, self.admin)[0], '404 Not Found')  # fremde Sitzung
        self.call(path, 'DELETE', {}, self.admin)
        self.assertIn(first, running)
        self.assertEqual(self.call(path, 'DELETE', {}, teacher)[0], '200 OK')
        self.until(lambda: not running)
        self.assertEqual(self.call(path, 'POST', {}, teacher)[0], '404 Not Found')
        second = self.start_live(teacher)[2]['id']
        third = self.start_live(teacher)[2]['id']  # eine Einzelansicht je Lehrkraft
        self.until(lambda: list(running) == [third])
        self.assertNotEqual(second, third)
        self.call('/api/logout', 'POST', {}, teacher)
        self.until(lambda: not running)
        with app.con() as c:
            actions = [r[0] for r in c.execute("SELECT action FROM audit WHERE action LIKE 'live_%' ORDER BY id")]
            leftover = c.execute('SELECT COUNT(*) FROM live_sessions WHERE offer IS NOT NULL OR answer IS NOT NULL').fetchone()[0]
        self.assertEqual(actions, ['live_start', 'live_ende'] * 3)
        self.assertEqual(leftover, 0)

    def open_live(self, username):
        with app.con() as c:
            now = int(time.time())
            c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at,answer) VALUES(?,?,1,'ansehen',?,?,'v=0')",
                      (os.urandom(16).hex(), username, now, now))

    def open_users(self):
        with app.con() as c:
            return sorted(r[0] for r in c.execute('SELECT username FROM live_sessions WHERE ended_at IS NULL'))

    def ended(self):
        with app.con() as c:
            return c.execute("SELECT COUNT(*) FROM audit WHERE action='live_ende'").fetchone()[0]

    def test_invalidated_logins_end_live_views(self):
        teacher = self.teacher()
        with app.con() as c:
            uid = c.execute("SELECT id FROM users WHERE username='lehrer'").fetchone()[0]
        self.open_live('lehrer')
        self.open_live('admin')
        with patch.object(agent_server, 'notify') as notify:
            # Rollenwechsel und das eigene Passwort über die Verwaltung beenden keine Anmeldung.
            self.call(f'/api/users/{uid}', 'PUT', {'role': 'lehrkraft'}, self.admin)
            self.call('/api/users/1', 'PUT', {'password': 'NeuesAdminPasswort1'}, self.admin)
            self.assertEqual((self.open_users(), notify.call_count), (['admin', 'lehrer'], 0))
            self.assertEqual(self.call(f'/api/users/{uid}', 'PUT', {'password': 'NeuesLehrerPasswort1'}, self.admin)[0], '200 OK')
            self.assertEqual((self.open_users(), notify.call_count, self.ended()), (['admin'], 1, 1))
            self.open_live('lehrer')
            own = self.login('lehrer', 'NeuesLehrerPasswort1')
            status = self.call('/api/me/password', 'POST', {'current_password': 'NeuesLehrerPasswort1',
                                                            'new_password': 'NochEinPasswort123'}, own)[0]
            self.assertEqual((status, self.open_users(), notify.call_count, self.ended()), ('200 OK', ['admin'], 2, 2))
            self.open_live('lehrer')
            self.assertEqual(self.call(f'/api/users/{uid}', 'DELETE', {}, self.admin)[0], '200 OK')
            self.assertEqual((self.open_users(), notify.call_count, self.ended()), (['admin'], 3, 3))
            self.assertEqual(self.call('/api/logout', 'POST', {}, self.admin)[0], '200 OK')
            self.assertEqual((self.open_users(), notify.call_count, self.ended()), ([], 4, 4))

    def test_live_start_gets_a_longer_deadline_within_the_server_limits(self):
        session = SourceFileLoader('slmc_session_times', str(ROOT / 'client/schullinux-session-agent')).load_module()
        # drei Schritte von webrtcbin und das Sammeln der ICE-Kandidaten
        self.assertLess(3 * session.PATIENCE + 3, client.START_TIMEOUT)
        self.assertLess(client.START_TIMEOUT, app.LIVE_WAIT)
        self.assertLess(app.LIVE_WAIT, agent_server.LIVE_ANSWER)
        timeouts = []

        class Link:
            def request(self, message, timeout=8):
                timeouts.append((message['op'], timeout))
                return {'ok': True, 'streams': []}
        with patch.object(client, 'LINK', Link()):
            client.execute({'id': 'a', 'action': 'live-start', 'offer': 'v=0'})
        client.SessionLink.sync(Link(), [])
        self.assertEqual(timeouts, [('start', client.START_TIMEOUT), ('sync', 8)])

    def test_live_view_stops_without_renewal_and_reports_failures(self):
        running = self.live_setup()
        for bad in ('', 'x', self.OFFER + 'm=audio 9 RTP 0\r\n', 'v=0\r\n' + 'a' * 30000):
            self.assertEqual(self.call('/api/live-sessions', 'POST', {'device_id': 1, 'offer': bad}, self.admin)[0], '400 Bad Request')
        self.assertEqual(self.call('/api/live-sessions', 'POST', {'device_id': 1, 'offer': self.OFFER}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call('/api/live-sessions', 'POST', {'device_id': 2, 'offer': self.OFFER}, self.admin)[0], '400 Bad Request')
        status, _, data = self.start_live(self.admin, self.OFFER + 'a=kaputt\r\n')
        self.assertEqual((status, data['error']), ('504 Gateway Timeout', 'keine Anzeige'))
        session = self.start_live(self.admin)[2]['id']
        self.assertEqual(len(running), 1)
        self.until(lambda: client.STREAMS == [session])
        with app.con() as c:
            c.execute('UPDATE live_sessions SET renewed_at=?', (int(time.time()) - agent_server.LIVE_LEASE - 1,))
        agent_server.notify()
        self.until(lambda: not running)


    # Kartenströme

    def preview(self, who, device=1, **extra):
        return self.call('/api/live-sessions', 'POST', {'device_id': device, 'offer': self.OFFER, 'mode': 'vorschau', **extra}, who)

    def test_old_session_agent_gets_no_preview(self):
        running = self.live_setup(old=True)
        time.sleep(1.5)  # weitere Umläufe ändern daran nichts
        self.assertEqual(self.agents()[0]['capabilities'], ['heartbeat', 'live', 'screenshot', 'cert-renew/1'])
        self.assertEqual(self.preview(self.admin)[0], '400 Bad Request')
        self.assertEqual(client.execute({'id': 'a', 'action': 'live-start', 'offer': 'v=0', 'mode': 'vorschau'})['ok'], False)
        self.assertEqual(running, {})
        self.assertEqual(self.start_live(self.admin)[0], '201 Created')

    def test_preview_reaches_the_session_agent_and_the_single_view_replaces_it(self):
        running = self.live_setup()
        self.assertEqual(self.agents(self.teacher())[0]['capabilities'], ['heartbeat', 'live', 'preview', 'screenshot', 'cert-renew/1'])
        status, _, data = self.preview(self.admin)
        self.assertEqual(status, '201 Created', data)
        first = data['id']
        self.assertEqual(self.modes[first], 'vorschau')
        single = self.start_live(self.admin)[2]['id']
        self.until(lambda: list(running) == [single])
        self.assertEqual(self.modes[single], 'ansehen')
        self.assertEqual(self.call('/api/live-sessions/' + first, 'POST', {}, self.admin)[0], '404 Not Found')
        status, _, data = self.preview(self.admin)
        self.assertEqual((status, data['error']), ('400 Bad Request', 'An diesem Gerät läuft eine Einzelansicht'))
        with app.con() as c:
            audit = [(r[0], json.loads(r[1])['mode']) for r in c.execute(
                "SELECT action,result FROM audit WHERE action LIKE 'live_%' ORDER BY id")]
        self.assertEqual(audit, [('live_vorschau', 'vorschau'), ('live_start', 'ansehen')])

    def test_mode_is_validated_strictly(self):
        self.live_setup()
        for bad in ('', 'Vorschau', 'x', None, 1, True, [], ['vorschau'], {}):
            status, _, data = self.preview(self.admin, mode=bad)
            self.assertEqual((status, data['error']), ('400 Bad Request', 'Unbekannter Ansichtsmodus'), repr(bad))
        with app.con() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM live_sessions').fetchone()[0], 0)
            self.assertRaises(ValueError, agent_server.live_create, c, 'admin', 1, self.OFFER, 'x')
        self.assertEqual(client.execute({'id': 'a', 'action': 'live-start', 'offer': 'v=0', 'mode': 'x'})['ok'], False)

    def add_devices(self, last):
        with app.con() as c:
            c.executemany('INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)',
                          [(n, f'PC-{n}', f'pc{n}') for n in range(3, last + 1)])

    def create(self, username, device, mode):
        with app.con() as c:
            return agent_server.live_create(c, username, device, self.OFFER, mode)

    def test_limits_replacement_and_priority(self):
        self.add_devices(6)
        first = [self.create('a', d, 'vorschau') for d in (1, 2, 3, 4)]
        self.assertRaisesRegex(ValueError, 'Höchstens 4', self.create, 'a', 5, 'vorschau')
        replaced = self.create('a', 1, 'vorschau')  # ersetzt, zählt nicht doppelt
        self.create('b', 1, 'vorschau')
        self.assertRaisesRegex(ValueError, 'bereits', self.create, 'c', 1, 'vorschau')
        with app.con() as c:
            self.assertEqual(len(agent_server.live_active(c, 1, 'vorschau')), 2)
            self.assertNotIn(first[0], agent_server.live_active(c, 1))
        single = self.create('c', 1, 'ansehen')  # beendet die Vorschauen aller an diesem Gerät
        with app.con() as c:
            self.assertEqual(agent_server.live_active(c, 1), [single])
            self.assertEqual(agent_server.live_active(c, 2), [first[1]])
        self.assertNotIn(replaced, first)
        self.create('d', 1, 'ansehen')
        self.assertRaisesRegex(ValueError, 'bereits', self.create, 'e', 1, 'ansehen')
        kept = self.create('e', 2, 'ansehen')
        self.assertRaisesRegex(ValueError, 'bereits', self.create, 'e', 1, 'ansehen')
        with app.con() as c:
            # Die Ablehnung beendet nichts; eine Einzelansicht je Lehrkraft lässt ihre Vorschauen unberührt.
            self.assertEqual(agent_server.live_active(c, 2), [kept])
            self.assertEqual(agent_server.live_active(c, 3), [first[2]])
        moved = self.create('e', 3, 'ansehen')
        with app.con() as c:
            self.assertEqual((agent_server.live_active(c, 2), agent_server.live_active(c, 3)), ([], [moved]))

    def test_single_view_is_delivered_before_previews(self):
        preview = self.create('a', 1, 'vorschau')
        with app.con() as c:
            # Beide Aufträge gleichzeitig offen (der Server selbst beendet die Vorschau; hier zählt die Reihenfolge).
            c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at,offer) "
                      "VALUES('z','b',1,'ansehen',?,?,'v=0')", (int(time.time()) + 1,) * 2)
            self.assertEqual([(x['id'], x['mode']) for x in agent_server.pending_commands(c, 1)], [('z', 'ansehen')])
            c.execute("UPDATE live_sessions SET offer=NULL WHERE id='z'")
            self.assertEqual([(x['id'], x['mode']) for x in agent_server.pending_commands(c, 1)], [(preview, 'vorschau')])

    def test_live_command_goes_before_internet_lock_and_job_comes_last(self):
        self.create('a', 1, 'ansehen')
        with app.con() as c:
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,capabilities) VALUES(1,'fpx',1,?,?)",
                      (int(time.time()), '["internet-lock","message"]'))
            agent_server.request_lock(c, 1, True, ['wikipedia.org'], 'admin')
            self.assertEqual([x['action'] for x in agent_server.pending_commands(c, 1)], ['live-start'])
            c.execute("UPDATE live_sessions SET offer=NULL")
            self.assertEqual([x['action'] for x in agent_server.pending_commands(c, 1)], ['internet-lock'])
            job = agent_server.create_job(c, 'admin', 'b' * 32, 1, 'message', {'text': 'x', 'sender': 'admin', 'confirm': False})
        status, answer = agent_server.heartbeat(app.con, 'fpx', {'protocol': 1, 'version': '0.6.0', 'capabilities': ['internet-lock', 'message']})
        self.assertEqual((status, [x['action'] for x in answer['commands']]), (200, ['internet-lock']))
        with app.con() as c:
            c.execute("UPDATE internet_lock_states SET command_id=NULL")
        status, answer = agent_server.heartbeat(app.con, 'fpx', {'protocol': 1, 'version': '0.6.0', 'capabilities': ['internet-lock', 'message']})
        self.assertEqual([x['id'] for x in answer['commands']], [job])

    def test_waiting_preview_starts_are_capped_but_the_single_view_is_not(self):
        with patch.object(app, 'PREVIEW_WAITS', threading.BoundedSemaphore(1)) as slots:
            slots.acquire()
            status, _, data = self.call('/api/live-sessions', 'POST', {'device_id': 1, 'offer': self.OFFER, 'mode': 'vorschau'}, self.admin)
            self.assertEqual(status, '400 Bad Request')
            self.assertIn('zu viele Vorschauen', data['error'])
            slots.release()
            self.assertNotIn('zu viele', self.call('/api/live-sessions', 'POST', {'device_id': 1, 'offer': self.OFFER}, self.admin)[2].get('error', ''))

    def test_disabling_a_device_ends_and_logs_its_views(self):
        with app.con() as c:
            session = agent_server.live_create(c, 'admin', 1, self.OFFER)
        status, _, data = self.call('/api/devices/1', 'PUT', {'name': 'PC-1', 'host': 'pc1', 'enabled': False}, self.admin)
        self.assertEqual(status, '200 OK', data)
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit WHERE action='live_ende'").fetchone()[0], 1)
        self.assertEqual(self.call('/api/live-sessions/' + session, 'POST', {}, self.admin)[0], '404 Not Found')

    def test_repeated_previews_are_logged_once_per_window(self):
        for _ in range(3):
            with app.con() as c:
                agent_server.live_create(c, 'admin', 1, self.OFFER, 'vorschau')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit WHERE action LIKE 'live%'").fetchone()[0], 1)

    def test_one_teacher_cannot_take_all_preview_slots(self):
        with app.preview_slot('a'), app.preview_slot('a'):
            with self.assertRaises(ValueError):
                with app.preview_slot('a'):
                    pass
            with app.preview_slot('b'):
                pass
        with app.preview_slot('a'):
            pass

    def test_database_connections_close_with_their_block(self):
        with app.con() as c:
            c.execute('SELECT 1')
        self.assertRaises(sqlite3.ProgrammingError, c.execute, 'SELECT 1')

    def test_many_teachers_and_devices_never_exceed_the_limits(self):
        devices, teachers, silent = 30, 6, {29, 30}
        self.add_devices(devices)
        names = [f'lehrer{n}' for n in range(teachers)]
        for name in names:
            self.call('/api/users', 'POST', {'username': name, 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        logins = [self.login(name, 'LehrerPasswort123') for name in names]
        with app.con() as c:
            c.executemany("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,capabilities) "
                          "VALUES(?,?,0,?,?)", [(d, f'fp{d}', int(time.time()), '["live","preview"]') for d in range(1, devices + 1)])
            # Jede Grenze wird beim Anlegen geprüft, also in derselben Transaktion wie der neue Eintrag.
            c.execute('CREATE TABLE violations(what TEXT)')
            open_ = 'SELECT COUNT(*) FROM live_sessions WHERE ended_at IS NULL AND '
            checks = {'device': f'({open_}device_id=NEW.device_id AND mode=NEW.mode)>2',
                      'previews': f"({open_}username=NEW.username AND mode='vorschau')>4",
                      'single': f"({open_}username=NEW.username AND mode='ansehen')>1",
                      'twice': f"({open_}username=NEW.username AND device_id=NEW.device_id AND mode='vorschau')>1",
                      'priority': f"({open_}device_id=NEW.device_id AND mode='ansehen')>0 AND "
                                  f"({open_}device_id=NEW.device_id AND mode='vorschau')>0"}
            c.execute('CREATE TRIGGER limits AFTER INSERT ON live_sessions BEGIN ' + ''.join(
                f"INSERT INTO violations SELECT '{name}' WHERE {check};" for name, check in checks.items()) + ' END')
        stop, errors = threading.Event(), []

        def fake_agent(device):
            result = None
            while not stop.is_set():
                try:
                    status, answer = agent_server.heartbeat(app.con, f'fp{device}', {
                        'protocol': 1, 'version': 't', 'capabilities': ['live', 'preview'], 'result': result, 'wait': 1})
                    assert status == 200, answer
                    result = None
                    if answer['commands'] and device not in silent:
                        result = {'id': answer['commands'][0]['id'], 'ok': True, 'answer': 'v=0'}
                    else:
                        stop.wait(0.05)
                except Exception as error:
                    errors.append(repr(error))
                    return

        succeeded, statuses, lock = set(), [], threading.Lock()

        def teacher(number):
            for round_ in range(12):
                # Wenige Geräte je Runde, damit sich die Lehrkräfte in die Quere kommen.
                device = (number * 3 + round_ * 7) % 8 + 1 if round_ % 6 else 29 + number % 2
                mode = 'ansehen' if (number + round_) % 5 == 0 else 'vorschau'
                try:
                    status, _, data = self.call('/api/live-sessions', 'POST',
                                                {'device_id': device, 'offer': self.OFFER, 'mode': mode}, logins[number])
                    with lock:
                        statuses.append(status)
                        if status == '201 Created':
                            succeeded.add(data['id'])
                    if status == '201 Created' and round_ % 4 == 3:
                        self.call('/api/live-sessions/' + data['id'], 'DELETE', {}, logins[number])
                except Exception as error:
                    errors.append(repr(error))

        agents = [threading.Thread(target=fake_agent, args=(d,)) for d in range(1, devices + 1)]
        # Je Lehrkraft zwei gleichzeitige Abfolgen (zwei Tabs).
        requests = [threading.Thread(target=teacher, args=(n % teachers,)) for n in range(teachers * 2)]
        with patch.object(app, 'LIVE_WAIT', 3):
            try:
                for thread in agents + requests:
                    thread.start()
                for thread in requests:
                    thread.join(90)
                self.assertFalse(any(t.is_alive() for t in requests), 'Anfragen hängen')
            finally:
                stop.set()
                agent_server.notify()
                for thread in agents:
                    thread.join(20)
        self.assertEqual(errors, [])
        self.assertIn('201 Created', statuses)
        self.assertIn('504 Gateway Timeout', statuses)
        self.assertLessEqual(set(statuses), {'201 Created', '400 Bad Request', '504 Gateway Timeout'})
        with app.con() as c:
            self.assertEqual([r[0] for r in c.execute('SELECT what FROM violations')], [])
            rows = c.execute('SELECT * FROM live_sessions WHERE ended_at IS NULL').fetchall()
        # Offen bleibt nur, was eine Lehrkraft mit Erfolg erhalten hat; nichts wartet noch auf einen Client.
        self.assertEqual([r['id'] for r in rows if r['id'] not in succeeded or r['offer'] is not None or r['device_id'] in silent], [])
        for login in logins:
            self.call('/api/logout', 'POST', {}, login)
        with app.con() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM live_sessions WHERE ended_at IS NULL OR offer IS NOT NULL '
                                       'OR answer IS NOT NULL').fetchone()[0], 0)
            counts = dict(c.execute("SELECT action,COUNT(*) FROM audit WHERE action IN ('live_start','live_ende') GROUP BY action"))
        self.assertEqual(counts['live_start'], counts['live_ende'])

    def test_dripping_session_agent_cannot_stall_the_agent(self):
        short = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(short.cleanup)
        with patch.object(client, 'peer_allowed', lambda connection: True):
            link = client.SessionLink(short.name + '/s')
            self.addCleanup(link.server.close)
            pupil = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(pupil.close)
            pupil.connect(short.name + '/s')
            self.until(link.connected)
        stop = threading.Event()

        def drip():
            while not stop.wait(0.2):
                try:
                    pupil.send(b'x')
                except OSError:
                    return
        threading.Thread(target=drip, daemon=True).start()
        self.addCleanup(stop.set)
        started = time.monotonic()
        self.assertIsNone(link.request({'op': 'sync', 'sessions': []}, timeout=1))
        self.assertLess(time.monotonic() - started, 3)

    def test_expired_live_session_is_closed_with_its_expiry_time(self):
        then = int(time.time()) - 1000
        with app.con() as c:
            c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at,answer) VALUES('s','admin',1,'ansehen',?,?,'v=0')",
                      (then, then))
        with app.con() as c:
            agent_server.live_expire(c)
            row = c.execute("SELECT ended_at,answer FROM live_sessions").fetchone()
        self.assertEqual((row['ended_at'], row['answer']), (then + agent_server.LIVE_LEASE, None))


    # Fernsteuerung

    CONTROL_OFFER = ('v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\na=group:BUNDLE 0 1\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=mid:0\r\n'
                     'm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\na=mid:1\r\n')

    def control(self, who, device=1):
        return self.call('/api/live-sessions', 'POST', {'device_id': device, 'offer': self.CONTROL_OFFER, 'mode': 'steuern'}, who)

    def rows(self):
        with app.con() as c:
            return {r['id']: r['ended_at'] for r in c.execute('SELECT id,ended_at FROM live_sessions')}

    def test_control_limits_and_replacement(self):
        self.add_devices(3)
        preview = self.create('a', 1, 'vorschau')
        first = self.create('a', 1, 'steuern')  # beendet die Vorschauen des Geräts
        self.assertIsNotNone(self.rows()[preview])
        self.assertRaisesRegex(ValueError, 'Fernsteuerung', self.create, 'b', 1, 'vorschau')
        self.assertRaisesRegex(ValueError, 'gesteuert', self.create, 'b', 1, 'steuern')  # nicht verdrängt
        watching = self.create('b', 1, 'ansehen')
        self.assertRaisesRegex(ValueError, 'bereits', self.create, 'c', 1, 'ansehen')  # zusammen höchstens 2
        with app.con() as c:
            self.assertEqual(sorted(agent_server.live_active(c, 1)), sorted([first, watching]))
        second = self.create('a', 2, 'ansehen')  # beendet die eigene Steuerung
        self.assertIsNotNone(self.rows()[first])
        self.create('c', 1, 'ansehen')
        self.assertRaisesRegex(ValueError, 'bereits', self.create, 'a', 1, 'steuern')
        self.assertIsNone(self.rows()[second])  # Ablehnung beendet nichts
        third = self.create('a', 3, 'steuern')  # beendet die eigene Einzelansicht
        self.assertIsNotNone(self.rows()[second])
        self.create('a', 3, 'steuern')
        self.assertIsNotNone(self.rows()[third])
        with app.con() as c:
            logged = [(r[0], json.loads(r[1])['mode']) for r in c.execute(
                "SELECT action,result FROM audit WHERE targets='[3]' ORDER BY id")]
        self.assertEqual(logged, [('live_start', 'steuern'), ('live_ende', 'steuern'), ('live_start', 'steuern')])

    def test_control_has_its_own_lease_and_maximum(self):
        now = int(time.time())
        ages = {'frisch': ('steuern', 15, 15), 'still': ('steuern', 25, 25), 'alt': ('steuern', 310, 1),
                'sehen': ('ansehen', 310, 25)}
        with app.con() as c:
            c.executemany("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at,answer) VALUES(?,'admin',1,?,?,?,'v=0')",
                          [(k, m, now - made, now - renewed) for k, (m, made, renewed) in ages.items()])
            self.assertEqual(sorted(agent_server.live_active(c, 1)), ['frisch', 'sehen'])
            self.assertEqual(agent_server.live_renew(c, 'still', 'admin'), 0)
            self.assertEqual(agent_server.live_renew(c, 'frisch', 'admin'), 1)
        rows = self.rows()
        self.assertEqual((rows['still'], rows['alt']), (now - 25 + 20, now - 310 + 300))
        self.assertEqual((rows['frisch'], rows['sehen']), (None, None))
        with app.con() as c:
            at = sorted(r[0] for r in c.execute("SELECT at FROM audit WHERE action='live_ende'"))
        self.assertEqual(at, sorted(agent_server.datetime.fromtimestamp(x, agent_server.timezone.utc).isoformat()
                                    for x in (now - 5, now - 10)))
        self.assertEqual([agent_server.renew_after(m) for m in ('steuern', 'ansehen', 'vorschau')], [5, 15, 15])

    def test_an_interrupted_lock_is_stored_and_logged_once(self):
        with app.con() as c:
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at) VALUES(1,'fp',0)")

        def beat(flag):
            status, answer = agent_server.heartbeat(app.con, 'fp', {'protocol': 1, 'version': 't', 'capabilities': [],
                                                                    'report': {'lock_interrupted': flag}})
            self.assertEqual(status, 200, answer)
            with app.con() as c:
                stored = json.loads(c.execute('SELECT report FROM agents WHERE device_id=1').fetchone()[0])
                logged = c.execute("SELECT COUNT(*) FROM audit WHERE action='sperre_unterbrochen'").fetchone()[0]
            return stored['lock_interrupted'], logged

        self.assertEqual([beat(x) for x in (False, True, True, 'ja', True)], [(False, 0), (True, 1), (True, 1), (False, 1), (True, 2)])

    def test_answered_control_ends_when_the_report_no_longer_lists_it(self):
        with app.con() as c:
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at) VALUES(1,'fp',0)")

        def report(streams, result=None):
            status, answer = agent_server.heartbeat(app.con, 'fp', {
                'protocol': 1, 'version': 't', 'capabilities': ['live', 'control'], 'streams': streams, 'result': result})
            self.assertEqual(status, 200, answer)
            return answer

        def answered(sid):
            return {'id': sid, 'ok': True, 'answer': 'v=0'}
        session = self.create('a', 1, 'steuern')
        report([])  # noch unbeantwortet: der Client konnte sie nicht melden
        self.assertIsNone(self.rows()[session])
        with app.con() as c:
            c.execute('UPDATE live_sessions SET created_at=created_at-15,renewed_at=renewed_at-15')
        self.assertEqual(report([session], answered(session))['live'], [session])  # Antwort und Strom in einer Meldung
        with app.con() as c:
            self.assertGreaterEqual(c.execute('SELECT renewed_at FROM live_sessions').fetchone()[0], int(time.time()) - 2)
        self.assertEqual(report([session])['live'], [session])
        watching = self.create('b', 1, 'ansehen')
        report([session], answered(watching))
        self.assertEqual(report([])['live'], [watching])  # Ansichten enden so nicht
        self.assertIsNotNone(self.rows()[session])
        # Antwort ohne laufenden Strom (etwa nach verlorener Verbindung): sofort beendet.
        lost = self.create('a', 1, 'steuern')
        report([], answered(lost))
        self.assertIsNotNone(self.rows()[lost])

    def test_control_ends_with_login_device_and_agent(self):
        self.add_devices(3)
        teacher = self.teacher()
        with app.con() as c:
            uid = c.execute("SELECT id FROM users WHERE username='lehrer'").fetchone()[0]

        def check(action, username='lehrer', device=1):
            session = self.create(username, device, 'steuern')
            self.assertEqual(action()[0], '200 OK')
            self.assertIsNotNone(self.rows().get(session, 'gelöscht'))
            with app.con() as c:
                last = c.execute("SELECT action,result FROM audit WHERE action LIKE 'live%' ORDER BY id DESC").fetchone()
            self.assertEqual((last[0], json.loads(last[1])['mode']), ('live_ende', 'steuern'))

        check(lambda: self.call('/api/logout', 'POST', {}, teacher))
        check(lambda: self.call(f'/api/users/{uid}', 'PUT', {'password': 'NeuesLehrerPasswort1'}, self.admin))
        own = self.login('lehrer', 'NeuesLehrerPasswort1')
        check(lambda: self.call('/api/me/password', 'POST', {'current_password': 'NeuesLehrerPasswort1',
                                                           'new_password': 'NochEinPasswort123'}, own))
        check(lambda: self.call(f'/api/users/{uid}', 'DELETE', {}, self.admin))
        check(lambda: self.call('/api/devices/2', 'PUT', {'name': 'PC-2', 'host': 'pc2', 'enabled': False}, self.admin), 'admin', 2)
        check(lambda: self.call('/api/devices/3', 'DELETE', {}, self.admin), 'admin', 3)
        self.enroll(self.token())
        check(lambda: self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin), 'admin')

    def test_control_through_the_agent_needs_the_opt_in_file_and_the_session_agent(self):
        running = self.live_setup()
        opt_in = self.base / 'remote-control'

        def able():
            return 'control' in self.agents()[0]['capabilities']
        for present, reported in ((False, True), (True, False)):
            self.reported = reported
            opt_in.touch() if present else opt_in.unlink(missing_ok=True)
            time.sleep(1.5)
            self.assertFalse(able(), (present, reported))
            self.assertEqual(self.control(self.admin)[0], '400 Bad Request')
            self.assertEqual(client.execute({'id': 'a', 'action': 'live-start', 'offer': 'v=0', 'mode': 'steuern'})['ok'], False)
        self.assertEqual(running, {})
        self.reported = True
        opt_in.touch()
        self.until(able)
        status, _, data = self.control(self.admin)
        self.assertEqual((status, data.get('answer'), data.get('renew_after')), ('201 Created', 'v=0 antwort', 5), data)
        session = data['id']
        self.assertEqual((self.modes[session], client.MODES), ('steuern', {session: 'steuern'}))
        time.sleep(2.5)  # mehrere Meldungen: die laufende Steuerung bleibt
        self.assertEqual((list(running), self.rows()[session]), ([session], None))
        running.clear()  # Sitzungs-Agent hat den Strom beendet
        self.until(lambda: self.rows()[session] is not None)
        session = self.control(self.admin)[2]['id']
        self.until(lambda: client.STREAMS == [session])
        opt_in.unlink()
        self.until(lambda: not running and self.rows()[session] is not None)
        self.assertFalse(able())
        viewing = self.start_live(self.admin)[2]['id']  # Ansehen braucht keine Freischaltung
        time.sleep(1.5)
        self.assertEqual((list(running), self.rows()[viewing]), ([viewing], None))

    def test_session_link_forgets_control_on_drop(self):
        short = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(short.cleanup)
        link = client.SessionLink(short.name + '/s')
        self.addCleanup(link.server.close)
        with patch.object(link, 'request', lambda message: {'streams': [], 'control': True}):
            link.sync([])
        self.assertTrue(link.control)
        link.drop()
        self.assertFalse(link.control)
        for answer in (None, {'streams': []}, {'streams': [], 'control': 1}):
            link.control = True
            with patch.object(link, 'request', lambda message: answer):
                link.sync([])
            self.assertFalse(link.control, answer)

    def test_session_agent_drops_unresolvable_mdns_candidates(self):
        session = SourceFileLoader('slmc_session_sdp', str(ROOT / 'client/schullinux-session-agent')).load_module()
        keep = 'v=0\r\nm=video 9 x 96\r\na=candidate:2 1 udp 1 10.1.1.5 5000 typ host\r\n'
        offer = keep + 'a=candidate:1 1 udp 2 76ead0bc-d656.local 62620 typ host\r\na=end-of-candidates\r\n'
        self.assertEqual(session.without_mdns(offer), keep)


if __name__ == '__main__':
    unittest.main()
