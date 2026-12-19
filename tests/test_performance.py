#!/usr/bin/env python3
"""Leistungsoptimierungen 0.15.0 (docs/PERFORMANCE_OPTIMIZATION.md): WAL und Sicherung, Wecker je Gerät, getaktetes Aufräumen,
Schreibvermeidung bei Lebenszeichen, Übertragungsplätze, interne Weiterleitung. Funktionsgleichheit zu 0.14.x ist Ziel jedes Tests."""
import io, json, os, shutil, sqlite3, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server
import app

CAPS = ['heartbeat', 'screen-lock', 'input-lock', 'message', 'launch', 'open-url', 'user-info', 'logout', 'reboot', 'shutdown']
REPORT = {'user': 'schueler', 'graphical': True, 'hostname': 'pc1', 'screen_lock': False, 'input_lock': False, 'apps': []}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        cfg = self.base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['127.0.0.1']}))
        for patcher in (patch.object(app, 'DATA', self.base), patch.object(app, 'DB', self.base / 'db.sqlite'), patch.object(agent_server, 'CFG', cfg)):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.ACTION_RATE.clear()
        agent_server.SWEEP_LAST[0] = None
        app.init_db()
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'PC-1','pc1',1),(2,'PC-2','pc2',1)")
            for device in (1, 2):
                c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                          (device, f'fp{device}', 1, int(time.time()), '0.6.0', json.dumps(CAPS)))
        self.admin = self.login('admin', 'SicheresTestpasswort!')

    def call(self, path, method='GET', data=None, headers={}, extra=None):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', ''), **(extra or {})}
        out = b''.join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
        return result[0], result[1], out

    def login(self, user, password):
        _, headers, out = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': headers['Set-Cookie'], 'X-CSRF-Token': json.loads(out)['csrf']}

    def beat(self, device, wait=0, **extra):
        data = {'protocol': 1, 'version': '0.6.0', 'capabilities': CAPS, 'wait': wait, 'report': REPORT, **extra}
        return agent_server.heartbeat(app.con, f'fp{device}', data)


class DatabaseTest(Base):
    def test_wal_is_enabled_and_survives_reconnects(self):
        with app.con() as c:
            self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            self.assertEqual(c.execute('PRAGMA synchronous').fetchone()[0], 2)  # FULL: eine bestätigte Zustellung überlebt einen Stromausfall
            self.assertEqual(c.execute('PRAGMA foreign_keys').fetchone()[0], 1)

    def test_a_copy_with_wal_file_keeps_every_committed_row(self):
        """Rollback-Pfad von update.sh: cp -a des Datenverzeichnisses kopiert Datenbank, -wal und -shm gemeinsam."""
        writer = sqlite3.connect(app.DB)
        writer.execute("INSERT INTO rooms(name,created_at) VALUES('Raum WAL','x')")
        writer.commit()  # bleibt im -wal, solange kein Checkpoint lief
        self.assertTrue((Path(str(app.DB) + '-wal')).exists())
        copy = self.base / 'sicherung'
        shutil.copytree(self.base, copy, ignore=shutil.ignore_patterns('sicherung'))
        writer.close()
        with sqlite3.connect(copy / 'db.sqlite') as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM rooms WHERE name='Raum WAL'").fetchone()[0], 1)
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_an_old_style_connection_without_pragmas_reads_a_wal_database(self):
        with app.con() as c:
            c.execute("INSERT INTO rooms(name,created_at) VALUES('Altzugriff','x')")
        with sqlite3.connect(app.DB) as old:  # 0.14-Code öffnet ohne jede PRAGMA-Anweisung
            self.assertEqual(old.execute("SELECT COUNT(*) FROM rooms WHERE name='Altzugriff'").fetchone()[0], 1)

    def test_readers_are_not_blocked_by_a_running_writer(self):
        writer = sqlite3.connect(app.DB, timeout=1)
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("INSERT INTO rooms(name,created_at) VALUES('offen','x')")
        started = time.monotonic()
        with app.con() as reader:
            reader.execute('SELECT COUNT(*) FROM devices').fetchone()
        self.assertLess(time.monotonic() - started, 0.5)
        writer.rollback()
        writer.close()


