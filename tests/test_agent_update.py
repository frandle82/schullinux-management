#!/usr/bin/env python3
"""Zentrale Agent-Updates auf dem Server: Pakete, Freigabe, Staffelung, Pilot, Fehlerstopp, Offline, Meldungen, API, Download."""
import io, json, os, subprocess, tempfile, time, unittest, shutil
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server, agent_update, app

ROOT = Path(__file__).resolve().parents[1]
CAPS = ['heartbeat', 'agent-update', 'agent-restore', 'logout', 'reboot', 'shutdown']


def make_package(directory, kid_holder, version='0.7.0', **kw):
    """Signiertes Paket mit eigenem Testschlüssel (nicht dem echten)."""
    up = agent_update.load_updater()
    key = directory / kw.get('key_file', 'k.pem')
    if not key.exists():
        subprocess.run(['openssl', 'ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key)], check=True, capture_output=True)
        pub = subprocess.run(['openssl', 'ec', '-in', str(key), '-pubout'], check=True, capture_output=True).stdout
        (directory / 'trust').mkdir(exist_ok=True)
        kid_holder['id'] = up.key_id(pub)
        (directory / 'trust' / (kid_holder['id'] + '.pub')).write_bytes(pub)
    files = {n: f'# {n}\n'.encode() for n in ('schullinux-agent', 'schullinux-helper')}
    entries = [{'path': n, 'sha256': __import__('hashlib').sha256(d).hexdigest(), 'size': len(d)} for n, d in sorted(files.items())]
    manifest = {'format': 1, 'product': 'schullinux-agent', 'version': version, 'released': '2026-12-17', 'architectures': ['all'],
                'min_server': kw.get('min_server', '0.13.0'), 'max_server': kw.get('max_server', '0.99.0'), 'min_agent': '0.6.0',
                'requires': ['python3'], 'files': entries, 'total_sha256': up.total_hash(entries), 'key_id': kid_holder['id'],
                **({'revoke_keys': kw['revoke']} if kw.get('revoke') else {})}
    raw = json.dumps(manifest, sort_keys=True).encode()
    sig = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(key)], input=raw, check=True, capture_output=True).stdout
    import tarfile
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as archive:
        for n, d in files.items():
            info = tarfile.TarInfo(n)
            info.size = len(d)
            archive.addfile(info, io.BytesIO(d))
    folder = directory / 'packages' / version
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'manifest.json').write_bytes(raw)
    (folder / 'manifest.sig').write_bytes(sig)
    (folder / 'package.tar.gz').write_bytes(out.getvalue())
    return folder


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['127.0.0.1']}))
        self.base, self.kid, self.now = base, {}, int(time.time())
        make_package(base, self.kid)
        for patcher in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'), patch.object(agent_server, 'CFG', cfg),
                        patch.object(agent_update, 'PACKAGES', base / 'packages'), patch.object(agent_update, 'TRUST_DIRS', [base / 'trust']),
                        patch.object(agent_server, 'clock', lambda: time.time())):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.ACTION_RATE.clear()
        app.init_db()
        with app.con() as c:
            for n in range(1, 11):
                c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (n, f'PC-{n}', f'pc{n}'))
                self.agent(c, n)
        self.admin = self.login('admin', 'SicheresTestpasswort!')
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        self.teacher = self.login('lehrer', 'LehrerPasswort123')

    def agent(self, c, n, version='0.6.0', caps=CAPS, seen=None):
        c.execute("INSERT OR REPLACE INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                  (n, f'fp{n}', 1, seen if seen is not None else int(time.time()), version, json.dumps(caps)))

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        path, _, query = path.partition('?')
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw),
               'HTTP_COOKIE': headers.get('Cookie', ''), 'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
        return result[0], result[1], json.loads(out)

    def login(self, user, password):
        _, headers, data = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': headers['Set-Cookie'], 'X-CSRF-Token': data['csrf']}

    def rescan_approve(self, version='0.7.0'):
        self.assertEqual(self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)[0], '200 OK')
        self.assertEqual(self.call('/api/agent-updates/approve', 'POST', {'version': version}, self.admin)[0], '200 OK')

    def start(self, **data):
        status, _, answer = self.call('/api/agent-updates/start', 'POST', data, self.admin)
        self.assertEqual(status, '200 OK', answer)
        return answer

    def tick(self, offset=0):
        with app.con() as c:
            # Die Uhr springt, die Agenten melden sich weiter (außer denen, die ein Test ausdrücklich lange nicht gesehen hat).
            c.execute('BEGIN IMMEDIATE')
            c.execute('UPDATE agents SET last_seen_at=? WHERE last_seen_at>=?', (self.now + offset, self.now - 10))
            return agent_update.tick(c, app.VERSION, self.now + offset)

    def jobs(self, **where):
        with app.con() as c:
            return [dict(r) for r in c.execute('SELECT * FROM agent_update_jobs ORDER BY device_id')]

    def states(self):
        return {j['device_id']: j['state'] for j in self.jobs()}

    def beat(self, n, report=None, version='0.6.0', caps=CAPS):
        data = {'protocol': 1, 'version': version, 'capabilities': caps, 'wait': 0}
        if report is not None:
            data['update'] = report
        return agent_server.heartbeat(app.con, f'fp{n}', data)


