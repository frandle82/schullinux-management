#!/usr/bin/env python3
"""Prüfungsabschluss 0.17.0: Abschluss-ID, Sperre, Wiederholung, Bestätigung, Aufbewahrung, Neustart."""
import hashlib, json, os, sys, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
from apiharness import ApiCase, app
import exams_close, storage, transfers
REAL_AGENT_RESULTS = exams_close._agent_results  # ClosureCase ersetzt sie


class StartMessageTest(ApiCase):
    """C17-028: Die Prüfungskarte liest offene Nachrichtenaufträge nach, statt sie als Fehlschlag zu zeigen."""

    def setUp(self):
        super().setUp()
        self.exam = hexid(828)
        with app.con() as c:
            c.execute("DELETE FROM exams WHERE id=?", (self.exam,))
            c.execute("DELETE FROM agent_jobs WHERE id LIKE 'c28-%'")

    def add(self, statuses):
        now = int(time.time())
        entries = [{'id': 8280 + i, 'ok': None, 'via': 'agent', 'job': f'c28-{i}', 'status': 'pending'} for i in range(len(statuses))]
        with app.con() as c:
            for i, status in enumerate(statuses):
                c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,params,requested_by,created_at,expires_at,status,finished_at) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?)", (f'c28-{i}', 'b', 8280 + i, 'message', '{}', 'admin', now, now + 120, status,
                                                        None if status in ('pending', 'delivered', 'running') else now))
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)",
                      (self.exam, 'C28', 'admin', 'running', now, now + 600, '[]', json.dumps({'start': {'message_results': entries}})))

    def shown(self):
        with app.con() as c:
            rows = c.execute("SELECT * FROM exams WHERE id=?", (self.exam,)).fetchall()
        return [e['ok'] for e in json.loads(app.exam_resolve_messages(rows)[0]['results'])['start']['message_results']]

    def stored(self):
        with app.con() as c:
            row = c.execute("SELECT results FROM exams WHERE id=?", (self.exam,)).fetchone()
        return [e['ok'] for e in json.loads(row[0])['start']['message_results']]

    def test_resolves_lock_jobs_from_exam_end(self):
        self.add(['failed', 'success'])
        with app.con() as c:
            entries = json.loads(c.execute("SELECT results FROM exams WHERE id=?", (self.exam,)).fetchone()[0])['start']['message_results']
            c.execute("UPDATE exams SET status='ended',results=? WHERE id=?", (json.dumps({'end': {'lock_results': entries}}), self.exam))
            rows = c.execute("SELECT * FROM exams WHERE id=?", (self.exam,)).fetchall()
        self.assertEqual([e['ok'] for e in json.loads(app.exam_resolve_messages(rows)[0]['results'])['end']['lock_results']], [False, True])

    def test_resolves_from_job_state(self):
        self.add(['success', 'failed', 'expired', 'pending', 'unknown'])
        self.assertEqual(self.shown(), [True, False, False, None, False])
        self.assertEqual(self.stored(), [True, False, False, None, None])  # unklar bleibt nachlesbar

    def test_result_survives_removed_job(self):
        self.add(['success'])
        self.shown()
        with app.con() as c:
            c.execute("DELETE FROM agent_jobs WHERE id LIKE 'c28-%'")
        self.assertEqual(self.shown(), [True])


def sha(b):
    return hashlib.sha256(b).hexdigest()


def hexid(n):
    return f'{n:032x}'


