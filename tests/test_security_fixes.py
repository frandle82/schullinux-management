#!/usr/bin/env python3
"""Regressionstests der unabhängigen Sicherheitsprüfung (M1 bis M3, N1 bis N8)."""
from unittest.mock import patch
import fcntl, json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from apiharness import ApiCase, app
import uploads, storage, exams_close, transfers, certlife, sqlite3
import test_certlife as tc

EID = '0000000000000000000000000000ee77'


def closure(c, cid, state, boot, eid=EID, attempt=1):
    c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at,boot_id) VALUES(?,?,?,?,1,?)", (cid, eid, attempt, state, boot))


class M1RecoveryTest(ApiCase):
    def setUp(self):
        super().setUp()
        with app.con() as c:
            c.execute("DELETE FROM exam_closures")
            c.execute("DELETE FROM transfer_jobs")

    def state(self, cid):
        with app.con() as c:
            return c.execute("SELECT state FROM exam_closures WHERE id=?", (cid,)).fetchone()[0]

    def test_second_init_db_in_same_service_run_keeps_open_closure_and_job(self):
        with app.con() as c:
            closure(c, 'c1', 'collecting', transfers.BOOT_ID)
            c.execute("INSERT INTO transfer_jobs(id,kind,state,created_at,boot_id) VALUES('j1','collect','running',1,?)", (transfers.BOOT_ID,))
        app.init_db()
        self.assertEqual(self.state('c1'), 'collecting')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT state FROM transfer_jobs WHERE id='j1'").fetchone()[0], 'running')

    def test_manage_path_without_recover_leaves_foreign_service_rows(self):
        with app.con() as c:
            closure(c, 'c2', 'collecting', 'dienst-anderer-prozess')
            c.execute("INSERT INTO transfer_jobs(id,kind,state,created_at,boot_id) VALUES('j2','collect','running',1,'dienst-anderer-prozess')")
        app.init_db(recover=False)
        self.assertEqual(self.state('c2'), 'collecting')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT state FROM transfer_jobs WHERE id='j2'").fetchone()[0], 'running')

    def test_real_restart_with_foreign_boot_id_marks_unknown(self):
        with app.con() as c:
            closure(c, 'c3', 'collecting', 'frueherer-lauf')
            c.execute("INSERT INTO transfer_jobs(id,kind,state,created_at,boot_id) VALUES('j3','collect','running',1,'frueherer-lauf')")
        app.init_db()
        self.assertEqual(self.state('c3'), 'unknown')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT state FROM transfer_jobs WHERE id='j3'").fetchone()[0], 'unknown')

    def test_set_refuses_transition_out_of_unknown_and_final(self):
        with app.con() as c:
            closure(c, 'c4', 'unknown', 'x')
            closure(c, 'c5', 'done', 'x', attempt=2)
            c.commit()
            self.assertFalse(exams_close._set(c, 'c4', state='done'))
            self.assertFalse(exams_close._set(c, 'c5', state='collecting'))
            closure(c, 'c6', 'messaging', 'x', attempt=3)
            self.assertTrue(exams_close._set(c, 'c6', state='locking'))
        self.assertEqual((self.state('c4'), self.state('c5'), self.state('c6')), ('unknown', 'done', 'locking'))