class PackageTest(Case):
    def test_only_verified_and_approved_packages_can_be_distributed(self):
        self.assertEqual(self.call('/api/agent-updates/start', 'POST', {'device_ids': [1]}, self.admin)[0], '400 Bad Request')
        self.assertEqual(self.call('/api/agent-updates/approve', 'POST', {'version': '0.7.0'}, self.admin)[0], '400 Bad Request', 'unbekannt, solange nicht geprüft')
        self.rescan_approve()
        self.assertEqual(self.start(device_ids=[1])['version'], '0.7.0')

    def test_unsigned_tampered_or_foreign_packages_are_not_taken_over(self):
        folder = self.base / 'packages' / '0.7.0'
        (folder / 'manifest.json').write_bytes((folder / 'manifest.json').read_bytes().replace(b'0.7.0', b'0.7.9', 1))
        result = self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)[2]
        self.assertEqual(result['found'], [])
        self.assertTrue(result['problems'])
        with app.con() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM agent_packages').fetchone()[0], 0)

    def test_a_changed_package_after_approval_is_no_longer_served_or_replaced(self):
        self.rescan_approve()
        folder = self.base / 'packages' / '0.7.0'
        (folder / 'manifest.json').write_bytes((folder / 'manifest.json').read_bytes() + b' ')
        with app.con() as c:
            self.assertIsNone(agent_update.package_file(c, '0.7.0', 'manifest.json'))
            self.assertEqual(agent_update.scan(c, app.VERSION)['found'], [])

    def test_a_package_for_another_server_version_is_not_offered(self):
        make_package(self.base, self.kid, '0.8.0', min_server='0.99.0')
        self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        self.call('/api/agent-updates/approve', 'POST', {'version': '0.8.0'}, self.admin)
        with app.con() as c:
            self.assertIsNone(agent_update.latest_approved(c, app.VERSION))

    def test_only_administrators_may_use_the_api(self):
        self.rescan_approve()
        for path, method in (('/api/agent-updates', 'GET'), ('/api/agent-updates/history', 'GET'), ('/api/agent-updates/start', 'POST'),
                             ('/api/agent-updates/approve', 'POST'), ('/api/agent-updates/restore', 'POST'), ('/api/agent-updates/cancel', 'POST')):
            self.assertEqual(self.call(path, method, {'device_ids': [1], 'version': '0.7.0'}, self.teacher)[0], '403 Forbidden', path)
            self.assertEqual(self.call(path, method, {'device_ids': [1]}, {})[0], '403 Forbidden', path)
        no_csrf = {'Cookie': self.admin['Cookie']}
        self.assertEqual(self.call('/api/agent-updates/start', 'POST', {'device_ids': [1]}, no_csrf)[0], '403 Forbidden')