class ClosureCase(ApiCase):
    def setUp(self):
        super().setUp()
        self.calls, self.nonces, self.files, self.mode, self.report_override = [], {}, {}, {}, {}
        self.supported, self.reset = set(), {}
        self.devs = [self.device(7001), self.device(7002)]
        for d in self.devs:
            self.files[d['id']] = {'a.txt': b'hello ' + str(d['id']).encode()}
            self.mode[d['id']] = 'good'
        with app.con() as c:
            c.execute("DELETE FROM exam_closures")
            c.execute("DELETE FROM exam_device_starts")
            c.execute("DELETE FROM exams WHERE id LIKE '0000%'")
        for target, fake in (('device_action', lambda u, d, a, p: self.calls.append(a) or []), ('selected_devices', lambda ids: [d for d in self.devs if d['id'] in ids]),
                             ('exam_supported', lambda c: set(self.supported)), ('exam_agent_jobs', self.agent_job), ('fetch_manifest_raw', lambda host, work, did: self.raw(did)),
                             ('gather_manifests', self.legacy), ('collect_from_device', self.collect)):
            p = patch.object(app, target, fake)
            p.start()
            self.addCleanup(p.stop)
        for target, fake in (('_agent_results', self.agent_results), ('SLEEP', lambda s: time.sleep(0.01))):
            p = patch.object(exams_close, target, fake)
            p.start()
            self.addCleanup(p.stop)

    def agent_job(self, username, batch, pairs):
        self.original = {}
        for did, params in pairs:
            self.nonces[did] = params['closure']
        return {did: f'job{did}' for did, _ in pairs}

    def raw(self, did):
        mode, files = self.mode[did], self.files[did]
        m = {'version': 1, 'written_at': int(time.time()), 'complete': mode != 'incomplete', 'files': [{'name': n, 'size': len(b), 'sha256': sha(b)} for n, b in files.items()]}
        if self.reset.get(did, 0) is not None:
            m['reset_at'] = self.reset.get(did, 0)
        if mode in ('good', 'incomplete', 'tamper'):
            m['closure'] = sha(self.nonces[did].encode('ascii'))
        elif mode == 'wrong':
            m['closure'] = sha(b'alte-nonce')
        data = json.dumps(m).encode()
        self.original = getattr(self, 'original', {})
        self.original[did] = self.original.get(did) or data
        return data + b' ' if mode == 'tamper' else data   # Leerzeichen am Ende: gültiges JSON, aber anderer Hash als gemeldet

    def agent_results(self, c, jobs, wait):
        out = {}
        for did, job in jobs.items():
            self.raw(did)
            out[job] = ('success', {'closure_ok': True, 'manifest_sha256': self.report_override.get(did, sha(self.original[did])), 'complete': self.mode[did] != 'incomplete'})
        return out

    def legacy(self, devices, work, ctx):
        return {x['id']: (app.parse_manifest(self.raw_legacy(x['id'])), 'complete', []) for x in devices}

    def raw_legacy(self, did):
        files = self.files[did]
        return json.dumps({'version': 1, 'reset_at': 0, 'written_at': int(time.time()), 'complete': True, 'files': [{'name': n, 'size': len(b), 'sha256': sha(b)} for n, b in files.items()]}).encode()

    def collect(self, device, target):
        received = []
        for n, (name, data) in enumerate(self.files[device['id']].items()):
            path = target / f"{device['id']}-{n}"
            path.write_bytes(data)
            received.append((name, path))
        return received, [], []

    def exam(self, eid='0000000000000000000000000000ee01', devices=(7001, 7002), auto=None):
        results = {'start': {'files': [], **({'auto_end': auto} if auto else {})}}
        with app.con() as c:
            c.execute("DELETE FROM exams WHERE id=?", (eid,))
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)", (eid, 'Klausur', 'admin', 'running', 1, 2, json.dumps(list(devices)), json.dumps(results)))
            return c.execute("SELECT * FROM exams WHERE id=?", (eid,)).fetchone()

    def end(self, row, lock=True):
        return app.finish_exam({'username': 'admin'}, {'collect': True, 'lock': lock}, row)

    def view(self, eid='0000000000000000000000000000ee01'):
        return exams_close.view(eid)

    def states(self, eid='0000000000000000000000000000ee01'):
        return {d['device_id']: d['state'] for d in self.view(eid)['devices']}


