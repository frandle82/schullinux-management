#!/usr/bin/env python3
"""Systemzustand (0.15.0, docs/SERVER_MONITORING.md): /proc-Auswertung mit einem nachgebauten /proc, Rechte, Datenschutz, Ereignisweckung.
Kein echtes Linux nötig: die Quelle ist über SCHULLINUX_PROC/sysmon.PROC ersetzbar."""
import io, json, os, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server
import app
import sysmon

MEMINFO = "MemTotal:        4000000 kB\nMemFree:          500000 kB\nMemAvailable:    1000000 kB\nSwapTotal:       2000000 kB\nSwapFree:        1500000 kB\n"
NETDEV = ("Inter-|   Receive                                                |  Transmit\n face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
          "    lo:    5000      10    0    0    0     0          0         0     5000      10    0    0    0     0       0          0\n"
          "  eth0:  %d     100    0    0    0     0          0         0   %d     100    0    0    0     0       0          0\n")


def fake_proc(base, busy, idle, rx, tx):
    (base / 'net').mkdir(parents=True, exist_ok=True)
    (base / 'self').mkdir(exist_ok=True)
    (base / 'stat').write_text(f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1 1 1 1 0 0 0 0 0 0\n")
    (base / 'meminfo').write_text(MEMINFO)
    (base / 'net' / 'dev').write_text(NETDEV % (rx, tx))
    (base / 'uptime').write_text("3600.50 7000.00\n")
    (base / 'self' / 'status').write_text("Name:\tpython\nVmRSS:\t   51200 kB\nThreads:\t7\n")


class SystemTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.proc = base / 'proc'
        self.proc.mkdir()
        fake_proc(self.proc, 100, 900, 1000, 2000)
        for patcher in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'), patch.object(sysmon, 'PROC', self.proc),
                        patch.object(sysmon, 'service_active', lambda name: 'active'), patch.object(sysmon, 'MIN_RATE_WINDOW', 0.0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        sysmon.LAST.update(cpu=None, net=None)
        sysmon.SERVICE_CACHE.update(at=0.0, value={})
        app.init_db()
        self.admin = self.login('admin', 'SicheresTestpasswort!')
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        self.teacher = self.login('lehrer', 'LehrerPasswort123')

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': '', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
        return result[0], json.loads(out)

    def login(self, user, password):
        env = {'REQUEST_METHOD': 'POST', 'PATH_INFO': '/api/login', 'QUERY_STRING': '', 'wsgi.input': io.BytesIO(json.dumps({'username': user, 'password': password}).encode()),
               'CONTENT_LENGTH': str(len(json.dumps({'username': user, 'password': password})))}
        result = []
        out = json.loads(b''.join(app.application(env, lambda s, h: result.extend([s, dict(h)]))))
        return {'Cookie': result[1]['Set-Cookie'], 'X-CSRF-Token': out['csrf']}

    def test_only_administrators_may_read_the_system_state(self):
        self.assertEqual(self.call('/api/system')[0].split()[0], '403')
        self.assertEqual(self.call('/api/system', headers=self.teacher)[0].split()[0], '403')
        status, data = self.call('/api/system', headers=self.admin)
        self.assertEqual(status, '200 OK')
        self.assertEqual(data['version']['server'], app.VERSION)

    def test_rates_come_from_the_difference_of_two_readings(self):
        first = sysmon.snapshot(app.con, agent_server, app.DATA, app.DB, app.VERSION)
        self.assertEqual(first['arbeitsspeicher']['percent'], 75.0)  # 3 von 4 GB belegt (MemAvailable)
        self.assertEqual(first['arbeitsspeicher']['swap_used'], 500000 * 1024)
        self.assertEqual(first['prozess'], {'rss': 51200 * 1024, 'threads': 7, 'open_files': None})
        self.assertEqual(first['netzwerk']['interfaces'], [{'name': 'eth0', 'rx_bytes': 1000, 'tx_bytes': 2000}])  # lo zählt nicht
        self.assertEqual(first['version']['laufzeit_s'], 3600)
        time.sleep(0.05)
        fake_proc(self.proc, 600, 1400, 51000, 22000)  # +500 belegt, +500 frei -> 50 %
        second = sysmon.snapshot(app.con, agent_server, app.DATA, app.DB, app.VERSION)
        self.assertEqual(second['cpu']['percent'], 50.0)
        self.assertGreater(second['netzwerk']['rx_rate'], 0)
        self.assertGreater(second['netzwerk']['tx_rate'], 0)
        self.assertEqual(second['netzwerk']['rx_bytes'], 51000)

    def test_missing_sources_are_reported_as_unknown_never_invented(self):
        with patch.object(sysmon, 'PROC', self.proc / 'gibt-es-nicht'):
            state = sysmon.snapshot(app.con, agent_server, app.DATA, app.DB, app.VERSION)
        self.assertIsNone(state['cpu']['percent'])
        self.assertIsNone(state['arbeitsspeicher']['total'])
        self.assertIsNone(state['netzwerk']['rx_rate'])
        self.assertEqual(state['netzwerk']['interfaces'], [])

    def test_agents_jobs_live_and_services_are_counted(self):
        now = int(time.time())
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'A','a',1),(2,'B','b',1),(3,'C','c',1)")
            for device, seen, status in ((1, now, 'active'), (2, now - 1000, 'active'), (3, now, 'revoked')):
                c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities,status) VALUES(?,?,?,?,?,?,?)",
                          (device, f'fp{device}', 1, seen, '0.14.1', '[]', status))
            c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,requested_by,created_at,expires_at,status) VALUES('j1','b',1,'message','x',?,?,'pending')", (now - 30, now + 90))
            c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at) VALUES('s1','lehrer',1,'ansehen',?,?)", (now, now))
        state = sysmon.snapshot(app.con, agent_server, app.DATA, app.DB, app.VERSION, extra_services=('veyon',))
        self.assertEqual((state['agenten']['verbunden'], state['agenten']['getrennt'], state['agenten']['gesperrt']), (1, 1, 1))
        self.assertEqual(state['agenten']['versionen'], {'0.14.1': 3})
        self.assertEqual(state['auftraege']['offen']['pending'], 1)
        self.assertGreaterEqual(state['auftraege']['aeltester_offener_s'], 30)
        self.assertEqual(state['live']['ansehen'], 1)
        self.assertEqual(state['dienste'], {'schullinux': 'active', 'nginx': 'active', 'veyon': 'active'})

    def test_service_states_are_cached(self):
        calls = []
        with patch.object(sysmon, 'service_active', lambda name: calls.append(name) or 'active'):
            sysmon.service_state()
            sysmon.service_state()
        self.assertEqual(calls, ['schullinux', 'nginx'])

    def test_no_secrets_or_personal_data_in_the_state(self):
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'Schüler-PC','10.1.2.3',1)")
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities,report) VALUES(1,'GEHEIMER-FINGERABDRUCK',1,?,'0.14.1','[]',?)",
                      (int(time.time()), json.dumps({'user': 'max.mustermann'})))
        text = json.dumps(sysmon.snapshot(app.con, agent_server, app.DATA, app.DB, app.VERSION))
        for forbidden in ('GEHEIMER-FINGERABDRUCK', 'max.mustermann', '10.1.2.3', 'Schüler-PC', 'password', 'csrf'):
            self.assertNotIn(forbidden, text)

    def test_activity_counter_counts_running_transfers(self):
        seen = []
        with sysmon.activity('upload'):
            seen.append(sysmon.activity_counts().get('upload'))
        seen.append(sysmon.activity_counts().get('upload'))
        self.assertEqual(seen, [1, 0])


class WakeTest(unittest.TestCase):
    def test_notify_wakes_only_the_listed_devices(self):
        one, two = agent_server.wake_event(9001), agent_server.wake_event(9002)
        one.clear(), two.clear()
        agent_server.notify([9001])
        self.assertTrue(one.is_set())
        self.assertFalse(two.is_set())
        agent_server.notify([])
        self.assertFalse(two.is_set())
        agent_server.notify()
        self.assertTrue(two.is_set())

    def test_condition_waiters_are_woken_by_every_notify(self):
        woken = []

        def wait():
            with agent_server.CHANGED:
                woken.append(agent_server.CHANGED.wait(5))
        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.1)
        agent_server.notify([])
        thread.join(5)
        self.assertEqual(woken, [True])


if __name__ == '__main__':
    unittest.main()