class M2ExamRetryTest(ApiCase):
    def test_retry_of_exam_collect_job_is_409_and_creates_nothing(self):
        h = self.login()
        with app.con() as c:
            uid = c.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
            c.execute("INSERT INTO transfer_jobs(id,kind,owner_id,owner_name,state,created_at) VALUES(?,?,?,?,?,1)", ('a' * 32, 'exam_collect', uid, 'admin', 'failed'))
            c.execute("INSERT INTO transfer_job_items(job_id,seq,device_id,state) VALUES(?,0,NULL,'failed')", ('a' * 32,))
        status, _, payload = self.call(f"/api/transfers/{'a' * 32}/retry", 'POST', {}, h)
        self.assertEqual(status.split()[0], '409')
        self.assertIn('recollect', json.dumps(payload))
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM transfer_jobs WHERE retry_of=?", ('a' * 32,)).fetchone()[0], 0)

    def test_executor_never_reuses_finished_closure(self):
        with app.con() as c:
            c.execute("DELETE FROM exam_closures WHERE id='fin1'")
            closure(c, 'fin1', 'done', 'x', eid='0000000000000000000000000000ee78')
            c.execute("INSERT INTO exam_closure_devices(closure_id,seq,device_id,device_name,state,verification) VALUES('fin1',0,NULL,'PC','ok','{\"m\":\"nonce\"}')")
        job = {'id': 'b' * 32, 'exam_closure_id': 'fin1', 'owner_name': 'admin'}
        with self.assertRaises(RuntimeError):
            exams_close.executor(job, [{'seq': 0, 'device_id': None}], None)
        with app.con() as c:
            self.assertEqual(c.execute("SELECT state,verification FROM exam_closure_devices WHERE closure_id='fin1'").fetchone()[:], ('ok', '{"m":"nonce"}'))


class M3CertInvariantTest(unittest.TestCase):
    def setUp(self):
        self.c = tc.memory()
        tc.add_device(self.c, 1)
        certlife.migrate(self.c)

    def test_active_cert_that_agents_does_not_reference_is_refused(self):
        self.assertEqual(certlife.authenticate(self.c, 'fp1', 'agent', now=tc.NOW), 1)
        # A bleibt aktiv in agent_certs, agents zeigt auf B: A darf nie authentifizieren
        self.c.execute("UPDATE agents SET certificate_fingerprint='fpB' WHERE device_id=1")
        for purpose in ('agent', 'renew'):
            with self.assertRaises(certlife.Refused) as e:
                certlife.authenticate(self.c, 'fp1', purpose, now=tc.NOW)
            self.assertEqual(e.exception.status, 403)
        self.assertEqual(certlife.state_of(self.c, 'fp1'), 'revoked')

    def test_fallback_020_scenario_only_the_cert_in_agents_counts(self):
        self.c.execute("UPDATE agents SET certificate_fingerprint='fp-neu' WHERE device_id=1")
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, 'fp1', 'agent', now=tc.NOW)  # vor der Übernahme: altes Zertifikat gilt nicht mehr
        self.assertEqual(certlife.authenticate(self.c, 'fp-neu', 'agent', now=tc.NOW), 1)
        self.assertEqual(dict(self.c.execute("SELECT fingerprint,state FROM agent_certs").fetchall()), {'fp1': 'revoked', 'fp-neu': 'active'})

    def test_migration_second_active_row_loses_against_agents(self):
        self.c.execute("DROP INDEX agent_certs_one_active")
        self.c.execute("INSERT INTO agent_certs(fingerprint,device_id,state,created_at) VALUES('fp-alt',1,'active',1)")
        certlife.migrate(self.c)
        rows = dict(self.c.execute("SELECT fingerprint,state FROM agent_certs").fetchall())
        self.assertEqual((rows['fp1'], rows['fp-alt']), ('active', 'revoked'))
        self.assertEqual(self.c.execute("SELECT revoke_reason FROM agent_certs WHERE fingerprint='fp-alt'").fetchone()[0], 'migration-superseded')

    def test_confirm_rechecks_enabled_and_status_under_the_transaction(self):
        signer = tc.Signer()
        due = tc.NOW - 5
        self.c.execute("UPDATE agent_certs SET not_after=?,not_after_source='signed' WHERE fingerprint='fp1'", (tc.NOW + 86400,))
        res = certlife.begin_renewal(self.c, 1, 'fp1', 'csr', 'k1', signer, 'CA', now=tc.NOW)
        new = res['fingerprint']
        self.c.execute("UPDATE devices SET enabled=0 WHERE id=1")
        self.c.commit()
        with self.assertRaises(certlife.Refused):
            certlife.confirm_renewal(self.c, new, res['renewal_id'], 'fp1', now=tc.NOW)
        self.assertEqual(self.c.execute("SELECT state FROM agent_certs WHERE fingerprint='fp1'").fetchone()[0], 'active')
        self.assertEqual(self.c.execute("SELECT certificate_fingerprint FROM agents WHERE device_id=1").fetchone()[0], 'fp1')