class DurableArchiveTest(ClosureCase):
    """C17-032: Archive liegen vor dem Erfolgseintrag auf dem Datenträger; beschädigte gelten nicht als gesichert."""

    def damage(self):
        self.supported = {7001, 7002}
        self.end(self.exam())
        aid = self.view()['archive_id']
        (app.DATA / 'collections' / f'{aid}.zip').write_bytes(b'')  # Zustand nach dem Stromausfall
        return aid

    def check(self):
        with app.con() as c:
            exams = exams_close.check_archives(c, app.DATA / 'collections')
        for exam in exams:
            app.mark_exam(exam, exams_close.view(exam))
        return exams

    def test_publish_syncs_file_then_directory(self):
        order, real_sync, real_replace = [], os.fsync, os.replace
        with patch.object(os, 'fsync', lambda fd: (order.append('fsync'), real_sync(fd))), \
             patch.object(os, 'replace', lambda a, b: (order.append('replace'), real_replace(a, b))):
            self.supported = {7001, 7002}
            self.end(self.exam())
        start = order.index('replace')
        self.assertEqual(order[start - 1:start + 2], ['fsync', 'replace', 'fsync'])

    def test_damaged_archive_is_not_secured_and_can_be_collected_again(self):
        aid = self.damage()
        eid = '0000000000000000000000000000ee01'
        with app.con() as c:
            self.assertTrue(exams_close.exam_secured(c, eid))
        self.assertEqual(self.check(), [eid])
        self.assertEqual(self.states(), {7001: 'fehler', 7002: 'fehler'})
        self.assertIn('erneut einsammeln', self.view()['devices'][0]['error'])
        with app.con() as c:
            self.assertFalse(exams_close.exam_secured(c, eid))
            results = json.loads(c.execute("SELECT results FROM exams WHERE id=?", (eid,)).fetchone()[0])
            self.assertEqual(c.execute("SELECT status FROM archive_meta WHERE id=?", (aid,)).fetchone()[0], 'beschaedigt')
        self.assertEqual([r['ok'] for r in results['end']['collection']['results']], [False, False])
        self.assertEqual(self.check(), [])  # nur einmal
        app.exams_close.recollect({'username': 'admin'}, eid, None, True)
        for _ in range(500):
            if self.view()['state'] not in exams_close.OPEN_STATES:
                break
            time.sleep(0.01)
        self.assertEqual(self.states(), {7001: 'ok', 7002: 'ok'})

    def test_plain_collection_is_marked_and_download_refused(self):
        aid = hexid(0x3201)
        path = app.DATA / 'collections' / f'{aid}.zip'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'')
        with app.con() as c:
            c.execute("DELETE FROM transfers WHERE id=?", (aid,))
            c.execute("DELETE FROM archive_meta WHERE id=?", (aid,))
            c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)", (aid, '2026-12-21T00:00:00+00:00', 'admin', 'collect', 'abgaben.zip', 'completed',
                                                                  json.dumps([{'id': 7001, 'name': 'a', 'ok': True}])))
        url, head = f'/api/files/collections/{aid}.zip', self.login()
        self.assertEqual(self.call(url, headers=head)[0], '409 Conflict')
        self.check()
        path.write_bytes(b'x' * 100)  # auch ein markiertes, nicht leeres Archiv wird nicht ausgeliefert
        self.assertEqual(self.call(url, headers=head)[0], '409 Conflict')
        with app.con() as c:
            row = c.execute("SELECT status,details FROM transfers WHERE id=?", (aid,)).fetchone()
        self.assertEqual((row[0], json.loads(row[1])[0]['ok']), ('partial', False))

    def test_intact_and_removed_archives_stay_untouched(self):
        self.supported = {7001, 7002}
        self.end(self.exam())
        self.assertEqual(self.check(), [])
        (app.DATA / 'collections' / f"{self.view()['archive_id']}.zip").unlink()  # Aufbewahrungsfrist
        self.assertEqual(self.check(), [])
        self.assertEqual(self.states(), {7001: 'ok', 7002: 'ok'})


