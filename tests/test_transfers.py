#!/usr/bin/env python3
"""Übertragungswarteschlange (0.17.0): Planer, Zustände, Neustart, HTTP-Vertrag. Keine echte SFTP-Verbindung."""
import hashlib, inspect, io, json, os, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ.setdefault('SCHULLINUX_INITIAL_PASSWORD', 'SicheresTestpasswort!')
import storage, transfers


def until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class QueueTest(unittest.TestCase):
    def setUp(self):
        # Ausnahmen in Hintergrundfäden lassen einen Test sonst nicht scheitern (R17-001)
        self.thread_errors = []
        self.addCleanup(setattr, threading, "excepthook", threading.excepthook)
        threading.excepthook = self.thread_errors.append
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "q.sqlite"

        def con():
            c = sqlite3.connect(self.db, timeout=10)
            c.row_factory = sqlite3.Row
            return c
        self.con = con
        c = con()
        c.execute("CREATE TABLE users(id INTEGER PRIMARY KEY)")
        c.execute("CREATE TABLE devices(id INTEGER PRIMARY KEY)")
        for i in range(1, 8):
            c.execute("INSERT INTO devices(id) VALUES(?)", (i,))
        storage.migrate(c)
        c.commit()
        c.close()
        self.gate = threading.Event()
        self.started = []
        self.addCleanup(self.stop_workers)  # läuft vor dem Löschen des Verzeichnisses
        for k in ("normal", "exam"):
            transfers._USED[k] = 0
        transfers._JOBS_RUNNING[0] = 0
        transfers.EXECUTORS.clear()
        transfers.configure(con=con, data=self.tmp.name, executors={k: self.blocking for k in ("distribute", "collect", "exam_collect", "zip")},
                            queue_max=20, per_user_max=5)
        self.alice, self.bob = {"id": 1, "username": "alice"}, {"id": 2, "username": "bob"}

    def stop_workers(self):
        """Erst freigeben, dann alle Ausführer abwarten. Nicht wait_idle: Ein Faden trägt sich vor seinem letzten pump() aus."""
        self.gate.set()
        end = time.monotonic() + 10
        while time.monotonic() < end:
            workers = [t for t in threading.enumerate() if t.name == "sl-uebertragung"]
            if not workers:
                break
            workers[0].join(0.05)
        self.assertEqual(workers, [], "Ausführer läuft noch")
        self.assertEqual([f"{e.exc_type.__name__}: {e.exc_value}" for e in self.thread_errors], [], "Ausnahme im Ausführer")

    def blocking(self, job, items, ctl):
        self.started.append(job["id"])
        self.gate.wait(5)
        for i in items:
            if ctl.cancelled():
                return
            ctl.start_item(i["seq"])
            ctl.finish_item(i["seq"], "ok", 10, 10, "ab", "size+sha256")

    def items(self, n=2):
        return [{"device_id": d, "device_name": f"PC{d}", "file_name": "a.txt", "source_ref": "x"} for d in range(1, n + 1)]

    def job(self, c, job_id):
        return c.execute("SELECT * FROM transfer_jobs WHERE id=?", (job_id,)).fetchone()

    def submit(self, kind="distribute", owner=None, **kw):
        c = self.con()
        try:
            return transfers.submit(c, owner or self.alice, kind, self.items(), **kw)
        finally:
            c.close()

    def state(self, job_id):
        c = self.con()
        try:
            return self.job(c, job_id)["state"]
        finally:
            c.close()

    def test_submit_returns_immediately_and_runs_in_background(self):
        t0 = time.monotonic()
        job = self.submit()
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertTrue(until(lambda: job in self.started))
        self.assertEqual(self.state(job), "running")
        self.gate.set()
        self.assertTrue(until(lambda: self.state(job) == "done"))
        c = self.con()
        view = transfers.get(c, job, 1)
        self.assertEqual((view["items_done"], view["items_total"], view["bytes_done"], view["finished"]), (2, 2, 20, True))
        self.assertEqual([r["state"] for r in view["results"]], ["ok", "ok"])

    def test_priority_order_and_exam_reserved_lane(self):
        jobs = [self.submit(owner={"id": i, "username": f"u{i}"}) for i in (1, 2, 3, 4)]  # 2 Aufträge gleichzeitig (C17-003), der dritte normale Platz bleibt Abschnitten
        self.assertTrue(until(lambda: len(self.started) == 2))
        self.assertEqual([self.state(j) for j in jobs[2:]], ["queued", "queued"])
        exam = self.submit("exam_collect")  # Abschluss nutzt den reservierten Platz, ohne dass ein laufender Auftrag abgebrochen wird
        self.assertTrue(until(lambda: exam in self.started))
        self.assertEqual([self.state(j) for j in jobs[:2]], ["running"] * 2)
        self.assertEqual([self.state(j) for j in jobs[2:]], ["queued", "queued"])
        self.gate.set()
        self.assertTrue(until(lambda: self.state(jobs[3]) == "done"))

    def test_long_jobs_leave_one_normal_lane_for_synchronous_chunks(self):
        """C17-003: Verteilungen belegen höchstens zwei normale Plätze; ein Upload-Abschnitt bekommt den dritten sofort, ohne auf einen Auftrag zu warten."""
        jobs = [self.submit(owner={"id": i, "username": f"u{i}"}) for i in (1, 2, 3)]
        self.assertTrue(until(lambda: len(self.started) == 2))
        self.assertEqual(transfers.active(), 2)
        chunk = transfers.acquire(False, 0)  # ohne Warten: ein Platz ist frei
        self.assertEqual(transfers.active(), 3)
        with self.assertRaises(transfers.Busy):
            transfers.acquire(False, 0)  # normale höchstens 3
        transfers.pump()
        self.assertEqual(self.state(jobs[2]), "queued")  # der Abschnittsplatz ist nie ein Auftragsplatz
        transfers.release(chunk)
        transfers.pump()
        self.assertEqual(self.state(jobs[2]), "queued")  # Aufträge belegen auch danach nur zwei Plätze
        self.gate.set()
        self.assertTrue(until(lambda: self.state(jobs[2]) == "done"))

    def test_job_lane_limit_follows_configuration(self):
        self.assertEqual([transfers.job_lanes(n, 1) for n in (2, 3, 4, 8)], [1, 1, 2, 6])

    def test_waiting_exam_beats_waiting_normal_and_no_new_normal_starts(self):
        for k, v in (("normal", 3), ("exam", 1)):
            transfers._USED[k] = v  # alle vier Plätze belegt
        normal = self.submit(priority=1, kind="collect")
        exam = self.submit("exam_collect")
        transfers._USED.update(exam=0)
        transfers.pump()
        self.assertTrue(until(lambda: exam in self.started))
        self.assertEqual(self.state(normal), "queued")  # solange ein Abschluss wartet bzw. der Platz nur ihm gehört
        transfers._USED["normal"] = 0
        self.gate.set()

    def test_exam_waits_at_most_120s_then_fails_without_lane(self):
        transfers._USED.update(normal=3, exam=1)
        exam = self.submit("exam_collect", now=1000)
        c = self.con()
        self.assertEqual(transfers.expire_queue(c, now=1000 + 119), 0)
        self.assertEqual(transfers.expire_queue(c, now=1000 + 120), 1)
        row = self.job(c, exam)
        self.assertEqual((row["state"], row["error_code"]), ("failed", "no_lane"))
        transfers._USED.update(normal=0, exam=0)

    def test_queue_limits_429_and_expiry(self):
        transfers._USED.update(normal=3, exam=1)  # nichts startet
        c = self.con()
        for _ in range(5):
            transfers.submit(c, self.alice, "distribute", self.items(1), pump_now=False)
        with self.assertRaises(transfers.Busy) as ctx:
            transfers.submit(c, self.alice, "distribute", self.items(1), pump_now=False)
        self.assertEqual(ctx.exception.status, 429)
        transfers.submit(c, self.bob, "distribute", self.items(1), pump_now=False)  # anderer Benutzer unabhängig
        transfers.configure(queue_max=6)
        with self.assertRaises(transfers.Busy):
            transfers.submit(c, {"id": 9, "username": "x"}, "distribute", self.items(1), pump_now=False)
        self.assertEqual(transfers.expire_queue(c, now=storage.now_s() + transfers.QUEUE_TTL + 1), 6)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM transfer_jobs WHERE state='expired'").fetchone()[0], 6)
        transfers._USED.update(normal=0, exam=0)

    def test_cancel_queued_immediately_and_running_cooperatively(self):
        transfers._USED.update(normal=3, exam=1)
        queued = self.submit()
        c = self.con()
        self.assertEqual(transfers.cancel(c, queued, 1), "cancelled")
        self.assertEqual(transfers.cancel(c, queued, 1), "cancelled")  # idempotent
        self.assertEqual(c.execute("SELECT state FROM transfer_job_items WHERE job_id=?", (queued,)).fetchone()[0], "cancelled")
        transfers._USED.update(normal=0, exam=0)
        job = self.submit()
        self.assertTrue(until(lambda: job in self.started))
        self.assertEqual(transfers.cancel(c, job, 1), "cancelling")
        self.gate.set()
        self.assertTrue(until(lambda: self.state(job) == "cancelled"))
        self.assertEqual(c.execute("SELECT reserved_bytes FROM transfer_jobs WHERE id=?", (job,)).fetchone()[0], 0)

    def test_cancel_owner_only(self):
        transfers._USED.update(normal=3, exam=1)
        job = self.submit()
        c = self.con()
        with self.assertRaises(PermissionError):
            transfers.cancel(c, job, 2)
        self.assertEqual(transfers.cancel(c, job, 2, is_admin=True), "cancelled")
        transfers._USED.update(normal=0, exam=0)

    def test_partial_success_and_retry_only_open_items(self):
        def partial(job, items, ctl):
            for i in items:
                ctl.start_item(i["seq"])
                if i["device_id"] == 2:
                    ctl.finish_item(i["seq"], "failed", error_code="sftp", error="Zeitüberschreitung")
                else:
                    ctl.finish_item(i["seq"], "ok", 5)
        transfers.EXECUTORS["distribute"] = partial
        job = self.submit(priority=2)
        self.assertTrue(until(lambda: self.state(job) == "partial"))
        c = self.con()
        before = [tuple(r) for r in c.execute("SELECT device_id,device_name,file_name,source_ref FROM transfer_job_items WHERE job_id=? ORDER BY seq", (job,))]
        again = transfers.retry(c, job, self.alice)
        self.assertNotEqual(again, job)
        row = self.job(c, again)
        self.assertEqual((row["retry_of"], row["items_total"]), (job, 1))
        self.assertEqual(c.execute("SELECT device_id FROM transfer_job_items WHERE job_id=?", (again,)).fetchone()[0], 2)
        self.assertEqual(transfers.retry(c, job, self.alice), again)  # Doppelklick: derselbe offene Auftrag
        self.assertTrue(until(lambda: self.state(again) in ("failed", "done", "partial")))
        after = [tuple(r) for r in c.execute("SELECT device_id,device_name,file_name,source_ref FROM transfer_job_items WHERE job_id=? ORDER BY seq", (job,))]
        self.assertEqual(before, after, "Zielgeräteauswahl ist unveränderlich")
        with self.assertRaises(PermissionError):
            transfers.retry(c, job, self.bob)

    def test_retry_of_running_job_refused(self):
        transfers._USED.update(normal=3, exam=1)
        job = self.submit()
        with self.assertRaises(transfers.BadState):
            transfers.retry(self.con(), job, self.alice)
        transfers._USED.update(normal=0, exam=0)

    def test_mismatch_is_never_success(self):
        def bad(job, items, ctl):
            ctl.start_item(0)
            ctl.finish_item(0, "mismatch", error_code="mismatch", error="Prüfsumme weicht ab")
            ctl.start_item(1)
            ctl.finish_item(1, "mismatch")
        transfers.EXECUTORS["distribute"] = bad
        job = self.submit()
        self.assertTrue(until(lambda: self.state(job) == "failed"))
        c = self.con()
        self.assertEqual(self.job(c, job)["items_done"], 0)
        self.assertFalse(any(r["ok"] for r in transfers.get(c, job, 1)["results"]))

    def test_executor_507_marks_job_failed_with_reserve_code(self):
        def full(job, items, ctl):
            raise storage.NoSpace("Zu wenig freier Speicherplatz")
        transfers.EXECUTORS["collect"] = full
        job = self.submit("collect")
        self.assertTrue(until(lambda: self.state(job) == "failed"))
        c = self.con()
        self.assertEqual(self.job(c, job)["error_code"], "reserve")
        self.assertEqual({r[0] for r in c.execute("SELECT state FROM transfer_job_items WHERE job_id=?", (job,))}, {"failed"})

    def test_restart_marks_running_unknown_and_never_retries(self):
        c = self.con()
        transfers._USED.update(normal=3, exam=1)
        job = self.submit()
        transfers._USED.update(normal=0, exam=0)
        c.execute("UPDATE transfer_jobs SET state='running',boot_id='alt',reserved_bytes=500 WHERE id=?", (job,))
        c.execute("UPDATE transfer_job_items SET state='running' WHERE job_id=? AND seq=0", (job,))
        c.commit()
        calls = len(self.started)
        counts = transfers.recover(c, "neu")
        c.commit()
        self.assertEqual(counts["unknown"], 1)
        row = self.job(c, job)
        self.assertEqual((row["state"], row["reserved_bytes"]), ("unknown", 0))
        self.assertEqual([r[0] for r in c.execute("SELECT state FROM transfer_job_items WHERE job_id=? ORDER BY seq", (job,))], ["unknown", "pending"])
        transfers.pump()
        time.sleep(0.1)
        self.assertEqual(len(self.started), calls, "keine automatische Wiederholung")
        again = transfers.retry(c, job, self.alice)  # nur manuell, neuer Auftrag mit allen offenen Teilaufträgen
        self.assertEqual(self.job(c, again)["items_total"], 2)

    def test_visibility_teacher_sees_own_admin_all(self):
        transfers._USED.update(normal=3, exam=1)
        a, b = self.submit(owner=self.alice), self.submit(owner=self.bob)
        c = self.con()
        self.assertEqual([j["id"] for j in transfers.list_jobs(c, 1)], [a])
        self.assertEqual({j["id"] for j in transfers.list_jobs(c, 99, is_admin=True)}, {a, b})
        with self.assertRaises(PermissionError):
            transfers.get(c, b, 1)
        with self.assertRaises(transfers.NotFound):
            transfers.get(c, "0" * 32, 1)
        transfers._USED.update(normal=0, exam=0)

    def test_sync_lane_and_open_jobs_visible_to_retention(self):
        with transfers.lane("upload"):
            self.assertEqual(transfers.active(), 1)
            self.assertTrue((Path(self.tmp.name) / ".transfer.lock").exists())
        self.assertEqual(transfers.active(), 0)
        transfers._USED.update(normal=3, exam=1)
        self.submit()
        self.assertEqual(transfers.open_jobs(self.con()), 1)
        transfers._USED.update(normal=0, exam=0)

    def test_sync_lanes_follow_the_plan(self):
        held = [transfers.acquire() for _ in range(3)]
        with self.assertRaises(transfers.Busy):
            transfers.acquire()  # normale höchstens 3
        exam = transfers.acquire(exam=True)  # Abschluss darf den vierten
        with self.assertRaises(transfers.Busy):
            transfers.acquire(exam=True)
        for token in held + [exam]:
            transfers.release(token)
        self.assertEqual(transfers.active(), 0)


