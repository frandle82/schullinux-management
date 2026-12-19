"""Gemeinsame Hilfen für die API-Tests der Abschluss-, Bibliotheks- und Speicherfunktionen (0.17.0)."""
import io, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ.setdefault('SCHULLINUX_INITIAL_PASSWORD', 'SicheresTestpasswort!')
import app


class ApiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.init_db()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = patch.object(app, 'DATA', Path(self.dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        (app.DATA / 'uploads').mkdir()
        (app.DATA / 'collections').mkdir()
        app.SESSIONS.clear()

    def call(self, path, method='GET', data=None, headers=None, raw=None, env_extra=None):
        headers = headers or {}
        body = raw if raw is not None else json.dumps(data or {}).encode()
        path, _, query = path.partition('?')
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_LENGTH': str(len(body)), 'wsgi.input': io.BytesIO(body),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', ''), **(env_extra or {})}
        if 'Content-Range' in headers:
            env['HTTP_CONTENT_RANGE'] = headers['Content-Range']
        result = []
        response = app.application(env, lambda s, h: result.extend([s, h]))
        out = b''.join(response)
        if hasattr(response, 'close'):
            response.close()
        try:
            payload = json.loads(out)
        except ValueError:
            payload = out
        return result[0], dict(result[1]), payload

    def login(self, user='admin', password='SicheresTestpasswort!'):
        status, headers, payload = self.call('/api/login', 'POST', {'username': user, 'password': password})
        self.assertEqual(status, '200 OK')
        return {'Cookie': headers['Set-Cookie'], 'X-CSRF-Token': payload['csrf']}

    def teacher(self, name):
        with app.con() as c:
            c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,'lehrkraft',?)", (name, app.password_hash('LehrerPasswort123!'), app.now()))
        return self.login(name, 'LehrerPasswort123!')

    def device(self, did, name=None):
        with app.con() as c:
            c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (did, name or f'PC-{did}', f'pc{did}'))
        return {'id': did, 'name': name or f'PC-{did}', 'host': f'pc{did}'}