class ClosureFlowTest(ClosureCase):
    def test_nonce_device_is_ok_and_legacy_device_at_most_unverified(self):
        self.supported = {7001}
        row = self.end(self.exam())
        self.assertEqual(self.states(), {7001: 'ok', 7002: 'unverifiziert'})
        v = self.view()
        self.assertEqual((v['state'], v['attempt'], v['summary']['ok'], v['summary']['unverifiziert'], v['summary']['expected']), ('partial', 1, 1, 1, 2))
        self.assertEqual(self.calls, ['nachricht', 'sperren'])
        self.assertEqual(row['status'], 'ended')
        self.assertTrue((app.DATA / 'collections' / f"{v['archive_id']}.zip").is_file())
        with app.con() as c:
            self.assertEqual(c.execute("SELECT kind,priority FROM transfer_jobs WHERE exam_closure_id=?", (v['id'],)).fetchone()[:], ('exam_collect', 0))

    def test_only_hash_of_nonce_is_stored(self):
        self.supported = {7001}
        self.end(self.exam())
        nonce = self.nonces[7001]
        self.assertEqual(len(bytes.fromhex(nonce)), 16)
        with app.con() as c:
            h = c.execute("SELECT nonce_hash FROM exam_closure_devices WHERE device_id=7001").fetchone()[0]
            dump = json.dumps([list(r) for r in c.execute("SELECT * FROM exam_closure_devices")] + [list(r) for r in c.execute("SELECT * FROM audit")] + [list(r) for r in c.execute("SELECT * FROM exam_closures")])
        self.assertEqual(h, sha(nonce.encode('ascii')))
        self.assertNotIn(nonce, dump)

    def test_wrong_old_or_missing_closure_id_is_never_ok(self):
        for mode in ('wrong', 'tamper', 'incomplete'):
            with self.subTest(mode=mode):
                self.mode[7001], self.supported = mode, {7001}
                self.report_override.clear()
                self.end(self.exam())
                state = self.states()[7001]
                self.assertNotEqual(state, 'ok')
                self.assertEqual(state, {'wrong': 'unvollstaendig', 'tamper': 'fehler', 'incomplete': 'unvollstaendig'}[mode])
                with app.con() as c:
                    c.execute("DELETE FROM exam_closures WHERE exam_id='0000000000000000000000000000ee01'")

    def test_manifest_without_closure_key_is_not_ok(self):
        self.mode[7001], self.supported = 'none', {7001}
        self.end(self.exam())
        self.assertEqual(self.states()[7001], 'unvollstaendig', 'Manifest ohne Abschluss-ID gilt als nicht erneuert')

    def test_profile_reset_during_exam_never_counts_as_complete(self):
        # C17-024: frisches Profil nach Neustart, leerer Abgabeordner, gültige Abschluss-ID
        self.supported, self.files[7001] = {7001, 7002}, {}
        self.reset[7001] = int(time.time())
        self.end(self.exam())
        self.assertEqual(self.states(), {7001: 'unvollstaendig', 7002: 'ok'})
        with app.con() as c:
            self.assertFalse(exams_close.exam_secured(c, '0000000000000000000000000000ee01'))
            error = exams_close.view_c(c, '0000000000000000000000000000ee01')['devices'][0]['error']
        self.assertIn('schulprofil abgaben', error)

    def test_profile_reset_before_exam_and_unknown_state(self):
        self.supported = {7001, 7002}
        self.reset = {7001: int(time.time()) - 86400, 7002: None}
        eid = self.exam()['id']
        with app.con() as c:
            c.execute("UPDATE exams SET started_at=? WHERE id=?", (int(time.time()) - 60, eid))
            row = c.execute("SELECT * FROM exams WHERE id=?", (eid,)).fetchone()
        self.end(row)
        self.assertEqual(self.states(), {7001: 'ok', 7002: 'unverifiziert'})

    def test_file_checksum_mismatch_is_error(self):
        self.supported = {7001, 7002}
        original = self.collect
        def corrupt(device, target):
            received, s, f = original(device, target)
            if device['id'] == 7001:
                received[0][1].write_bytes(b'manipuliert')
            return received, s, f
        with patch.object(app, 'collect_from_device', corrupt):
            self.end(self.exam())
        self.assertEqual(self.states(), {7001: 'fehler', 7002: 'ok'})

    def test_legacy_client_never_gets_ok(self):
        self.supported = set()
        self.end(self.exam())
        self.assertEqual(set(self.states().values()), {'unverifiziert'})

    def test_lock_happens_even_if_transfer_cannot_start(self):
        with patch.object(transfers, 'submit', side_effect=OSError('kein Platz')):
            with self.assertRaises(OSError):
                self.end(self.exam())
        self.assertEqual(self.calls, ['nachricht', 'sperren'])
        self.assertEqual(self.view()['state'], 'failed')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT status FROM exams WHERE id='0000000000000000000000000000ee01'").fetchone()[0], 'running')

    def test_all_lanes_busy_fails_after_wait_with_lock_already_done(self):
        taken = dict(transfers._USED)
        transfers._USED['exam'] = 4
        try:
            with patch.object(transfers, 'EXAM_LANE_WAIT', -1), patch.object(exams_close, 'JOB_WAIT', 0.2):
                with self.assertRaises(exams_close.ClosureFailed) as ctx:
                    self.end(self.exam())
        finally:
            transfers._USED.update(taken)
        self.assertIn('Übertragungsplatz', str(ctx.exception))
        self.assertEqual(self.calls, ['nachricht', 'sperren'])
        v = self.view()
        self.assertEqual(v['state'], 'failed')
        self.assertEqual(self.states(), {7001: 'fehler', 7002: 'fehler'})
        with app.con() as c:
            self.assertEqual(c.execute("SELECT status FROM exams WHERE id='0000000000000000000000000000ee01'").fetchone()[0], 'running')

    def test_save_phase_waits_and_is_never_counted_as_saved(self):
        slept = []
        with patch.object(exams_close, 'SLEEP', lambda s: slept.append(s)):
            app.finish_exam({'username': 'admin'}, {'collect': True, 'lock': True, 'save_seconds': 30}, self.exam())
        self.assertIn(30, slept)
        self.assertEqual(self.calls, ['nachricht', 'sperren'])
        self.assertEqual(set(self.states().values()), {'unverifiziert'}, 'ohne Abschluss-ID nie ok, egal was gespeichert wurde')


