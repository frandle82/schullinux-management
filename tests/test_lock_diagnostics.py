#!/usr/bin/env python3
"""C17-037: Lesepfade nehmen die Schreibsperre nur, wenn sweep() etwas zu ändern hat; Sperrwartezeiten werden protokolliert."""
import os, sqlite3, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server
import app

NOW = 1_800_000_000


class SweepNeeded(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (patch.object(app, 'DATA', Path(self.tmp.name)), patch.object(app, 'DB', Path(self.tmp.name) / 'db.sqlite'),
                  patch.object(agent_server, 'clock', lambda: NOW)):
            p.start()
            self.addCleanup(p.stop)
        app.init_db()
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'PC-1','pc1',1)")
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(1,'fp',1,?,'0.9.7','[]')", (NOW,))

    def job(self, c, status, **kw):
        row = dict(id=os.urandom(16).hex(), username='admin', batch='b', device_id=1, action='message', status=status, params='{}', result='{}',
                   created_at=NOW - 10, expires_at=NOW + 100, delivered_at=None, finished_at=None)
        row.update(kw)
        cols = ','.join(row)
        c.execute(f"INSERT INTO agent_jobs({cols.replace('username', 'requested_by').replace('batch', 'batch_id')}) VALUES({','.join('?' * len(row))})", list(row.values()))

    def test_quiet_state_needs_no_write_lock(self):
        with app.con() as c:
            self.job(c, 'pending')
            self.job(c, 'delivered', delivered_at=NOW - 5)
            self.job(c, 'running', delivered_at=NOW - 5)
            self.job(c, 'success', finished_at=NOW - 5)
        with app.con() as c:
            self.assertFalse(agent_server.sweep_needed(c))
        blocker = sqlite3.connect(app.DB, timeout=1)
        blocker.execute("BEGIN IMMEDIATE")
        self.addCleanup(blocker.close)
        with app.con() as c:  # fremder Schreiber hält die Sperre: lesender Aufruf darf trotzdem nicht warten oder scheitern
            c.execute("PRAGMA busy_timeout=100")
            agent_server.list_jobs(c, 'admin', True)

    def test_every_sweep_condition_is_detected(self):
        cases = {
            'abgelaufen': dict(status='pending', expires_at=NOW - 1),
            'zugestellt ohne Ergebnis': dict(status='delivered', delivered_at=NOW - agent_server.DELIVER_TIMEOUT - 1),
            'laeuft zu lange': dict(status='running', delivered_at=NOW - agent_server.RUNNING_TIMEOUT - 1),
            'Nonce bleibt': dict(status='success', action='abgabe-abschluss', params='{"n":1}', finished_at=NOW - 1),
            'alt': dict(status='success', finished_at=NOW - agent_server.KEEP_FINISHED - 1),
        }
        for name, kw in cases.items():
            with self.subTest(name):
                with app.con() as c:
                    c.execute("DELETE FROM agent_jobs")
                    self.job(c, **kw)
                with app.con() as c:
                    self.assertTrue(agent_server.sweep_needed(c))
                    agent_server.sweep_if_needed(c)
                with app.con() as c:
                    self.assertFalse(agent_server.sweep_needed(c), 'nach sweep() darf nichts mehr fällig sein')

    def test_reboot_offline_marker_is_detected(self):
        with app.con() as c:
            self.job(c, 'success', action='reboot', finished_at=NOW - 20)
            c.execute("UPDATE agents SET last_seen_at=? WHERE device_id=1", (NOW - agent_server.ONLINE_AFTER - 1,))
        with app.con() as c:
            self.assertTrue(agent_server.sweep_needed(c))
            agent_server.sweep_if_needed(c)
        with app.con() as c:
            self.assertFalse(agent_server.sweep_needed(c))


class LockLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (patch.object(app, 'DATA', Path(self.tmp.name)), patch.object(app, 'DB', Path(self.tmp.name) / 'db.sqlite')):
            p.start()
            self.addCleanup(p.stop)
        app.init_db()

    def test_waiting_writer_is_logged_without_parameters(self):
        blocker = sqlite3.connect(app.DB, timeout=1, check_same_thread=False)
        blocker.execute("BEGIN IMMEDIATE")
        threading.Timer(0.4, blocker.rollback).start()
        with patch.object(app, 'LOCK_WAIT_LOG', 0.2), self.assertLogs(app.LOG, 'WARNING') as logs:
            with app.con() as c:
                c.execute("UPDATE devices SET name=? WHERE id=?", ('geheim-name', 1))
        text = '\n'.join(logs.output)
        self.assertIn('Datenbanksperre gewartet', text)
        self.assertIn('UPDATE devices', text)
        self.assertIn('test_lock_diagnostics', text)
        self.assertNotIn('geheim-name', text)
        blocker.close()

    def test_failed_writer_is_logged(self):
        blocker = sqlite3.connect(app.DB, timeout=1)
        blocker.execute("BEGIN IMMEDIATE")
        self.addCleanup(blocker.close)
        with patch.object(app, 'LOCK_WAIT_LOG', 0.1), self.assertLogs(app.LOG, 'WARNING') as logs:
            c = app.con()
            c.execute("PRAGMA busy_timeout=50")
            with self.assertRaises(sqlite3.OperationalError):
                c.execute("DELETE FROM devices")
            c.close()
        self.assertIn('Datenbanksperre gescheitert', '\n'.join(logs.output))

    def test_long_held_transaction_is_logged_with_its_origin(self):
        with patch.object(app, 'LOCK_WAIT_LOG', 0.2), self.assertLogs(app.LOG, 'WARNING') as logs:
            with app.con() as c:
                c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(8,'x','x',1)")
                time.sleep(0.4)
        text = '\n'.join(logs.output)
        self.assertIn('Datenbanksperre gehalten', text)
        self.assertIn('INSERT INTO devices', text)
        self.assertIn('test_long_held_transaction', text)

    def test_fast_writes_and_reads_are_silent(self):
        with patch.object(app, 'LOCK_WAIT_LOG', 5), self.assertNoLogs(app.LOG, 'WARNING'):
            with app.con() as c:
                c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(9,'x','x',1)")
                c.execute("SELECT * FROM devices").fetchall()


if __name__ == '__main__':
    unittest.main()