class N1RetentionLockTest(unittest.TestCase):
    def test_exclusive_retention_lock_denies_new_lanes(self):
        with tempfile.TemporaryDirectory() as d:
            old = transfers.DATA
            transfers.DATA = Path(d)
            self.addCleanup(setattr, transfers, 'DATA', old)
            holder = open(Path(d) / '.transfer.lock', 'a')
            self.addCleanup(holder.close)
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = dict(transfers._USED)
            with self.assertRaises(transfers.Busy) as e:
                transfers.acquire()
            self.assertIn('Aufbewahrung', str(e.exception))
            self.assertEqual(transfers._USED, before)
            fcntl.flock(holder, fcntl.LOCK_UN)
            kind = transfers.acquire()
            transfers.release(kind)


class UploadFixesTest(ApiCase):
    def make(self, data=b'x' * 10):
        import hashlib
        with app.con() as c:
            uid = c.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
            self.uid = uid
            return uploads.create(c, uid, 'admin', 'transfer', 'a.bin', len(data), hashlib.sha256(data).hexdigest())['id']

    def test_reconcile_skips_a_chunk_that_is_being_written(self):
        uid = self.make()
        part = uploads.part_path(uid)
        part.write_bytes(b'12345')  # mehr Bytes auf der Platte als bestätigt (Schreibvorgang läuft)
        with app.con() as c:
            row = c.execute("SELECT * FROM upload_sessions WHERE id=?", (uid,)).fetchone()
            uploads._BUSY.add(uid)
            try:
                uploads._reconcile_one(c, row)
            finally:
                uploads._BUSY.discard(uid)
            self.assertEqual(part.stat().st_size, 5)
            uploads._reconcile_one(c, row)  # nicht beschäftigt: Überschuss wird gekürzt
            self.assertEqual(part.stat().st_size, 0)

    def test_finalize_never_turns_expired_into_complete_and_consume_needs_complete(self):
        data = b'y' * 10
        uid = self.make(data)
        uploads.part_path(uid).write_bytes(data)
        with app.con() as c:
            c.execute("UPDATE upload_sessions SET received=size WHERE id=?", (uid,))
            real = uploads._file_sha256

            def expire_meanwhile(path):
                c.execute("UPDATE upload_sessions SET state='expired' WHERE id=?", (uid,))
                return real(path)
            uploads._file_sha256 = expire_meanwhile
            try:
                with self.assertRaises(uploads.BadState):
                    uploads.finalize(c, self.uid, uid)
            finally:
                uploads._file_sha256 = real
            self.assertEqual(c.execute("SELECT state FROM upload_sessions WHERE id=?", (uid,)).fetchone()[0], 'expired')
            with self.assertRaises(uploads.BadState):
                uploads.consume(c, uid, Path(self.dir.name) / 'ziel.bin')
            self.assertFalse((Path(self.dir.name) / 'ziel.bin').exists())


class N8DispositionTest(ApiCase):
    def test_unicode_filename_has_ascii_fallback_and_rfc5987_and_never_fails(self):
        for name in ('Übung Größe.zip', 'Prüfung 日本語.zip', 'a"b;c\r\nX: y.zip'):
            value = app.content_disposition(name)
            value.encode('latin-1')
            self.assertNotIn('\n', value)
            self.assertIn("filename*=UTF-8''", value)
        self.assertIn('filename*=UTF-8\'\'%C3%9Cbung%20Gr%C3%B6%C3%9Fe.zip', app.content_disposition('Übung Größe.zip'))
        path = Path(self.dir.name) / 'collections' / ('a' * 32 + '.zip')
        path.write_bytes(b'PK')
        out = []
        body = app.download(lambda s, h: out.extend([s, h]), path.resolve(), 'Prüfung 日本.zip')
        self.assertEqual(out[0], '200 OK')
        dict(out[1])['Content-Disposition'].encode('latin-1')