class NothingSecuredTest(ClosureCase):
    EXAM = '0000000000000000000000000000ee01'

    def status(self):
        with app.con() as c:
            return c.execute("SELECT status FROM exams WHERE id=?", (self.EXAM,)).fetchone()[0]

    def unreachable(self, device, target):
        raise app.SftpLost('Connection closed')

    def test_all_devices_fail_leaves_exam_running_without_archive(self):
        before = set((app.DATA / 'collections').glob('*.zip'))
        row = self.exam()
        with patch.object(app, 'collect_from_device', self.unreachable):
            with self.assertRaises(exams_close.ClosureFailed) as ctx:
                self.end(row)
        self.assertIn('kein Archiv', str(ctx.exception))
        v = self.view()
        self.assertEqual((v['state'], v['archive_id']), ('failed', None))
        self.assertEqual(self.states(), {7001: 'fehler', 7002: 'fehler'})
        self.assertIn('Connection closed', v['devices'][0]['error'])
        self.assertEqual(self.status(), 'running')
        self.assertEqual(set((app.DATA / 'collections').glob('*.zip')), before)
        self.end(row)   # erneutes Beenden sammelt ein und schließt die Prüfung
        self.assertEqual((self.status(), self.view()['attempt']), ('ended', 2))

    def test_one_reachable_device_is_enough_for_an_archive(self):
        original = self.collect
        def half(device, target):
            return self.unreachable(device, target) if device['id'] == 7001 else original(device, target)
        with patch.object(app, 'collect_from_device', half):
            self.end(self.exam())
        self.assertEqual((self.view()['state'], self.status()), ('partial', 'ended'))

    def test_reached_device_with_empty_folder_counts_as_collected(self):
        self.supported = {7001, 7002}
        self.files = {7001: {}, 7002: {}}
        self.end(self.exam())
        self.assertEqual((self.view()['state'], self.status()), ('done', 'ended'))


class ClosureRestartTest(ClosureCase):
    def test_existing_closure_row_prevents_second_automatic_end(self):
        row = self.exam(auto={'collect': True, 'lock': True})
        with app.con() as c:
            c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at) VALUES('unk1','0000000000000000000000000000ee01',1,'unknown',1)")
        app.end_due_exams(row['ends_at'] + 100)
        self.assertEqual(self.calls, [])

    def test_open_closure_blocks_second_end(self):
        row = self.exam()
        with app.con() as c:
            c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at) VALUES('open1','0000000000000000000000000000ee01',1,'messaging',1)")
        with self.assertRaises(ValueError):
            app.claim_exam('0000000000000000000000000000ee01')
        with self.assertRaises(exams_close.ClosureBusy):
            self.end(row)
        self.assertEqual(self.calls, [])

    def test_reconcile_before_recover_leaves_no_open_device_row(self):
        """C17-025: Der Abgleich läuft beim Start vor exams_close.recover; die Gerätezeile darf nicht auf 'fetched' stehen bleiben."""
        self.exam()
        with app.con() as c:
            c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at,boot_id) VALUES('o2','0000000000000000000000000000ee01',1,'collecting',1,'alt')")
            c.execute("INSERT INTO exam_closure_devices(closure_id,seq,device_id,device_name,state) VALUES('o2',0,7001,'PC-7001','fetched')")
            storage.reconcile(c, transfers.BOOT_ID)
            exams_close.recover(c)
            c.commit()
        self.assertEqual(self.states(), {7001: 'unknown'})

    def test_restart_marks_open_closures_unknown_without_retry(self):
        row = self.exam()
        with app.con() as c:
            c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at,boot_id) VALUES('o2','0000000000000000000000000000ee01',1,'collecting',1,'alt')")
            c.execute("INSERT INTO exam_closure_devices(closure_id,seq,device_id,device_name,state) VALUES('o2',0,7001,'PC-7001','sent')")
            self.assertEqual(exams_close.recover(c), 1)
            c.commit()
        v = self.view()
        self.assertEqual((v['state'], self.states()), ('unknown', {7001: 'unknown'}))
        self.assertEqual(self.calls, [])
        with app.con() as c:
            self.assertEqual(c.execute("SELECT status FROM exams WHERE id='0000000000000000000000000000ee01'").fetchone()[0], 'running')
        app.end_due_exams(row['ends_at'] + 100)
        self.assertEqual(self.calls, [])