class ChunkWaitTest(unittest.TestCase):
    """Lasttest 0.17.0: ein Upload-Abschnitt wartet kurz auf einen Platz, statt bei belegten Plätzen sofort abgewiesen zu werden."""
    def test_waiting_acquire_succeeds_when_a_normal_lane_frees_up(self):
        held = []
        tmp = tempfile.TemporaryDirectory()  # C17-004: die Sperrdatei .transfer.lock gehört ins Datenverzeichnis, nie ins Arbeitsverzeichnis (Repository)
        self.addCleanup(tmp.cleanup)
        with patch.dict(transfers._USED, {"normal": 0, "exam": 0}), patch.object(transfers, "_settings", lambda: {"lanes": 4, "lanes_exam_reserved": 1}), \
                patch.object(transfers, "DATA", Path(tmp.name)):
            for _ in range(3):
                held.append(transfers.acquire(False, 0))
            with self.assertRaises(transfers.Busy):
                transfers.acquire(False, 0)
            threading.Timer(0.2, lambda: transfers.release(held.pop())).start()
            start = time.monotonic()
            token = transfers.acquire(False, 3)
            self.assertLess(time.monotonic() - start, 2.5)
            transfers.release(token)
            for t in held:
                transfers.release(t)



class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app
        cls.app = app
        app.init_db()

    def setUp(self):
        app = self.app
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = patch.object(app, 'DATA', Path(self.dir.name))
        p.start()
        self.addCleanup(p.stop)
        (app.DATA / 'uploads').mkdir()
        (app.DATA / 'collections').mkdir()
        with app.con() as c:
            c.execute("DELETE FROM transfer_jobs")
            c.execute("DELETE FROM upload_sessions")
            for n in (801, 802):
                c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (n, f'PC-{n}', f'pc{n}'))
            for name in ('lehrer-a', 'lehrer-b'):
                c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,'lehrkraft',?)", (name, app.password_hash('LehrerPasswort123!'), app.now()))
        self.addCleanup(lambda: transfers.wait_idle(5))

    def call(self, path, method='GET', data=None, headers=None, raw=None, extra=None):
        app, headers = self.app, headers or {}
        raw = raw if raw is not None else json.dumps(data or {}).encode()
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', ''), **(extra or {})}
        out = []
        r = app.application(env, lambda s, h: out.extend([s, h]))
        body = b''.join(r)
        try:
            payload = json.loads(body)
        except ValueError:
            payload = body
        return out[0], dict(out[1]), payload

    def login(self, user='admin', password='SicheresTestpasswort!'):
        s, h, l = self.call('/api/login', 'POST', {'username': user, 'password': password})
        self.assertEqual(s, '200 OK')
        return {'Cookie': h['Set-Cookie'], 'X-CSRF-Token': l['csrf']}

    def teacher(self, name='lehrer-a'):
        return self.login(name, 'LehrerPasswort123!')

    def stored_file(self, data=b'inhalt'):
        name = f"{os.urandom(16).hex()}-a.txt"
        (self.app.DATA / 'uploads' / name).write_bytes(data)
        return name

    def test_distribute_answers_202_and_runs_in_queue_with_verification(self):
        app, head, file_id = self.app, self.teacher(), self.stored_file(b'hallo')
        calls = []

        def fake(host, commands):
            calls.append((host, commands[0].split()[0]))
            if commands[0].startswith('get '):
                import shlex
                Path(shlex.split(commands[0])[2]).write_bytes(b'hallo')
            return ''
        with patch.object(app, 'sftp', fake):
            status, _, out = self.call('/api/files/distribute', 'POST', {'file_id': file_id, 'device_ids': [801, 802]}, head)
            self.assertEqual(status, '202 Accepted')
            self.assertEqual((out['state'], out['status']), ('queued', f"/api/transfers/{out['id']}"))
            self.assertTrue(transfers.wait_idle(10))
        s, _, view = self.call(f"/api/transfers/{out['id']}", headers=head)
        self.assertEqual((s, view['state'], view['items_done'], view['items_total']), ('200 OK', 'done', 2, 2))
        self.assertEqual({r['verification'] for r in view['results']}, {'size+sha256'})
        self.assertIn('lehrer-a', view['owner'])

    def test_rejected_chunk_is_read_to_the_end_before_answering(self):
        head, data = self.teacher(), b'a' * 300000
        _, _, up = self.call('/api/uploads', 'POST', {'filename': 'a.txt', 'size': 2 * len(data), 'sha256': 'a' * 64}, head)
        stream = io.BytesIO(data)
        status, _, out = self.call(f"/api/uploads/{up['id']}", 'PUT', headers=head, raw=data, extra={
            'wsgi.input': stream, 'HTTP_CONTENT_RANGE': f'bytes {len(data)}-{2 * len(data) - 1}/{2 * len(data)}'})
        self.assertEqual((status, out['received']), ('409 Conflict', 0))
        self.assertEqual(stream.tell(), len(data))

    def test_distribute_mismatch_readback_is_not_success(self):
        app, head, file_id = self.app, self.teacher(), self.stored_file(b'hallo')

        def fake(host, commands):
            if commands[0].startswith('get '):
                import shlex
                Path(shlex.split(commands[0])[2]).write_bytes(b'HALLO')
            return ''
        with patch.object(app, 'sftp', fake):
            _, _, out = self.call('/api/files/distribute', 'POST', {'file_id': file_id, 'device_ids': [801]}, head)
            self.assertTrue(transfers.wait_idle(10))
        _, _, view = self.call(f"/api/transfers/{out['id']}", headers=head)
        self.assertEqual((view['state'], view['results'][0]['state']), ('failed', 'mismatch'))

    def test_csrf_roles_and_visibility(self):
        head_a, head_b, admin = self.teacher('lehrer-a'), self.teacher('lehrer-b'), self.login()
        file_id = self.stored_file()
        self.assertEqual(self.call('/api/files/distribute', 'POST', {'file_id': file_id, 'device_ids': [801]}, {'Cookie': head_a['Cookie']})[0], '403 Forbidden')
        with patch.object(self.app, 'sftp', lambda h, c: ''):
            _, _, out = self.call('/api/files/distribute', 'POST', {'file_id': file_id, 'device_ids': [801]}, head_a)
            self.assertTrue(transfers.wait_idle(10))
        self.assertEqual(self.call(f"/api/transfers/{out['id']}", headers=head_b)[0], '403 Forbidden')
        self.assertEqual(self.call(f"/api/transfers/{out['id']}/cancel", 'POST', headers=head_b)[0], '403 Forbidden')
        self.assertEqual(self.call(f"/api/transfers/{out['id']}/cancel", 'POST', headers={'Cookie': head_a['Cookie']})[0], '403 Forbidden')  # CSRF
        self.assertEqual([j['id'] for j in self.call('/api/transfers', headers=head_b)[2]['transfers']], [])
        self.assertIn(out['id'], [j['id'] for j in self.call('/api/transfers', headers=head_a)[2]['transfers']])
        self.assertIn(out['id'], [j['id'] for j in self.call('/api/transfers', headers=admin)[2]['transfers']])
        self.assertEqual(self.call(f"/api/transfers/{'0' * 32}", headers=admin)[0], '404 Not Found')

    def test_queue_full_answers_429(self):
        head, file_id = self.teacher(), self.stored_file()
        with patch.dict(transfers._USED, {'normal': 3, 'exam': 1}):
            codes = [self.call('/api/files/distribute', 'POST', {'file_id': file_id, 'device_ids': [801]}, head)[0] for _ in range(6)]
            self.assertEqual(codes, ['202 Accepted'] * 5 + ['429 Too Many Requests'])
            _, _, jobs = self.call('/api/transfers', headers=head)
            job = jobs['transfers'][0]['id']
            self.assertEqual(self.call(f'/api/transfers/{job}/cancel', 'POST', headers=head)[2]['state'], 'cancelled')
            self.assertEqual(self.call(f'/api/transfers/{job}/retry', 'POST', headers=head)[0], '202 Accepted')

    def test_collect_507_surfaces_on_job(self):
        app, head = self.app, self.teacher()
        with patch.object(app.shutil, 'disk_usage', lambda p: type('U', (), {'free': 1})()):
            s, _, out = self.call('/api/files/collect', 'POST', {'device_ids': [801]}, head)
            self.assertEqual(s, '202 Accepted')
            self.assertTrue(transfers.wait_idle(10))
        _, _, view = self.call(f"/api/transfers/{out['id']}", headers=head)
        self.assertEqual((view['state'], view['error_code']), ('failed', 'reserve'))

    def test_storage_error_maps_to_http_status(self):
        head = self.teacher()
        with patch.object(self.app.uploads, 'create', side_effect=storage.NoSpace('voll')):
            s, _, out = self.call('/api/uploads', 'POST', {'filename': 'a.txt', 'size': 1, 'sha256': 'a' * 64}, head)
        self.assertEqual((s, out['code']), ('507 Insufficient Storage', 'reserve'))

    def test_http_chunked_upload_resume_and_distribute_source(self):
        head, other = self.teacher(), self.teacher('lehrer-b')
        data = os.urandom(5000)
        s, _, up = self.call('/api/uploads', 'POST', {'filename': 'x.bin', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, head)
        self.assertEqual((s, up['received'], up['resumed']), ('201 Created', 0, False))
        path = f"/api/uploads/{up['id']}"
        put = lambda a, b, hd=head: self.call(path, 'PUT', headers=hd, raw=data[a:b], extra={'HTTP_CONTENT_RANGE': f'bytes {a}-{b - 1}/{len(data)}'})
        first_status, _, first = put(0, 2000)
        self.assertEqual((first_status, first['received']), ('200 OK', 2000))
        s, _, bad = put(0, 1000)
        self.assertEqual((s, bad['received']), ('409 Conflict', 2000))
        self.assertEqual(put(2000, 3000, other)[0], '403 Forbidden')
        s, h, st = self.call(path, 'HEAD', headers=head)
        self.assertEqual((s, h['X-Upload-Offset'], st['received']), ('200 OK', '2000', 2000))
        again = self.call('/api/uploads', 'POST', {'filename': 'x.bin', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, head)
        self.assertEqual((again[0], again[2]['id'], again[2]['resumed']), ('200 OK', up['id'], True))
        s, _, done = put(2000, 5000)
        self.assertEqual((s, done['state']), ('200 OK', 'consumed'))
        self.assertEqual((self.app.DATA / 'uploads' / done['file_id']).read_bytes(), data)
        self.assertEqual(self.call(path, 'DELETE', headers={'Cookie': head['Cookie']})[0], '403 Forbidden')  # CSRF

    def test_concurrent_chunk_writes_are_limited_and_excess_gets_429(self):
        head = self.teacher()
        data = os.urandom(3000)
        s, _, up = self.call('/api/uploads', 'POST', {'filename': 'g.bin', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, head)
        path = f"/api/uploads/{up['id']}"
        put = lambda: self.call(path, 'PUT', headers=head, raw=data[:1000], extra={'HTTP_CONTENT_RANGE': f'bytes 0-999/{len(data)}'})
        sem = threading.BoundedSemaphore(2)
        with patch.object(self.app, '_UPLOAD_WRITERS', sem), patch.object(self.app, 'UPLOAD_WRITERS', 2), patch.object(self.app, 'UPLOAD_CHUNK_WAIT', 0.2):
            sem.acquire(); sem.acquire()  # beide Plätze belegt: der Abschnitt wartet kurz und bekommt dann 429
            s, _, out = put()
            self.assertEqual(s, '429 Too Many Requests', out)
            self.assertIn('Upload-Abschnitte', out['error'])
            sem.release()
            self.assertEqual(put()[0], '200 OK')  # ein Platz frei
            self.assertTrue(sem.acquire(blocking=False), 'der Platz muss nach dem Abschnitt wieder frei sein')

    def test_limit_applies_to_simultaneous_writers(self):
        running, peak, lock = [0], [0], threading.Lock()
        def work():
            with self.app.upload_writer(5):
                with lock:
                    running[0] += 1; peak[0] = max(peak[0], running[0])
                time.sleep(0.05)
                with lock:
                    running[0] -= 1
        with patch.object(self.app, '_UPLOAD_WRITERS', threading.BoundedSemaphore(2)):
            threads = [threading.Thread(target=work) for _ in range(8)]
            [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(peak[0], 2)

    def test_http_hash_mismatch_discards_upload(self):
        head = self.teacher()
        s, _, up = self.call('/api/uploads', 'POST', {'filename': 'x.bin', 'size': 4, 'sha256': hashlib.sha256(b'gut!').hexdigest()}, head)
        s, _, out = self.call(f"/api/uploads/{up['id']}", 'PUT', headers=head, raw=b'boes', extra={'HTTP_CONTENT_RANGE': 'bytes 0-3/4'})
        self.assertEqual((s[:3], out['code']), ('422', 'checksum'))
        self.assertEqual(list((self.app.DATA / 'uploads').glob('*-x.bin')), [])

    def test_time_critical_actions_never_take_a_lane(self):
        app = self.app
        with patch.dict(transfers._USED, {'normal': 3, 'exam': 1}):
            self.assertEqual(self.call('/api/health')[0], '200 OK')
            with self.assertRaises(transfers.Busy):
                transfers.acquire()
        source = inspect.getsource(app.run_action) + inspect.getsource(app.device_action)
        self.assertNotIn('transfer_lane', source)
        self.assertNotIn('transfers.', source)


if __name__ == '__main__':
    unittest.main()