class RolloutTest(Case):
    def setUp(self):
        super().setUp()
        self.rescan_approve()

    def test_at_most_four_devices_run_at_once_and_the_rest_wait(self):
        self.start(device_ids=list(range(1, 11)))
        self.tick()
        states = self.states()
        self.assertEqual(sum(1 for s in states.values() if s == 'downloading'), 4)
        self.assertEqual(sum(1 for s in states.values() if s == 'waiting'), 6)
        self.tick(5)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 4, 'nichts Neues, solange die vier laufen')

    def test_a_finished_device_frees_a_slot(self):
        self.start(device_ids=list(range(1, 11)))
        self.tick()
        first = [d for d, s in self.states().items() if s == 'downloading'][0]
        status, answer = self.beat(first)
        self.assertEqual(answer['commands'][0]['action'], 'agent-update')
        for state in ('verifying', 'installing', 'restarting', 'checking'):
            self.beat(first, {'job': self.jobs()[first - 1]['id'], 'state': state, 'version': '0.7.0'})
        self.beat(first, {'job': self.jobs()[first - 1]['id'], 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.assertEqual(self.states()[first], 'success')
        self.tick(10)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 4)

    def test_the_command_is_delivered_once_and_carries_only_what_the_agent_needs(self):
        self.start(device_ids=[1])
        self.tick()
        _, answer = self.beat(1)
        command = answer['commands'][0]
        self.assertEqual(set(command), {'id', 'action', 'version', 'manifest_sha256', 'server_version'})
        self.assertEqual(self.beat(1)[1]['commands'], [], 'derselbe Auftrag wird nicht noch einmal ausgeliefert')

    def test_success_needs_the_expected_version_in_the_same_report(self):
        self.start(device_ids=[1])
        self.tick()
        self.beat(1)
        job = self.jobs()[0]['id']
        self.beat(1, {'job': job, 'state': 'success', 'version': '0.7.0'}, version='0.6.0')
        self.assertEqual(self.states()[1], 'downloading', 'der alte Agent behauptet Erfolg: nicht geglaubt')
        self.beat(1, {'job': 'f' * 32, 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.assertEqual(self.states()[1], 'downloading', 'fremde Auftrags-ID')
        self.beat(1, {'job': job, 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.assertEqual(self.states()[1], 'success')

    def test_a_queued_job_cannot_be_completed_by_a_forged_report(self):
        self.start(device_ids=list(range(1, 11)))
        waiting = [j for j in self.jobs() if j['state'] == 'waiting'][0]
        self.beat(waiting['device_id'], {'job': waiting['id'], 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.assertEqual(self.states()[waiting['device_id']], 'waiting')

    def test_reports_never_move_a_job_backwards_except_rollback(self):
        self.start(device_ids=[1])
        self.tick()
        self.beat(1)
        job = self.jobs()[0]['id']
        self.beat(1, {'job': job, 'state': 'installing', 'version': '0.7.0'})
        self.beat(1, {'job': job, 'state': 'verifying', 'version': '0.7.0'})
        self.assertEqual(self.states()[1], 'installing')
        self.beat(1, {'job': job, 'state': 'rollback', 'version': '0.7.0', 'error': 'x', 'code': 'health'})
        self.assertEqual(self.states()[1], 'rollback')
        # Ein fehlgeschlagenes Update kann auf die bestätigte Ausgangsversion
        # zurückfallen; der Endzustand ist dann „restored“, aber ohne Fehlerfeld.
        with app.con() as c:
            c.execute("UPDATE agent_update_jobs SET kind='restore',target_version='0.6.0' WHERE id=?", (job,))
        self.beat(1, {'job': job, 'state': 'restored', 'version': '0.6.0'})
        job_row = self.jobs()[0]
        self.assertEqual((job_row['state'], job_row['error_code'], job_row['error']), ('success', '', ''))  # C17-005

    def test_rollback_of_a_failed_update_keeps_its_reason(self):
        self.start(device_ids=[1]); self.tick(); self.beat(1)
        job = self.jobs()[0]['id']
        self.beat(1, {'job': job, 'state': 'restored', 'version': '0.6.0', 'error': 'Der neue Agent hat sich nicht gemeldet', 'code': 'health'})
        row = self.jobs()[0]
        self.assertEqual((row['state'], row['error_code']), ('restored', 'health'))

    def test_pilot_runs_one_device_first_and_waits_for_release(self):
        run = self.start(device_ids=[1, 2, 3, 4], pilot=True)['run']
        self.tick()
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 1)
        self.beat(1)
        job = self.jobs()[0]['id']
        self.beat(1, {'job': job, 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.tick(10)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 0, 'ohne Freigabe geht es nicht weiter')
        with app.con() as c:
            self.assertEqual(c.execute('SELECT state FROM agent_update_runs WHERE id=?', (run,)).fetchone()[0], 'pilot_ok')
        self.assertEqual(self.call('/api/agent-updates/release', 'POST', {'run_id': run}, self.admin)[0], '200 OK')
        self.tick(20)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 3)

    def test_a_failed_pilot_stops_the_rollout(self):
        run = self.start(device_ids=[1, 2, 3], pilot=True)['run']
        self.tick()
        self.beat(1)
        job = self.jobs()[0]['id']
        self.beat(1, {'job': job, 'state': 'failed', 'version': '0.7.0', 'error': 'Signatur', 'code': 'signature'})
        self.tick(10)
        with app.con() as c:
            self.assertEqual(c.execute('SELECT state FROM agent_update_runs WHERE id=?', (run,)).fetchone()[0], 'stopped')
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 0)

    def test_repeated_failures_stop_the_run_automatically(self):
        run = self.start(device_ids=list(range(1, 11)))['run']
        self.tick()
        for n in [d for d, s in self.states().items() if s == 'downloading'][:3]:
            self.beat(n)
            job = [j for j in self.jobs() if j['device_id'] == n][0]['id']
            self.beat(n, {'job': job, 'state': 'failed', 'version': '0.7.0', 'error': 'x', 'code': 'failed'})
        self.tick(10)
        with app.con() as c:
            self.assertEqual(c.execute('SELECT state FROM agent_update_runs WHERE id=?', (run,)).fetchone()[0], 'stopped')
        before = sum(1 for s in self.states().values() if s == 'downloading')
        self.tick(20)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), before, 'angehalten: es werden keine weiteren Geräte versorgt')
        self.assertEqual(self.call('/api/agent-updates/resume', 'POST', {'run_id': run}, self.admin)[0], '200 OK')

    def test_offline_devices_are_queued_and_updated_when_they_return(self):
        with app.con() as c:
            self.agent(c, 5, seen=self.now - 3600)
        self.start(device_ids=[5])
        self.tick()
        self.assertEqual(self.states()[5], 'waiting')
        self.assertEqual({d['device_id']: d['state'] for d in self.call('/api/agent-updates', 'GET', None, self.admin)[2]['devices']}[5], 'offline')
        self.assertEqual(self.jobs()[0]['blocked'], 'Gerät offline')
        with app.con() as c:
            self.agent(c, 5)
        self.tick(5)
        self.assertEqual(self.states()[5], 'downloading')

    def test_jobs_for_devices_that_stay_away_expire(self):
        with app.con() as c:
            self.agent(c, 5, seen=self.now - 3600)
        self.start(device_ids=[5])
        self.tick(8 * 86400)
        job = self.jobs()[0]
        self.assertEqual((job['state'], job['error_code']), ('failed', 'expired'))

    def test_scheduled_updates_start_at_the_planned_time_only(self):
        self.start(device_ids=[1], not_before=self.now + 3600)
        self.tick()
        self.assertEqual(self.states()[1], 'scheduled')
        self.tick(3601)
        self.assertEqual(self.states()[1], 'downloading')
        self.assertEqual(self.call('/api/agent-updates/start', 'POST', {'device_ids': [2], 'not_before': self.now + 200 * 86400}, self.admin)[0], '400 Bad Request')

    def test_running_exams_remote_control_and_other_jobs_defer_the_update(self):
        with app.con() as c:
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices) VALUES('e','x','u','running',1,?,?)", (self.now + 900, json.dumps([1])))
            c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at) VALUES('s','u',2,'steuern',?,?)", (self.now, self.now))
            c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,requested_by,created_at,expires_at,status) VALUES('j','b',3,'reboot','u',?,?,'pending')", (self.now, self.now + 100))
        self.start(device_ids=[1, 2, 3, 4])
        self.tick()
        blocked = {j['device_id']: j['blocked'] for j in self.jobs()}
        self.assertEqual(blocked[1], 'Prüfung läuft')
        self.assertEqual(blocked[2], 'Fernsteuerung läuft')
        self.assertTrue(blocked[3])
        self.assertEqual(self.states(), {1: 'waiting', 2: 'waiting', 3: 'waiting', 4: 'downloading'})

    def test_old_agents_without_the_capability_wait_with_a_clear_reason(self):
        with app.con() as c:
            self.agent(c, 6, caps=['heartbeat'])
        self.start(device_ids=[6])
        self.tick()
        self.assertIn('Installation', self.jobs()[0]['blocked'])

    def test_two_runs_never_update_the_same_device_twice(self):
        self.start(device_ids=[1, 2])
        answer = self.start(device_ids=[1, 2, 3])
        self.assertEqual(sorted(answer['created']), [3])
        self.assertEqual(len(answer['skipped']), 2)

    def test_current_devices_are_skipped_and_all_outdated_selects_only_old_ones(self):
        with app.con() as c:
            self.agent(c, 1, version='0.7.0')
        answer = self.start(all_outdated=True)
        self.assertNotIn(1, answer['created'])
        self.assertEqual(len(answer['created']), 9)

    def test_rooms_can_be_updated_as_a_whole(self):
        with app.con() as c:
            c.execute("INSERT INTO rooms(id,name) VALUES(1,'Raum 1')")
            c.execute("UPDATE devices SET room_id=1 WHERE id IN (2,3)")
        self.assertEqual(sorted(self.start(room_id=1)['created']), [2, 3])

    def test_cancel_only_affects_queued_jobs_and_a_running_update_is_never_aborted(self):
        run = self.start(device_ids=list(range(1, 11)))['run']
        self.tick()
        status, _, answer = self.call('/api/agent-updates/cancel', 'POST', {'run_id': run}, self.admin)
        self.assertEqual(answer['cancelled'], 6)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 4)

    def test_lost_deliveries_are_offered_again_and_finally_given_up(self):
        self.start(device_ids=[1])
        self.tick()
        self.beat(1)
        self.tick(agent_update.DELIVER_ACK + 5)
        self.assertEqual(self.states()[1], 'downloading', 'wieder zugeteilt')
        self.assertEqual(self.jobs()[0]['attempts'], 1)
        for number in range(3):
            self.beat(1)
            self.tick((number + 2) * (agent_update.DELIVER_ACK + 10))
        self.assertEqual(self.jobs()[0]['error_code'], 'no-response')

    def test_a_job_that_hangs_during_installation_times_out(self):
        self.start(device_ids=[1])
        self.tick()
        self.beat(1)
        self.beat(1, {'job': self.jobs()[0]['id'], 'state': 'installing', 'version': '0.7.0'})
        self.tick(agent_update.RUN_TIMEOUT + 60)
        self.assertEqual(self.jobs()[0]['error_code'], 'timeout')

    def test_the_server_restart_keeps_everything_and_continues(self):
        self.start(device_ids=list(range(1, 11)))
        self.tick()
        with app.con() as c:
            self.assertEqual(agent_update.recover(c), 10)
        app.init_db()
        self.tick(5)
        self.assertEqual(sum(1 for s in self.states().values() if s == 'downloading'), 4)

    def test_retry_creates_a_new_job_for_failed_devices_only(self):
        self.start(device_ids=[1, 2])
        self.tick()
        self.beat(1)
        self.beat(1, {'job': self.jobs()[0]['id'], 'state': 'failed', 'version': '0.7.0', 'error': 'x', 'code': 'failed'})
        status, _, answer = self.call('/api/agent-updates/retry', 'POST', {'device_ids': [1, 2]}, self.admin)
        self.assertEqual(answer['created'], [1])

    def test_restore_is_a_job_and_is_delivered_as_restore(self):
        # Die Wiederherstellung kennt die erwartete Zielversion nur nach einem
        # vorher bestätigten Update; das entspricht auch einer vorhandenen
        # lokalen Sicherung auf dem Client.
        self.start(device_ids=[1])
        self.tick()
        job = self.jobs()[0]['id']
        self.beat(1)
        self.beat(1, {'job': job, 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.assertEqual(self.call('/api/agent-updates/restore', 'POST', {'device_ids': [1]}, self.admin)[0], '200 OK')
        self.tick()
        command = self.beat(1)[1]['commands'][0]
        self.assertEqual(command['action'], 'agent-restore')
        restore = next(job for job in self.jobs() if job['kind'] == 'restore')
        self.assertEqual((restore['kind'], restore['target_version']), ('restore', '0.6.0'))
        self.beat(1, {'job': restore['id'], 'state': 'restored', 'version': '0.6.0'}, version='0.6.0')
        restored = next(job for job in self.jobs() if job['kind'] == 'restore')
        self.assertEqual((restored['state'], restored['error'], restored['error_code']), ('success', '', ''))  # C17-005

    def test_restore_with_an_unexpected_agent_version_is_failed(self):
        self.start(device_ids=[1]); self.tick(); update = self.jobs()[0]['id']
        self.beat(1); self.beat(1, {'job': update, 'state': 'success', 'version': '0.7.0'}, version='0.7.0')
        self.call('/api/agent-updates/restore', 'POST', {'device_ids': [1]}, self.admin); self.tick()
        restore = next(job for job in self.jobs() if job['kind'] == 'restore')
        self.beat(1, {'job': restore['id'], 'state': 'restored', 'version': '0.5.0'}, version='0.5.0')
        failed = next(job for job in self.jobs() if job['kind'] == 'restore')
        self.assertEqual((failed['state'], failed['error_code']), ('failed', 'version'))

    def test_overview_reports_counts_and_versions_and_history_is_kept(self):
        with app.con() as c:
            self.agent(c, 1, version='0.7.0')
            self.agent(c, 2, seen=self.now - 3600)
        data = self.call('/api/agent-updates', 'GET', None, self.admin)[2]
        self.assertEqual(data['available'], '0.7.0')
        self.assertEqual((data['summary']['total'], data['summary']['current'], data['summary']['outdated'], data['summary']['offline']), (10, 1, 9, 1))
        self.start(device_ids=[3])
        self.assertEqual(len(self.call('/api/agent-updates/history', 'GET', None, self.admin)[2]['history']), 1)

    def test_the_audit_log_records_start_and_approval_without_package_contents(self):
        self.start(device_ids=[1])
        actions = [e['action'] for e in self.call('/api/audit', 'GET', None, self.admin)[2]['entries']]
        self.assertIn('agent_update_start', actions)
        self.assertIn('agent_paket_freigeben', actions)

    def test_report_validation_rejects_garbage_without_error(self):
        for bad in ({'job': 'x', 'state': 'success'}, {'job': 'a' * 32, 'state': 'hacked'}, {'job': 'a' * 32, 'state': 'failed', 'error': 'x' * 1000},
                    {'job': 'a' * 32, 'state': 'failed', 'code': 'Bad Code!'}, 'text', 5):
            self.assertEqual(self.beat(1, bad)[0], 400, bad)


class DownloadTest(Case):
    """Der Handler wird ohne TLS gegen eine Attrappe getestet; entscheidend ist die Zugriffsprüfung."""

    def setUp(self):
        super().setUp()
        self.rescan_approve()

    def get(self, n, name, version='0.7.0'):
        class Conn:
            def getpeercert(s, binary_form=False):
                return f'fp{n}'.encode()
        sent = {}

        class Handler(agent_server.Handler):
            def __init__(s):
                s.path = f'/v1/update/{version}/{name}'
                s.connection = Conn()
                s.server = type('S', (), {'connect_db': staticmethod(app.con)})()
                s.wfile = io.BytesIO()

            def send_response(s, code, *a):
                sent['code'] = code

            def send_header(s, *a):
                pass

            def end_headers(s):
                pass
        with patch.object(agent_server, 'fingerprint', lambda der: der.decode()):
            handler = Handler()
            handler.do_GET()
        return sent['code'], handler.wfile.getvalue()

    def test_only_the_assigned_agent_gets_the_package_and_only_after_delivery(self):
        self.start(device_ids=[1])
        self.assertEqual(self.get(1, 'manifest.json')[0], 404, 'noch nicht zugestellt')
        self.tick()
        self.beat(1)
        code, raw = self.get(1, 'manifest.json')
        self.assertEqual(code, 200)
        self.assertEqual(raw, (self.base / 'packages/0.7.0/manifest.json').read_bytes())
        self.assertEqual(self.get(2, 'manifest.json')[0], 404, 'anderes Gerät ohne Auftrag')
        self.assertEqual(self.get(1, 'manifest.json', '0.9.9')[0], 404, 'andere Version')
        self.assertEqual(self.get(99, 'manifest.json')[0], 403, 'unbekanntes Zertifikat')

    def test_nothing_else_can_be_requested(self):
        self.start(device_ids=[1])
        self.tick()
        self.beat(1)
        for name in ('../app.py', 'k.pem', 'manifest.json/../x'):
            self.assertEqual(self.get(1, name)[0], 404)


class RevokedKeyTest(Case):
    """Befund N4: Der Server verteilt keine Pakete, deren Signaturschlüssel ein anderes geprüftes Paket widerruft."""

    def test_packages_of_a_revoked_key_are_neither_imported_nor_approvable(self):
        old_key = self.kid['id']
        new_kid = {}
        make_package(self.base, new_kid, '0.8.0', key_file='k2.pem', revoke=[old_key])
        result = self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        self.assertEqual(result[0], '200 OK')
        with app.con() as c:
            versions = {r['version']: r['status'] for r in c.execute('SELECT version,status FROM agent_packages')}
        self.assertIn('0.8.0', versions, 'das widerrufende Paket (neuer Schlüssel) wird übernommen')
        self.assertNotIn('0.7.0', versions, 'das mit dem widerrufenen Schlüssel signierte Paket nicht')
        self.assertEqual(self.call('/api/agent-updates/approve', 'POST', {'version': '0.7.0'}, self.admin)[0], '400 Bad Request')

    def test_an_already_approved_package_of_a_later_revoked_key_is_withdrawn(self):
        self.rescan_approve('0.7.0')
        make_package(self.base, {}, '0.8.0', key_file='k2.pem', revoke=[self.kid['id']])
        self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        with app.con() as c:
            status = c.execute("SELECT status FROM agent_packages WHERE version='0.7.0'").fetchone()['status']
            self.assertEqual(status, 'revoked')
            self.assertIsNone(agent_update.latest_approved(c, app.VERSION))

    def test_a_revocation_stays_when_the_revoking_package_is_removed(self):
        """C17-031: Ohne das widerrufende Paket darf der widerrufene Schlüssel nicht wieder gelten."""
        old_key = self.kid['id']
        folder = make_package(self.base, {}, '0.8.0', key_file='k2.pem', revoke=[old_key])
        self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        shutil.rmtree(folder)
        make_package(self.base, self.kid, '0.9.0')
        self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        with app.con() as c:
            versions = {r['version'] for r in c.execute("SELECT version FROM agent_packages WHERE status<>'revoked'")}
        self.assertNotIn('0.9.0', versions)
        self.assertEqual(self.call('/api/agent-updates/approve', 'POST', {'version': '0.9.0'}, self.admin)[0], '400 Bad Request')

    def test_a_package_cannot_revoke_its_own_key(self):
        make_package(self.base, self.kid, '0.8.0', revoke=[self.kid['id']])
        self.call('/api/agent-updates/rescan', 'POST', {}, self.admin)
        with app.con() as c:
            self.assertEqual({r['version'] for r in c.execute('SELECT version FROM agent_packages')}, {'0.7.0', '0.8.0'})


if __name__ == '__main__':
    unittest.main()