class AutoEndAfterStartTest(ClosureCase):
    """C17-020: Nach einem Serverausfall wartet das nachgeholte Ende auf die Agenten der Prüfungsgeräte."""

    def setUp(self):
        super().setUp()
        self.row = self.exam(auto={'collect': True, 'lock': True})
        self.agents = [self.agent(7001, seen=True), self.agent(7002, seen=False)]
        started = app.SERVICE_STARTED[0]
        for target, name, value in ((app.agent_server, 'config', lambda: {'port': 1}), (app.agent_server, 'list_agents', lambda c, admin=False: self.agents),
                                    (app, 'SERVICE_STARTED', (started, time.monotonic()))):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def agent(self, did, seen, caps=('message', 'screen-lock'), state='verbunden'):
        return {'device_id': did, 'state': state, 'capabilities': list(caps), 'last_seen_at': int(app.SERVICE_STARTED[0]) + (1 if seen else -10)}

    def run_due(self):
        app.end_due_exams(self.row['ends_at'] + 100)
        return self.calls

    def test_waits_until_every_exam_agent_is_back_with_its_capabilities(self):
        self.assertEqual(self.run_due(), [], 'letzte Meldung stammt aus der Zeit vor dem Dienststart')
        self.agents[1] = self.agent(7002, seen=True, caps=('message',))
        self.assertEqual(self.run_due(), [], 'Sitzung noch nicht gemeldet')
        self.agents[1] = self.agent(7002, seen=True)
        self.assertEqual(self.run_due(), ['nachricht', 'sperren'])

    def test_gives_up_waiting_after_the_reconnect_time(self):
        with patch.object(app, 'SERVICE_STARTED', (app.SERVICE_STARTED[0], time.monotonic() - app.EXAM_RECONNECT_WAIT - 1)):
            self.assertEqual(self.run_due(), ['nachricht', 'sperren'])

    def test_never_waits_past_the_catch_up_window(self):
        app.end_due_exams(self.row['ends_at'] + app.EXAM_AUTO_LATEST - 30)
        self.assertEqual(self.calls, ['nachricht', 'sperren'])

    def test_blocked_agents_and_devices_without_agent_do_not_delay(self):
        self.agents = [self.agent(7001, seen=False, state='gesperrt')]
        self.assertEqual(self.run_due(), ['nachricht', 'sperren'])


class RecollectTest(ClosureCase):
    def test_only_selected_failed_devices_new_attempt_and_secured_never_overwritten(self):
        self.supported = {7001}
        self.end(self.exam())
        first = self.view()
        job, attempt = exams_close.recollect({'username': 'admin'}, '0000000000000000000000000000ee01', [7001, 7002])
        self.assertEqual(attempt, 2)
        self.assertTrue(transfers.wait_idle(20))
        exams_close.tick()
        v = self.view()
        self.assertEqual(v['attempt'], 2)
        with app.con() as c:
            items = [r[0] for r in c.execute("SELECT device_id FROM transfer_job_items WHERE job_id=?", (job,))]
        self.assertEqual(items, [7002], 'gesicherte Geräte (ok) werden nie erneut eingesammelt')
        self.assertNotEqual(v['archive_id'], first['archive_id'])
        self.assertTrue((app.DATA / 'collections' / f"{first['archive_id']}.zip").is_file(), 'altes Archiv bleibt')
        self.assertEqual(self.states()[7001], 'ok')
        self.assertEqual(self.calls, ['nachricht', 'sperren'], 'keine zweite Nachricht oder Sperre')
        with self.assertRaises(ValueError):
            exams_close.recollect({'username': 'admin'}, '0000000000000000000000000000ee01', [7001])

    def test_recollect_with_abgabe_after_all_ok_is_refused(self):
        self.supported = {7001, 7002}
        self.end(self.exam())
        self.assertEqual(self.view()['state'], 'done')
        with self.assertRaises(ValueError):
            exams_close.recollect({'username': 'admin'}, '0000000000000000000000000000ee01')