class N4NonceScrubTest(ApiCase):
    def test_finished_agent_job_loses_the_plaintext_nonce_pending_keeps_it(self):
        now = int(time.time())
        with app.con() as c:
            c.execute("DELETE FROM agent_jobs WHERE id IN ('n1','n2')")
            for jid, st in (('n1', 'success'), ('n2', 'pending')):
                c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,params,requested_by,created_at,expires_at,status) VALUES(?,?,?,?,?,?,?,?,?)",
                          (jid, 'b', 1, 'exam-close', '{"closure":"deadbeef"}', 'admin', now, now + 60, st))
            exams_close.scrub_nonces(c, ['n1', 'n2'])
            rows = dict(c.execute("SELECT id,params FROM agent_jobs WHERE id IN ('n1','n2')").fetchall())
        self.assertEqual(rows, {'n1': '{}', 'n2': '{"closure":"deadbeef"}'})


class SubmissionSizeTest(unittest.TestCase):
    def test_reads_the_size_from_real_sftp_listings(self):
        """C17-049: Zeilen wie vom Testserver (Linkanzahl "?") und ältere mit Zahl; Unlesbares bleibt abgelehnt."""
        for line, size in (('-rw-r-----    ? 994      977             9 Dec 23 07:43 abgabe/QA Prüf Datei (1).txt', 9),
                           ('-rw-r-----    ? 994      977      105906176 Dec 23 07:43 abgabe/QA groß.txt', 105906176),
                           ('-rw-r--r--    1 1000     1000           50 Jan  1  2025 abgabe/a', 50)):
            with patch.object(app, 'sftp', lambda host, commands, line=line: 'sftp> ls -ln x\n' + line + '\n'):
                self.assertEqual(app.sftp_submission_size('h', 'x'), size)
        with patch.object(app, 'sftp', lambda host, commands: '-rw-r-----    ? 994      977             ? Dec 23 07:43 abgabe/a\n'):
            self.assertRaises(ValueError, app.sftp_submission_size, 'h', 'a')


class LanesReservedTest(ApiCase):
    def test_exam_reserved_lanes_minimum_is_one(self):
        self.assertEqual(storage.SETTINGS['lanes_exam_reserved'][1], 1)
        with app.con() as c:
            with self.assertRaises(Exception):
                storage.set_setting(c, 'lanes_exam_reserved', 0)

class CollectChecksTest(ApiCase):
    def test_collect_from_device_names_cannot_escape_and_oversize_files_are_dropped(self):
        listing = "sftp> ls -1 abgabe\n../../evil\nabgabe/ok.txt\nabgabe/gross.bin\n.manifest.json\nsub/dir.txt\n..\n"

        calls = []
        def fake_sftp(host, commands):
            calls.extend(commands)
            if commands[0].startswith('ls'):
                if commands[0].startswith('ls -ln'):
                    return '-rw-r--r-- 1 1000 1000 %d Jan 1 00:00 %s\n' % (50 if 'gross' in commands[0] else 3, commands[0].split('/')[-1])
                return listing
            target = Path(commands[0].split(' ', 1)[1].split(' ')[-1].strip("'"))
            target.write_bytes(b'x' * (50 if 'gross' in commands[0] else 3))
            return ''
        out = Path(self.dir.name) / 'work'
        out.mkdir()
        with patch.object(app, 'sftp', fake_sftp), patch.object(app, 'MAX_UPLOAD', 10):
            received, skipped, failed = app.collect_from_device({'id': 1, 'name': 'PC', 'host': 'h'}, out)
        self.assertEqual([n for n, _ in received], ['dir.txt', 'evil', 'ok.txt'])  # nur der Basisname, nie ein Pfad
        self.assertFalse(any('/' in n or n.startswith('.') for n, _ in received))
        self.assertTrue(all(str(p).startswith(str(out)) for _, p in received))
        self.assertEqual(len(failed), 1)
        self.assertIn('gross.bin', failed[0])
        self.assertFalse(any(command.startswith('get ') and 'gross.bin' in command for command in calls), 'Übergroße Datei darf nicht vollständig abgerufen werden')
        self.assertFalse(any('gross' in p.name or p.stat().st_size > 10 for p in out.iterdir()))
        self.assertEqual(skipped, [])  # '..' und Punktdateien werden still ignoriert

if __name__ == '__main__':
    unittest.main()