class HeartbeatTest(Base):
    def stored(self):
        with app.con() as c:
            return dict(c.execute('SELECT * FROM agents WHERE device_id=1').fetchone())

    def test_unchanged_report_only_refreshes_the_sign_of_life(self):
        self.beat(1)
        with app.con() as c:
            c.execute("UPDATE agents SET last_seen_at=1 WHERE device_id=1")
        before = self.stored()
        statements = []
        original = app.con

        def traced():
            conn = original()
            conn.set_trace_callback(lambda s: statements.append(s))
            return conn
        with patch.object(app, 'con', traced):
            agent_server.heartbeat(app.con, 'fp1', {'protocol': 1, 'version': '0.6.0', 'capabilities': CAPS, 'wait': 0, 'report': REPORT})
        updates = [s for s in statements if s.startswith('UPDATE agents SET')]
        self.assertEqual(len(updates), 1)
        self.assertNotIn('capabilities', updates[0])
        self.assertGreater(self.stored()['last_seen_at'], before['last_seen_at'])
        self.assertEqual(self.stored()['report'], before['report'])

    def test_a_changed_report_or_version_is_stored(self):
        self.beat(1)
        changed = dict(REPORT, user='anderer')
        agent_server.heartbeat(app.con, 'fp1', {'protocol': 1, 'version': '0.7.0', 'capabilities': CAPS[:3], 'wait': 0, 'report': changed})
        row = self.stored()
        self.assertEqual(row['version'], '0.7.0')
        self.assertEqual(json.loads(row['capabilities']), CAPS[:3])
        self.assertEqual(json.loads(row['report'])['user'], 'anderer')

    def test_sweep_runs_at_most_every_interval_from_heartbeats(self):
        calls = []
        with patch.object(agent_server, 'sweep', lambda c: calls.append(1)):
            with app.con() as c:
                agent_server.sweep_due(c)
                agent_server.sweep_due(c)
                self.assertEqual(len(calls), 1)
                agent_server.SWEEP_LAST[0] -= agent_server.SWEEP_EVERY + 1
                agent_server.sweep_due(c)
        self.assertEqual(len(calls), 2)

    def test_expired_jobs_are_still_closed_by_the_next_due_sweep(self):
        now = int(time.time())
        with app.con() as c:
            c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,requested_by,created_at,expires_at,status) VALUES('alt','b',2,'message','x',?,?,'pending')", (now - 500, now - 1))
        self.beat(1)
        with app.con() as c:
            self.assertEqual(c.execute("SELECT status FROM agent_jobs WHERE id='alt'").fetchone()[0], 'expired')


