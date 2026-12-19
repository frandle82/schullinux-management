#!/usr/bin/env python3
"""Speicherverwaltung 0.17.0 (storage.py): Migration, Einstellungen, Reservierung (Thread- und Prozesswettlauf), Quoten, Abgleich, Löschprotokoll."""
import json, os, sqlite3, subprocess, sys, tempfile, threading, unittest
from pathlib import Path

import storage

ROOT = Path(__file__).resolve().parents[1]
GIB, MIB = storage.GIB, storage.MIB
TOTAL = 20 * GIB


def fs(free):
    return lambda path: (free, TOTAL)


def connect(path):
    c = sqlite3.connect(path, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c


def add_upload(c, uid, size=GIB, owner=None, purpose='transfer', state='open', reserved=0, expires=10 ** 12):
    c.execute('INSERT INTO upload_sessions(id,owner_id,owner_name,purpose,filename,size,state,created_at,updated_at,expires_at,reserved_bytes) '
              'VALUES(?,?,?,?,?,?,?,1,1,?,?)', (uid, owner, 'u', purpose, 'f.bin', size, state, expires, reserved))
    c.commit()


def add_job(c, jid, state='queued', boot='A', reserved=0):
    c.execute("INSERT INTO transfer_jobs(id,kind,state,created_at,boot_id,reserved_bytes) VALUES(?,'collect',?,1,?,?)", (jid, state, boot, reserved))
    c.commit()


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / 'db.sqlite')
        self.c = connect(self.path)
        self.addCleanup(self.c.close)
        # Aufbau einer 0.16.0-Datenbank: vorhandene Tabellen bleiben unberührt
        self.c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT)')
        self.c.execute('CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT)')
        self.c.execute('CREATE TABLE transfers(id TEXT PRIMARY KEY,status TEXT)')
        self.c.execute("INSERT INTO users VALUES(1,'a'),(2,'b')")
        self.c.execute("INSERT INTO transfers VALUES('t1','ok')")
        self.c.commit()
        storage.migrate(self.c)
        self.c.commit()

    def test_migration_is_idempotent_and_leaves_existing_tables_alone(self):
        before = {n: [tuple(r) for r in self.c.execute(f'SELECT * FROM {n}')] for n in ('users', 'transfers')}
        for _ in range(2):
            storage.migrate(self.c)
        self.c.commit()
        names = {r[0] for r in self.c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({'storage_settings', 'deletion_log', 'upload_sessions', 'transfer_jobs', 'transfer_job_items'} <= names)
        self.assertEqual(before, {n: [tuple(r) for r in self.c.execute(f'SELECT * FROM {n}')] for n in ('users', 'transfers')})
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='0.17.0-files'").fetchone()[0], 1)

    def test_settings_have_defaults_validation_and_bounds(self):
        d = storage.get_all(self.c)
        self.assertEqual((d['library_total'], d['library_per_owner'], d['uploads_open_max'], d['lanes'], d['lanes_exam_reserved']), (20 * GIB, 5 * GIB, 3, 4, 1))
        self.assertEqual((d['chunk'], d['file_max'], d['reserve_pct'], d['reserve_min'], d['upload_ttl']), (8 * MIB, 100 * MIB, 10, 2 * GIB, 86400))
        self.assertEqual(storage.set_setting(self.c, 'lanes', '6', 'admin', now=5), 6)
        self.assertEqual(storage.get(self.c, 'lanes'), 6)
        for key, bad in (('lanes', 1), ('lanes', 99), ('file_max', 0), ('nope', 1), ('lanes', 'viel'), ('lanes', True), ('reserve_pct', 90)):
            with self.assertRaises(ValueError, msg=(key, bad)):
                storage.set_setting(self.c, key, bad)
        self.c.execute("UPDATE storage_settings SET value=-5 WHERE key='lanes'")  # beschädigt: Standard statt Absturz
        self.assertEqual(storage.get(self.c, 'lanes'), 4)
        storage.set_setting(self.c, 'lanes', 2)
        storage.set_setting(self.c, 'lanes_exam_reserved', 4)
        self.assertEqual(storage.get_all(self.c)['lanes_exam_reserved'], 1)  # nie mehr Abschlussplätze als Plätze - 1

    def test_reserve_boundary_is_exact_and_failure_changes_nothing(self):
        add_upload(self.c, 'u1')
        # frei 10 GiB, Reserve max(10 % von 20 GiB, 2 GiB) = 2 GiB: bis 8 GiB zulässig
        self.assertEqual(storage.reserve(self.c, 'upload_sessions', 'u1', 8 * GIB, fs=fs(10 * GIB)), 8 * GIB)
        add_upload(self.c, 'u2')
        with self.assertRaises(storage.NoSpace) as r:
            storage.reserve(self.c, 'upload_sessions', 'u2', 1, fs=fs(10 * GIB))  # 8 GiB sind bereits reserviert
        self.assertEqual((r.exception.status, r.exception.code), (507, 'reserve'))
        self.assertIn('Speicherplatz', str(r.exception))
        self.assertEqual(self.c.execute("SELECT reserved_bytes FROM upload_sessions WHERE id='u2'").fetchone()[0], 0)
        self.assertFalse(self.c.in_transaction)
        storage.release(self.c, 'upload_sessions', 'u1')
        self.c.commit()
        with self.assertRaises(storage.NoSpace):
            storage.reserve(self.c, 'upload_sessions', 'u2', 8 * GIB + 1, fs=fs(10 * GIB))
        self.assertEqual(storage.reserve(self.c, 'upload_sessions', 'u2', 8 * GIB, fs=fs(10 * GIB)), 8 * GIB)

    def test_reserve_floor_is_ten_percent_when_that_is_more_than_two_gib(self):
        add_upload(self.c, 'u1')
        big = lambda p: (100 * GIB, 1000 * GIB)  # Reserve 100 GiB
        with self.assertRaises(storage.NoSpace):
            storage.reserve(self.c, 'upload_sessions', 'u1', 1, fs=big)
        self.assertEqual(storage.reserve(self.c, 'upload_sessions', 'u1', 0, fs=big), 0)

    def test_reservations_of_all_tables_are_summed_and_add_grows_a_row(self):
        add_upload(self.c, 'u1', reserved=3 * GIB)
        add_job(self.c, 'j1', state='running', reserved=3 * GIB)
        add_job(self.c, 'j2', state='done', reserved=7 * GIB)  # Endzustand zählt nicht
        self.assertEqual(storage.reserved_total(self.c), 6 * GIB)
        add_job(self.c, 'j3')
        with self.assertRaises(storage.NoSpace):
            storage.reserve(self.c, 'transfer_jobs', 'j3', 2 * GIB + 1, fs=fs(10 * GIB))
        self.assertEqual(storage.reserve(self.c, 'transfer_jobs', 'j3', GIB, fs=fs(10 * GIB)), GIB)
        # Nachreservieren je Gerät (add): die eigene bisherige Reservierung zählt weiter
        self.assertEqual(storage.reserve(self.c, 'transfer_jobs', 'j3', GIB, fs=fs(10 * GIB), add=True), 2 * GIB)
        with self.assertRaises(storage.NoSpace):
            storage.reserve(self.c, 'transfer_jobs', 'j3', 1, fs=fs(10 * GIB), add=True)
        storage.shrink(self.c, 'upload_sessions', 'u1', GIB)
        storage.shrink(self.c, 'upload_sessions', 'u1', 100 * GIB)  # nie unter 0
        self.assertEqual(self.c.execute("SELECT reserved_bytes FROM upload_sessions WHERE id='u1'").fetchone()[0], 0)

    def test_thread_race_admits_exactly_what_fits(self):
        for n in range(8):
            add_upload(self.c, f'u{n}')
        # frei 10 GiB, Reserve 2 GiB, je 3 GiB: genau zwei passen
        results, lock = [], threading.Lock()

        def worker(n):
            c = connect(self.path)
            try:
                storage.reserve(c, 'upload_sessions', f'u{n}', 3 * GIB, fs=fs(10 * GIB))
                outcome = 'ok'
            except storage.NoSpace:
                outcome = 'full'
            finally:
                c.close()
            with lock:
                results.append(outcome)
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((results.count('ok'), results.count('full')), (2, 6))
        self.assertEqual(storage.reserved_total(self.c), 6 * GIB)

    def test_process_race_admits_exactly_what_fits(self):
        for n in range(6):
            add_upload(self.c, f'u{n}')
        code = ("import sys,sqlite3,storage\n"
                "c=sqlite3.connect(sys.argv[1],timeout=30);c.row_factory=sqlite3.Row\n"
                "try:\n storage.reserve(c,'upload_sessions',sys.argv[2],3*2**30,fs=lambda p:(10*2**30,20*2**30));print('ok')\n"
                "except storage.NoSpace:\n print('full')\n")
        procs = [subprocess.Popen([sys.executable, '-c', code, self.path, f'u{n}'], cwd=ROOT, stdout=subprocess.PIPE, text=True) for n in range(6)]
        outs = [p.communicate(timeout=60)[0].strip() for p in procs]
        self.assertEqual((outs.count('ok'), outs.count('full')), (2, 4), outs)
        self.assertEqual(storage.reserved_total(self.c), 6 * GIB)

    def test_library_quota_counts_open_library_uploads_and_is_507_quota(self):
        add_upload(self.c, 'l1', size=2 * GIB, owner=1, purpose='library')  # offener Bibliotheks-Upload zählt mit
        add_upload(self.c, 'l2', size=GIB, owner=1, purpose='library', state='consumed')  # übernommen: steckt in committed
        add_upload(self.c, 't1', size=50 * GIB, owner=1, purpose='transfer')  # Übertragung zählt nicht zur Bibliothek
        used = lambda c, owner: (4 * GIB, 2 * GIB)  # committed laut library.py: gesamt, dieses Konto
        add_upload(self.c, 'new', size=GIB, owner=1, purpose='library')
        # Konto: 2 (offen) + 2 + 1 (neu, bereits als offen gezählt?) -> neu zählt über quota_add, nicht doppelt über library_pending
        self.c.execute("DELETE FROM upload_sessions WHERE id='new'")
        self.c.commit()
        add_upload(self.c, 'nx', size=GIB, owner=1, purpose='library', state='failed')
        big = fs(1000 * GIB)
        self.assertEqual(storage.reserve(self.c, 'upload_sessions', 'nx', 0, owner_id=1, library_used=used, quota_add=GIB, fs=big), 0)  # 2+2+1 = 5 GiB
        with self.assertRaises(storage.QuotaExceeded) as r:
            storage.reserve(self.c, 'upload_sessions', 'nx', 0, owner_id=1, library_used=used, quota_add=GIB + 1, fs=big)
        self.assertEqual((r.exception.status, r.exception.code), (507, 'quota'))
        # andere Person: eigene Grenze gilt getrennt, Gesamtgrenze 20 GiB gilt für alle
        other = lambda c, owner: (4 * GIB, 0)
        self.assertEqual(storage.reserve(self.c, 'upload_sessions', 'nx', 0, owner_id=2, library_used=other, quota_add=5 * GIB, fs=big), 0)
        with self.assertRaises(storage.QuotaExceeded):
            storage.reserve(self.c, 'upload_sessions', 'nx', 0, owner_id=2, library_used=lambda c, o: (19 * GIB, 0), quota_add=2 * GIB, fs=big)

    def test_upload_limits_413_429(self):
        for n in range(3):
            add_upload(self.c, f'o{n}', owner=1)
        with self.assertRaises(storage.TooManyUploads) as r:
            storage.check_upload(self.c, 1, MIB)
        self.assertEqual(r.exception.status, 429)
        storage.check_upload(self.c, 2, MIB)  # andere Person
        with self.assertRaises(storage.TooLarge) as r:
            storage.check_upload(self.c, 2, 100 * MIB + 1)
        self.assertEqual(r.exception.status, 413)
        storage.check_upload(self.c, 2, 100 * MIB)
        for bad in (0, -1, True, '5'):
            with self.assertRaises(storage.StorageError):
                storage.check_upload(self.c, 2, bad)

    def test_reconcile_after_abort_and_restart(self):
        add_job(self.c, 'run', 'running', boot='A', reserved=GIB)
        add_job(self.c, 'cancel', 'cancelling', boot='A', reserved=GIB)
        add_job(self.c, 'mine', 'running', boot='B', reserved=GIB)
        add_job(self.c, 'queued', 'queued', boot='A', reserved=GIB)
        add_job(self.c, 'done', 'done', boot='A', reserved=GIB)
        add_job(self.c, 'unk', 'unknown', boot='A', reserved=GIB)
        self.c.execute("INSERT INTO transfer_job_items(job_id,seq,state) VALUES('run',0,'running'),('run',1,'ok'),('mine',0,'running')")
        add_upload(self.c, 'old', state='open', reserved=GIB, expires=100)
        add_upload(self.c, 'live', state='open', reserved=GIB, expires=10 ** 12)
        add_upload(self.c, 'ver', state='verifying', reserved=GIB, expires=10 ** 12)
        add_upload(self.c, 'fin', state='aborted', reserved=GIB)
        counts = storage.reconcile(self.c, 'B', now=1000)
        self.c.commit()
        state = lambda t, i: tuple(self.c.execute(f'SELECT state,reserved_bytes FROM {t} WHERE id=?', (i,)).fetchone())
        self.assertEqual(state('transfer_jobs', 'run'), ('unknown', 0))  # nie still wiederholt
        self.assertEqual(state('transfer_jobs', 'cancel'), ('unknown', 0))
        self.assertEqual(state('transfer_jobs', 'mine'), ('running', GIB))  # dieser Start: unberührt
        self.assertEqual(state('transfer_jobs', 'queued'), ('queued', GIB))
        self.assertEqual(state('transfer_jobs', 'done'), ('done', 0))
        self.assertEqual(state('transfer_jobs', 'unk'), ('unknown', 0))
        self.assertEqual(state('upload_sessions', 'old'), ('expired', 0))
        self.assertEqual(state('upload_sessions', 'live'), ('open', GIB))
        self.assertEqual(state('upload_sessions', 'ver'), ('verifying', GIB))  # nur beim Neustart zurück auf open
        self.assertEqual(state('upload_sessions', 'fin'), ('aborted', 0))
        self.assertEqual([tuple(r) for r in self.c.execute("SELECT seq,state FROM transfer_job_items WHERE job_id='run' ORDER BY seq")], [(0, 'unknown'), (1, 'ok')])
        self.assertEqual(self.c.execute("SELECT state FROM transfer_job_items WHERE job_id='mine'").fetchone()[0], 'running')
        self.assertEqual(counts['unknown'], 2)
        storage.reconcile(self.c, 'B', now=1000, restart=True)
        self.assertEqual(state('upload_sessions', 'ver')[0], 'open')
        self.assertEqual(storage.reconcile(self.c, 'B', now=1000), {'released': 0, 'unknown': 0, 'expired': 0, 'reopened': 0})  # idempotent

    def test_deletion_log_has_no_filenames_and_validates(self):
        row = storage.log_deletion(self.c, 'admin', 'uploads', 'abc', 3, 1234, 'retention', now=7)
        self.assertEqual(tuple(self.c.execute('SELECT at,actor,category,object_id,count,bytes,reason,dry_run FROM deletion_log WHERE id=?', (row,)).fetchone()),
                         (7, 'admin', 'uploads', 'abc', 3, 1234, 'retention', 0))
        self.assertNotIn('filename', {r[1] for r in self.c.execute('PRAGMA table_info(deletion_log)')})
        storage.log_deletion(self.c, 'admin', 'leftover', '', 1, 1, 'orphan', dry_run=True)
        with self.assertRaises(ValueError):
            storage.log_deletion(self.c, 'x', 'nope', reason='user')
        with self.assertRaises(ValueError):
            storage.log_deletion(self.c, 'x', 'uploads', reason='nope')

    def test_real_filesystem_stat_is_usable(self):
        free, total = storage.fs_stat(self.tmp.name)
        self.assertTrue(0 < free <= total)

    def test_backup_api_copies_the_database(self):
        target = Path(self.tmp.name) / 'backup.sqlite'
        storage.backup(self.c, target)
        copy = sqlite3.connect(target)
        self.assertEqual(copy.execute('SELECT COUNT(*) FROM users').fetchone()[0], 2)
        copy.close()


if __name__ == '__main__':
    unittest.main()