class LaterExamTest(ClosureCase):
    """C17-033: Nach dem Beginn einer neueren Prüfung gehört der Abgabeordner nicht mehr zur alten."""
    OLD, NEW = '0000000000000000000000000000ee01', '0000000000000000000000000000ee02'

    def start(self, devices, marker=True):
        with app.con() as c:
            if marker:
                exams_close.mark_start(c, self.NEW, 'Nachschreiber', devices)
            else:   # Prüfung aus der Zeit vor dem Merker
                c.execute("DELETE FROM exams WHERE id=?", (self.NEW,))
                c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)", (self.NEW, 'Nachschreiber', 'admin', 'ended', 1, 2, json.dumps(list(devices)), '{}'))

    def recollect(self, ids=None):
        return exams_close.recollect({'username': 'admin'}, self.OLD, ids)

    def check_refused(self, marker):
        self.supported = {7001}
        self.end(self.exam())
        self.start([7002], marker)
        with self.assertRaisesRegex(ValueError, 'Nachschreiber'):
            self.recollect([7002])
        device = next(d for d in self.view()['devices'] if d['device_id'] == 7002)
        self.assertIn('Nachschreiber', device['error'])
        self.assertEqual(self.view()['attempt'], 1)

    def test_recollect_is_refused_after_a_later_start(self):
        self.check_refused(True)

    def test_recollect_is_refused_for_a_later_exam_without_marker(self):
        self.check_refused(False)

    def test_later_start_during_collection_keeps_its_files_out(self):
        self.supported = {7001}
        self.end(self.exam())
        first = self.view()['archive_id']
        collect = app.collect_from_device

        def overtaken(device, target):
            self.start([device['id']])
            return collect(device, target)
        with patch.object(app, 'collect_from_device', overtaken):
            self.recollect([7002])
            self.assertTrue(transfers.wait_idle(20))
        exams_close.tick()
        self.assertEqual(self.states()[7002], 'fehler')
        self.assertEqual(self.view()['archive_id'], first, 'kein Archiv mit fremden Abgaben')

    def test_other_devices_and_own_marker_do_not_block(self):
        self.supported = {7001}
        with app.con() as c:
            exams_close.mark_start(c, self.OLD, 'Klausur', [7001, 7002])
        self.end(self.exam())
        self.start([7001])
        self.recollect([7002])
        self.assertTrue(transfers.wait_idle(20))


class ConfirmationRetentionTest(ClosureCase):
    def finished(self, supported):
        self.supported = supported
        self.end(self.exam())
        v = self.view()
        path = app.DATA / 'collections' / f"{v['archive_id']}.zip"
        old = time.time() - 200 * 86400
        os.utime(path, (old, old))
        return v, path

    def test_download_is_not_confirmation_and_retention_needs_confirmation(self):
        v, path = self.finished({7001, 7002})
        head = self.login()
        self.assertEqual(self.call(f"/api/files/collections/{v['archive_id']}.zip", headers=head)[0], '200 OK')
        self.assertFalse(self.view()['archive_confirmed'])
        r = app.retention_run()
        self.assertTrue(path.is_file())
        self.assertEqual((r['deleted']['exams'], len(r['unsecured_overdue'])), (0, 1))
        status, _, out = self.call('/api/exams/0000000000000000000000000000ee01/archive-confirm', 'POST', {}, head)
        self.assertEqual(status, '200 OK')
        self.assertEqual(out['confirmed_by'], 'admin')
        self.assertTrue(self.view()['archive_confirmed'])
        self.assertEqual(app.retention_run()['deleted']['exams'], 1)
        self.assertFalse(path.exists())

    def test_incomplete_or_unsecured_is_never_deleted_even_when_confirmed(self):
        v, path = self.finished({7001})   # 7002 nur unverifiziert
        head = self.login()
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/archive-confirm', 'POST', {}, head)[0], '200 OK')
        r = app.retention_run()
        self.assertTrue(path.is_file())
        self.assertEqual(r['deleted']['exams'], 0)
        self.assertTrue(r['unsecured_overdue'][0]['confirmed'])

    def test_expiring_list_reports_unconfirmed(self):
        v, path = self.finished({7001, 7002})
        items = [i for i in app.retention_expiring({'role': 'administrator', 'username': 'admin'}) if i['id'] == v['archive_id']]
        self.assertTrue(items[0]['blocked_until_downloaded'])
        self.assertFalse(items[0]['confirmed'])