class WakeLatencyTest(Base):
    def test_an_open_long_poll_is_answered_immediately_after_a_job_for_this_device(self):
        answers = {}

        def poll(device):
            started = time.monotonic()
            answers[device] = (self.beat(device, wait=20), time.monotonic() - started)
        threads = [threading.Thread(target=poll, args=(d,)) for d in (1, 2)]
        for t in threads:
            t.start()
        time.sleep(0.5)  # beide Meldungen warten
        with app.con() as c:
            c.execute("BEGIN IMMEDIATE")
            agent_server.create_job(c, 'admin', 'batch', 1, 'message', {'text': 'Hallo', 'seconds': 10})
        agent_server.notify([1])
        threads[0].join(5)
        self.assertFalse(threads[0].is_alive())
        (status, answer), seconds = answers[1]
        self.assertEqual(status, 200)
        self.assertEqual(answer['commands'][0]['action'], 'message')
        self.assertLess(seconds, 2.0)
        self.assertTrue(threads[1].is_alive(), 'Gerät 2 hat keinen Auftrag und wird nicht geweckt')
        agent_server.notify([2])  # nur zum Aufräumen: die Meldung endet erst mit Auftrag, Fristablauf oder Weckruf
        with app.con() as c:
            c.execute("UPDATE agents SET status='revoked' WHERE device_id=2")
        agent_server.notify([2])
        threads[1].join(8)
        self.assertFalse(threads[1].is_alive())

    def test_a_missed_wakeup_is_caught_by_the_fallback_poll(self):
        with patch.object(agent_server, 'POLL_FALLBACK', 0.3):
            result = {}
            thread = threading.Thread(target=lambda: result.update(r=self.beat(1, wait=10)))
            thread.start()
            time.sleep(0.4)
            with app.con() as c:
                c.execute("BEGIN IMMEDIATE")
                agent_server.create_job(c, 'admin', 'batch', 1, 'message', {'text': 'ohne Weckruf', 'seconds': 10})
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result['r'][1]['commands'][0]['action'], 'message')

    def test_result_reports_wake_waiting_teachers_but_not_other_devices(self):
        other = agent_server.wake_event(2)
        other.clear()
        self.beat(1, result={'id': 'unbekannt', 'ok': True})
        self.assertFalse(other.is_set())


