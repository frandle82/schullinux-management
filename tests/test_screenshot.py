#!/usr/bin/env python3
"""Bilder über den Agenten (ohne Veyon): Upload-Prüfung, Sammeln, ZIP mit Ergebnis.json, Fehler, Zeitüberschreitung, Agent-Seite."""
import base64, io, json, os, tempfile, threading, time, unittest, zipfile
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server, app

ROOT = Path(__file__).resolve().parents[1]
client = SourceFileLoader('slmc_agent_shot', str(ROOT / 'client/schullinux-agent')).load_module()
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 64
JPEG = b'\xff\xd8\xff' + b'0' * 64
CAPS = ['heartbeat', 'screenshot', 'live']


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['127.0.0.1']}))
        for p in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'), patch.object(agent_server, 'CFG', cfg)):
            p.start(); self.addCleanup(p.stop)
        agent_server.SHOTS.clear()
        app.ACTION_RATE.clear()
        app.init_db()
        with app.con() as c:
            for n in (1, 2, 3):
                c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (n, f'PC-{n}', f'pc{n}'))
                c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                          (n, f'fp{n}', 1, int(time.time()), '0.7.0', json.dumps(CAPS if n < 3 else ['heartbeat'])))
        self.admin = self.login()

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        path, _, query = path.partition('?')
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(b''.join([x]) for x in app.application(env, lambda s, h: result.extend([s, dict(h)])))
        return result[0], result[1], out

    def login(self):
        _, h, d = self.call('/api/login', 'POST', {'username': 'admin', 'password': 'SicheresTestpasswort!'})
        return {'Cookie': h['Set-Cookie'], 'X-CSRF-Token': json.loads(d)['csrf']}

    def job(self, device, status='delivered', action='screenshot'):
        with app.con() as c:
            c.execute('BEGIN IMMEDIATE')
            job = agent_server.create_job(c, 'admin', 'b', device, action, {'width': 1280, 'format': 'png'}) if action == 'screenshot' \
                else agent_server.create_job(c, 'admin', 'b', device, action, {})
            c.execute('UPDATE agent_jobs SET status=? WHERE id=?', (status, job))
        return job

    def test_upload_checks(self):
        job = self.job(1)
        store = lambda j, raw, ct='image/png', fp='fp1': agent_server.store_shot(app.con, fp, j, raw, ct)
        self.assertFalse(store(job, PNG, fp='fp2'))                      # fremdes Gerät
        self.assertFalse(store(job, JPEG))                               # Dateikopf passt nicht zum Typ
        self.assertFalse(store(job, b'<html>', 'image/png'))
        self.assertFalse(store(job, PNG, 'text/html'))
        self.assertFalse(store(job, PNG + b'0' * agent_server.SHOT_MAX))  # zu groß
        self.assertFalse(store('0' * 32, PNG))                           # unbekannter Auftrag
        self.assertFalse(store(self.job(1, action='screen-unlock'), PNG))  # kein Bildauftrag
        self.assertFalse(store(self.job(2, status='success'), PNG, fp='fp2'))  # Auftrag nicht mehr offen
        self.assertTrue(store(job, PNG))
        self.assertEqual(agent_server.take_shot(job)[1:3], (PNG, 'png'))
        self.assertIsNone(agent_server.take_shot(job))

    def test_store_is_bounded_and_expires(self):
        for n in range(agent_server.SHOT_KEEP + 8):
            agent_server.SHOTS[f'{n:032x}'] = (1, b'x', 'png', time.monotonic())
        job = self.job(1)
        self.assertTrue(agent_server.store_shot(app.con, 'fp1', job, PNG, 'image/png'))
        self.assertLessEqual(len(agent_server.SHOTS), agent_server.SHOT_KEEP)
        agent_server.SHOTS['f' * 32] = (1, b'x', 'png', time.monotonic() - agent_server.SHOT_TTL - 1)
        self.assertTrue(agent_server.store_shot(app.con, 'fp1', self.job(1), PNG, 'image/png'))
        self.assertNotIn('f' * 32, agent_server.SHOTS)

    def answer_jobs(self, outcome):
        """Spielt den Agenten: nimmt die offenen Bildaufträge entgegen und liefert Bild oder Fehler."""
        def run():
            for _ in range(80):
                with app.con() as c:
                    rows = c.execute("SELECT id,device_id FROM agent_jobs WHERE action='screenshot' AND status='pending'").fetchall()
                    for r in rows:
                        c.execute("UPDATE agent_jobs SET status='delivered' WHERE id=?", (r['id'],))
                for r in rows:
                    outcome(r['id'], r['device_id'])
                if rows:
                    return
                time.sleep(0.05)
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)

    def test_agent_images_collects_images_and_reports_per_device_errors(self):
        def outcome(job, device):
            if device == 1:
                agent_server.store_shot(app.con, 'fp1', job, PNG, 'image/png')
            else:
                with app.con() as c:
                    c.execute("UPDATE agent_jobs SET status='failed',error='Keine Schülersitzung angemeldet' WHERE id=?", (job,))
        self.answer_jobs(outcome)
        devices = [{'id': n, 'name': f'PC-{n}', 'host': f'pc{n}'} for n in (1, 2, 3)]
        images, mode, able = app.agent_images({'username': 'admin'}, devices, 1280, 'png', timeout=5)
        self.assertEqual(images[1], (PNG, 'png'))
        self.assertEqual(images[2], 'Keine Schülersitzung angemeldet')
        self.assertNotIn(3, images)       # ohne Fähigkeit: kein Auftrag, Rückfall regelt der Aufrufer
        self.assertEqual(able, {1, 2})

    def test_timeout_cancels_the_job_and_says_so(self):
        images, _, _ = app.agent_images({'username': 'admin'}, [{'id': 1, 'name': 'PC-1', 'host': 'pc1'}], 1280, 'png', timeout=0.3)
        self.assertIn('Zeitüberschreitung', images[1])
        with app.con() as c:
            self.assertEqual(c.execute("SELECT status FROM agent_jobs WHERE action='screenshot'").fetchone()[0], 'cancelled')

    def test_zip_in_agent_only_mode_never_touches_veyon(self):
        with app.con() as c:
            agent_server.set_setting(c, 'control_mode', 'agent-only', 'admin')
        self.answer_jobs(lambda job, device: agent_server.store_shot(app.con, f'fp{device}', job, PNG, 'image/png'))
        with patch.object(app, 'veyon_read', side_effect=AssertionError('Veyon wurde benutzt')), patch.object(app, 'veyon', side_effect=AssertionError('Veyon')):
            status, _, raw = self.call('/api/screenshots', 'POST', {'device_ids': [1, 2, 3]}, self.admin)
        self.assertEqual(status, '200 OK')
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            result = json.loads(z.read('Ergebnis.json'))
            images = [n for n in z.namelist() if n.endswith('.png')]
        self.assertEqual(len(images), 2)
        self.assertEqual([e['id'] for e in result['errors']], [3])
        self.assertIn('nicht verbunden', result['errors'][0]['error'])

    def test_single_image_via_agent(self):
        with app.con() as c:
            agent_server.set_setting(c, 'control_mode', 'agent-only', 'admin')
        self.answer_jobs(lambda job, device: agent_server.store_shot(app.con, 'fp1', job, JPEG, 'image/jpeg'))
        with patch.object(app, 'veyon_read', side_effect=AssertionError('Veyon')):
            status, headers, raw = self.call('/api/devices/1/screen?size=preview', 'GET', None, self.admin)
        self.assertEqual((status, headers['Content-Type'], raw), ('200 OK', 'image/jpeg', JPEG))
        self.assertEqual(self.call('/api/devices/3/screen', 'GET', None, self.admin)[0], '502 Bad Gateway')