class ClosureRoutesTest(ClosureCase):
    def test_closure_endpoint_shape_permissions_and_csrf(self):
        self.supported = {7001}
        self.end(self.exam())
        admin = self.login()
        status, _, v = self.call('/api/exams/0000000000000000000000000000ee01/closure', headers=admin)
        self.assertEqual(status, '200 OK')
        for key in ('id', 'state', 'attempt', 'created_at', 'finished_at', 'archive_id', 'archive_confirmed', 'archive_confirmed_by', 'summary', 'devices'):
            self.assertIn(key, v)
        self.assertEqual(set(v['summary']), {'expected', 'ok', 'unvollstaendig', 'unverifiziert', 'fehler', 'fehlend'})
        self.assertEqual({d['label'] for d in v['devices']}, {'vollständig', 'unverifiziert'})
        self.assertEqual(set(v['devices'][0]) >= {'device_id', 'name', 'state', 'label', 'verification', 'error'}, True)
        other = self.teacher('lehrer-fremd')
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/closure', headers=other)[0], '404 Not Found')
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/archive-confirm', 'POST', {}, other)[0], '404 Not Found')
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/closure/recollect', 'POST', {}, other)[0], '404 Not Found')
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/closure')[0], '403 Forbidden')
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/archive-confirm', 'POST', {}, {'Cookie': admin['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call(f"/api/exams/{'0' * 32}/closure", headers=admin)[0], '404 Not Found')

    def test_recollect_route_returns_202_and_validates(self):
        self.supported = {7001}
        self.end(self.exam())
        admin = self.login()
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee01/closure/recollect', 'POST', {'device_ids': 'x'}, admin)[0], '400 Bad Request')
        status, _, out = self.call('/api/exams/0000000000000000000000000000ee01/closure/recollect', 'POST', {'device_ids': [7002]}, admin)
        self.assertEqual((status, out['attempt']), ('202 Accepted', 2))
        self.assertIn('transfer_id', out)
        self.assertTrue(transfers.wait_idle(20))

    def test_teacher_confirms_own_exam_only_when_closure_finished(self):
        head = self.teacher('lehrer-eigen')
        with app.con() as c:
            c.execute("DELETE FROM exams WHERE id='0000000000000000000000000000ee09'")
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES('0000000000000000000000000000ee09','K','lehrer-eigen','running',1,2,'[7001]','{}')")
            c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at) VALUES('o9','0000000000000000000000000000ee09',1,'collecting',1)")
        self.assertEqual(self.call('/api/exams/0000000000000000000000000000ee09/archive-confirm', 'POST', {}, head)[0], '409 Conflict')


class ExamStartClearingTest(ClosureCase):
    """C17-026: alte Abgaben vor der Prüfung wegsichern lassen."""
    def begin(self, wait=0, results=None):
        patches = [patch.object(app.agent_server, 'config', lambda: {'engine': 'async'}), 
                   patch.object(app.agent_server, 'reachable', lambda c, cap: {7001} if cap == 'exam-start/1' else set()),
                   patch.object(app.agent_server, 'notify', lambda ids: None)]
        fake = (lambda c, jobs, w: {jobs[d]: results for d in jobs}) if results else REAL_AGENT_RESULTS
        patches.append(patch.object(exams_close, '_agent_results', fake))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return app.exam_begin_devices('admin', [7001, 7002], wait=wait)

    def test_reports_per_device(self):
        out = self.begin(results=('success', {'moved': 2}))
        self.assertEqual(out[0], {'id': 7001, 'ok': True, 'moved': 2})
        self.assertEqual((out[1]['id'], out[1]['ok']), (7002, False))

    def test_an_order_not_delivered_in_time_is_cancelled(self):
        out = self.begin()
        self.assertFalse(out[0]['ok'])
        with app.con() as c:
            self.assertEqual([r[0] for r in c.execute("SELECT status FROM agent_jobs WHERE action='abgabe-beginn' AND device_id=7001")][-1], 'cancelled')

    def test_without_agent_operation_nothing_happens(self):
        with patch.object(app.agent_server, 'config', lambda: None):
            self.assertIsNone(app.exam_begin_devices('admin', [7001]))

if __name__ == '__main__':
    unittest.main()