class TransferTest(Base):
    def test_lanes_are_limited_and_released(self):
        held = []
        for _ in range(app.TRANSFER_LANES - 1):
            lane = app.transfer_lane('upload')
            lane.__enter__()
            held.append(lane)
        with self.assertRaises(app.Busy):
            with app.transfer_lane('upload'):
                pass
        held.pop().__exit__(None, None, None)
        with app.transfer_lane('upload'):
            pass
        for lane in held:
            lane.__exit__(None, None, None)

    def test_upload_answers_429_when_all_lanes_are_busy_but_other_actions_work(self):
        with patch.dict(app.transfers._USED, {'normal': 3, 'exam': 1}):
            status, headers, out = self.call('/api/files/upload', 'POST', None, self.admin, {'CONTENT_LENGTH': '3', 'wsgi.input': io.BytesIO(b'abc'), 'HTTP_X_FILENAME': 'a.txt'})
            self.assertTrue(status.startswith('429'))
            self.assertEqual(headers['Retry-After'], '5')
            self.assertIn('Dateiübertragungen', json.loads(out)['error'])
            self.assertEqual(self.call('/api/health')[0], '200 OK')
        status, _, out = self.call('/api/files/upload', 'POST', None, self.admin, {'CONTENT_LENGTH': '3', 'wsgi.input': io.BytesIO(b'abc'), 'HTTP_X_FILENAME': 'a.txt'})
        self.assertEqual(status, '201 Created')

    def test_an_interrupted_upload_leaves_no_partial_file(self):
        status, _, _ = self.call('/api/files/upload', 'POST', None, self.admin, {'CONTENT_LENGTH': '10', 'wsgi.input': io.BytesIO(b'abc'), 'HTTP_X_FILENAME': 'b.txt'})
        self.assertTrue(status.startswith('400'))
        self.assertEqual(list((self.base / 'uploads').iterdir()), [])

    def archive(self):
        directory = self.base / 'collections'
        directory.mkdir(exist_ok=True)
        job = 'a' * 32
        (directory / f'{job}.zip').write_bytes(b'PK-test')
        with app.con() as c:
            c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)", (job, 'x', 'admin', 'collect', 'abgaben.zip', 'completed', '[]'))
        return f'/api/files/collections/{job}.zip', job

    def test_download_is_served_by_python_by_default_even_if_a_client_sends_the_old_header(self):
        path, _ = self.archive()
        for extra in ({}, {'HTTP_X_SCHULLINUX_ACCEL': '1'}):  # ein Client kann den Schalter nicht fälschen
            status, headers, out = self.call(path, 'GET', None, self.admin, extra)
            self.assertEqual(status, '200 OK')
            self.assertEqual(out, b'PK-test')
            self.assertNotIn('X-Accel-Redirect', headers)

    def test_download_hands_over_to_nginx_only_when_the_service_is_configured_and_after_authorisation(self):
        path, job = self.archive()
        with patch.dict(os.environ, {'SCHULLINUX_NGINX_ACCEL': '1'}):
            status, headers, out = self.call(path, 'GET', None, self.admin)
            self.assertEqual(status, '200 OK')
            self.assertEqual(headers['X-Accel-Redirect'], f'/_protected/collections/{job}.zip')
            self.assertEqual(out, b'')
            self.assertIn('attachment', headers['Content-Disposition'])
            # Berechtigung wird vorher geprüft: ohne Anmeldung keine Weiterleitung, fremde Lehrkraft ebenso.
            status, headers, _ = self.call(path, 'GET', None, {})
            self.assertTrue(status.startswith('403'))
            self.assertNotIn('X-Accel-Redirect', headers)
            self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
            teacher = self.login('lehrer', 'LehrerPasswort123')
            status, headers, _ = self.call(path, 'GET', None, teacher)
            self.assertTrue(status.startswith('404'))
            self.assertNotIn('X-Accel-Redirect', headers)

    def test_a_waiting_lane_gets_a_slot_once_one_is_released(self):
        """Prüfungsende: Einsammeln wartet auf einen Übertragungsplatz, statt mit 429 verloren zu gehen."""
        held = []
        for _ in range(app.TRANSFER_LANES - 1):
            lane = app.transfer_lane('upload')
            lane.__enter__()
            held.append(lane)
        threading.Timer(0.3, lambda: held.pop().__exit__(None, None, None)).start()
        started = time.monotonic()
        with app.transfer_lane('zip', wait=5):
            self.assertGreater(time.monotonic() - started, 0.2)
        held.append(app.transfer_lane('upload'))
        held[-1].__enter__()
        with self.assertRaises(app.Busy):
            with app.transfer_lane('zip', wait=0.2):
                pass
        for lane in held:
            lane.__exit__(None, None, None)

    def test_exam_end_waits_for_a_lane_but_other_requests_do_not(self):
        # Anpassung 0.17.0: der Prüfungsabschluss ist ein P0-Auftrag (kind exam_collect) statt eines synchronen Platzes mit LANE_WAIT.
        with patch.object(app, 'collect_from_device', lambda d, t: ([], [], [])), \
                patch.object(app, 'gather_manifests', lambda devices, work, ctx: {x['id']: (None, 'fehlt', []) for x in devices}), \
                patch.object(app, 'selected_devices', lambda ids: [{'id': 1, 'name': 'A', 'host': 'a'}]), \
                patch.object(app, 'device_action', lambda *a, **k: []), patch.object(app.exams_close, 'SLEEP', lambda s: time.sleep(0.02)):
            with app.con() as c:
                c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(1,'A','a',1)")
                c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices) VALUES('e1','T','admin','running',1,2,'[1]')")
                row = c.execute("SELECT * FROM exams WHERE id='e1'").fetchone()
            app.finish_exam({'username': 'admin'}, {'collect': True}, row)
        with app.con() as c:
            job = c.execute("SELECT kind,priority FROM transfer_jobs WHERE exam_closure_id IS NOT NULL ORDER BY created_at DESC LIMIT 1").fetchone()
        self.assertEqual((job['kind'], job['priority']), ('exam_collect', 0))
        self.assertEqual(getattr(app.LANE_WAIT, 'seconds', 0), 0, 'die Wartezeit gilt nur für den Prüfungsabschluss')
        held = [app.transfer_lane('upload') for _ in range(app.TRANSFER_LANES - 1)]
        for lane in held:
            lane.__enter__()
        with self.assertRaises(app.Busy):  # gewöhnliche Anfrage: sofort abgewiesen
            with app.transfer_lane('upload'):
                pass
        for lane in held:
            lane.__exit__(None, None, None)


if __name__ == '__main__':
    unittest.main()