class AgentTest(unittest.TestCase):
    def setUp(self):
        class Link:
            def __init__(self):
                self.caps, self.sent = ['screenshot'], []
                self.reply = {'ok': True, 'executed': True, 'format': 'png', 'image': base64.b64encode(PNG).decode()}

            def connected(self): return True
            def request(self, message, timeout=8, limit=65536):
                self.sent.append((message, timeout, limit))
                return self.reply
        self.link = Link()
        self.uploads = []
        for p in (patch.object(client, 'LINK', self.link), patch.object(client, 'upload', lambda path, raw, ct: self.uploads.append((path, raw, ct)) or True)):
            p.start(); self.addCleanup(p.stop)

    def run_job(self, **params):
        command = {'id': 'a' * 32, 'action': 'screenshot', 'ttl': 30, 'params': {'width': 1280, 'format': 'png', **params}}
        client.SEEN.clear() if hasattr(client.SEEN, 'clear') else None
        return client.job(command, time.monotonic())

    def test_valid_image_is_uploaded_with_the_job_id(self):
        result = self.run_job()
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.uploads, [('/v1/screenshot/' + 'a' * 32, PNG, 'image/png')])
        self.assertEqual(self.link.sent[0][0]['op'], 'screenshot')
        self.assertEqual(result['data'], {'bytes': len(PNG)})

    def test_parameters_are_checked(self):
        for params in ({'width': 100}, {'width': 5000}, {'width': '1280'}, {'format': 'gif'}, {'width': True}):
            result = self.run_job(**params)
            self.assertFalse(result['ok'], params)
            self.assertEqual(result['code'], 'invalid', params)
        self.assertEqual(self.link.sent, [])

    def test_the_session_agent_is_not_trusted(self):
        bad = ({'image': base64.b64encode(b'GIF89a').decode()}, {'image': '!!!'}, {'image': ''}, {'format': 'jpeg'},
               {'image': base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * client.IMAGE_MAX).decode()})
        for change in bad:
            self.link.reply = {'ok': True, 'executed': True, 'format': 'png', 'image': base64.b64encode(PNG).decode(), **change}
            client.REMEMBERED = None
            result = client.job({'id': os.urandom(16).hex(), 'action': 'screenshot', 'ttl': 30, 'params': {'width': 1280, 'format': 'png'}}, time.monotonic())
            self.assertFalse(result['ok'], change)
        self.assertEqual(self.uploads, [])

    def test_failed_upload_is_an_error(self):
        with patch.object(client, 'upload', side_effect=OSError('x')):
            self.assertFalse(self.run_job()['ok'])

    def test_without_the_capability_nothing_is_sent(self):
        self.link.caps = []
        result = self.run_job()
        self.assertEqual((result['ok'], result['code']), (False, 'unsupported'))
        self.assertEqual(self.link.sent, [])


if __name__ == '__main__':
    unittest.main()
