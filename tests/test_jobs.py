#!/usr/bin/env python3
"""Auftragsverwaltung 0.12.0 (docs/AGENT_JOBS.md): Statusmaschine, Betriebsarten, Rechte, Katalog, Migration.
Kein echter Agent, kein Veyon: Meldungen gehen direkt an agent_server.heartbeat, Veyon wird ersetzt."""
import io, json, os, sqlite3, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault('SCHULLINUX_DATA_DIR', TMP.name)
os.environ.setdefault('SCHULLINUX_DB', str(Path(TMP.name) / 'db.sqlite'))
os.environ['SCHULLINUX_INITIAL_PASSWORD'] = 'SicheresTestpasswort!'
import agent_server
import app

ALL = ['heartbeat', 'screen-lock', 'input-lock', 'message', 'launch', 'open-url', 'user-info', 'logout', 'reboot', 'shutdown']


class JobTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        cfg = base / 'agent.json'
        cfg.write_text(json.dumps({'enabled': True, 'bind': '127.0.0.1', 'port': 8444, 'server_names': ['127.0.0.1']}))
        self.offset = 0
        self.veyon_calls = []
        self.veyon_error = None
        for patcher in (patch.object(app, 'DATA', base), patch.object(app, 'DB', base / 'db.sqlite'),
                        patch.object(agent_server, 'CFG', cfg),
                        patch.object(agent_server, 'clock', lambda: time.time() + self.offset),
                        patch.object(app, 'veyon', self.fake_veyon)):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.ACTION_RATE.clear()
        app.init_db()
        with app.con() as c:
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(1,'PC-1','pc1',1),(2,'PC-2','pc2',1),(3,'PC-3','pc3',1)")
        self.admin = self.login('admin', 'SicheresTestpasswort!')
        self.call('/api/users', 'POST', {'username': 'lehrer', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        self.call('/api/users', 'POST', {'username': 'lehrer2', 'password': 'LehrerPasswort123', 'role': 'lehrkraft'}, self.admin)
        self.teacher = self.login('lehrer', 'LehrerPasswort123')
        self.teacher2 = self.login('lehrer2', 'LehrerPasswort123')

    def fake_veyon(self, host, name=None, payload=None, screen=False):
        if self.veyon_error:
            raise RuntimeError(self.veyon_error)
        self.veyon_calls.append((host, name))

    # Hilfen

    def call(self, path, method='GET', data=None, headers={}):
        raw = json.dumps(data if data is not None else {}).encode()
        result = []
        path, _, query = path.partition('?')
        env = {'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_LENGTH': str(len(raw)),
               'wsgi.input': io.BytesIO(raw), 'HTTP_COOKIE': headers.get('Cookie', ''),
               'HTTP_X_CSRF_TOKEN': headers.get('X-CSRF-Token', '')}
        out = b''.join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
        return result[0], result[1], json.loads(out)

    def login(self, user, password):
        _, headers, data = self.call('/api/login', 'POST', {'username': user, 'password': password})
        return {'Cookie': headers['Set-Cookie'], 'X-CSRF-Token': data['csrf']}

    def agent(self, device, caps=ALL, version='0.6.0', seen=None):
        with app.con() as c:
            c.execute("INSERT OR REPLACE INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) "
                      "VALUES(?,?,?,?,?,?)", (device, f'fp{device}', 1, seen or agent_server.clock(), version, json.dumps(caps)))

    def beat(self, device, caps=ALL, **extra):
        data = {'protocol': 1, 'version': '0.6.0', 'capabilities': caps, 'wait': 0, **extra}
        return agent_server.heartbeat(app.con, f'fp{device}', data)

    def act(self, action, ids=(1,), who=None, **extra):
        return self.call('/api/action', 'POST', {'action': action, 'device_ids': list(ids), **extra}, who or self.teacher)

    def job(self, job_id):
        with app.con() as c:
            return dict(c.execute("SELECT * FROM agent_jobs WHERE id=?", (job_id,)).fetchone())

    def queue(self, action='sperren', device=1, who=None, **extra):
        status, _, data = self.act(action, [device], who, **extra)
        self.assertEqual(status, '200 OK', data)
        return data['results'][0]['job']

    def deliver(self, device=1):
        status, answer = self.beat(device)
        self.assertEqual(status, 200)
        return answer['commands']

    def mode(self, mode):
        self.assertEqual(self.call('/api/control-mode', 'PUT', {'mode': mode}, self.admin)[0], '200 OK')

    # Migration

    def test_migration_aus_0_11_datenbank_ist_idempotent(self):
        old = Path(self.tmp.name) / 'alt.sqlite'
        db = sqlite3.connect(old)
        db.execute("CREATE TABLE agents(device_id INTEGER PRIMARY KEY,certificate_fingerprint TEXT UNIQUE NOT NULL,enrolled_at INTEGER NOT NULL,"
                   "last_seen_at INTEGER,version TEXT NOT NULL DEFAULT '',capabilities TEXT NOT NULL DEFAULT '[]',status TEXT NOT NULL DEFAULT 'active')")
        db.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,version) VALUES(7,'abc',5,'0.5.0')")
        db.commit()
        db.close()
        with patch.object(app, 'DB', old):
            app.init_db()
            app.init_db()
            with app.con() as c:
                self.assertIn('report', app.columns(c, 'agents'))
                row = c.execute("SELECT * FROM agents").fetchone()
                self.assertEqual((row['device_id'], row['certificate_fingerprint'], row['version'], row['report']), (7, 'abc', '0.5.0', '{}'))
                self.assertEqual(sorted(r[0] for r in c.execute("SELECT id FROM app_catalog")),
                                 sorted(['firefox', 'libreoffice-writer', 'libreoffice-calc', 'libreoffice-impress', 'thunar', 'geany']))
                c.execute("UPDATE app_catalog SET enabled=0 WHERE id='geany'")
            app.init_db()
            with app.con() as c:
                self.assertEqual(c.execute("SELECT enabled FROM app_catalog WHERE id='geany'").fetchone()[0], 0)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM app_catalog").fetchone()[0], 6)
                for table in ('agent_jobs', 'settings'):
                    self.assertTrue(c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())

    # Statusmaschine

    def test_auftrag_wird_genau_einmal_zugestellt_und_erfolgreich(self):
        self.agent(1)
        status, _, data = self.act('sperren', text='Ruhe bitte', seconds=120)
        self.assertEqual(data['results'][0], {'id': 1, 'ok': None, 'via': 'agent', 'job': data['results'][0]['job'], 'status': 'pending'})
        job = data['results'][0]['job']
        commands = self.deliver()
        self.assertEqual([(c['id'], c['action'], c['params']) for c in commands], [(job, 'screen-lock', {'text': 'Ruhe bitte', 'seconds': 120})])
        self.assertTrue(0 < commands[0]['ttl'] <= agent_server.COMMAND_TTL)
        self.assertEqual(self.job(job)['status'], 'delivered')
        self.assertEqual(self.deliver(), [])  # nie ein zweites Mal
        self.assertEqual(self.beat(1, result={'id': job, 'ok': True, 'executed': True})[0], 200)
        self.assertEqual(self.job(job)['status'], 'success')
        self.assertEqual(self.deliver(), [])

    def test_fehler_ergebnis_mit_code_und_executed_false(self):
        self.agent(1)
        job = self.queue('eingaben_sperren')
        self.deliver()
        self.beat(1, result={'id': job, 'ok': False, 'error': 'Kein Benutzer', 'code': 'no-session', 'executed': False})
        row = self.job(job)
        self.assertEqual((row['status'], row['error_code'], row['error']), ('failed', 'no-session', 'Kein Benutzer'))
        self.assertIs(json.loads(row['result'])['executed'], False)

    def test_replay_und_fremde_geraete_werden_verworfen(self):
        self.agent(1); self.agent(2)
        job = self.queue('sperren')
        # Ergebnis vor der Zustellung und von einem anderen Gerät zählt nicht.
        self.beat(2, result={'id': job, 'ok': True})
        self.assertEqual(self.job(job)['status'], 'pending')
        self.deliver()
        self.beat(2, result={'id': job, 'ok': True})
        self.assertEqual(self.job(job)['status'], 'delivered')
        self.beat(1, result={'id': job, 'ok': False, 'error': 'x', 'executed': False})
        self.assertEqual(self.job(job)['status'], 'failed')
        self.beat(1, result={'id': job, 'ok': True})  # Replay nach dem Endzustand
        self.assertEqual(self.job(job)['status'], 'failed')
        self.beat(1, result={'id': 'f' * 32, 'ok': True})  # unbekannte ID: kein Absturz
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0], 1)

    def test_pending_laeuft_ab_und_wird_nie_zugestellt(self):
        self.agent(1)
        job = self.queue('sperren')
        self.offset = agent_server.COMMAND_TTL + 5
        self.assertEqual(self.deliver(), [])
        self.assertEqual(self.job(job)['status'], 'expired')
        status, _, data = self.call('/api/jobs?batch=' + self.job(job)['batch_id'], headers=self.teacher)
        self.assertEqual((data['summary']['expired'], data['done']), (1, True))

    def test_zugestellt_ohne_ergebnis_wird_unknown_und_spaetes_ergebnis_klaert(self):
        self.agent(1)
        job = self.queue('sperren')
        self.deliver()
        self.offset = agent_server.DELIVER_TIMEOUT + 1
        self.beat(1)
        self.assertEqual(self.job(job)['status'], 'unknown')
        self.assertEqual(self.deliver(), [])  # nie automatisch wiederholt
        self.beat(1, result={'id': job, 'ok': True})
        self.assertEqual(self.job(job)['status'], 'success')

    def test_neustart_des_servers_waehrend_delivered_ergibt_unknown(self):
        self.agent(1)
        job = self.queue('sperren')
        self.deliver()
        self.assertEqual(self.job(job)['status'], 'delivered')
        app.init_db()  # Dienststart: Zustand kommt aus SQLite
        self.assertEqual(self.job(job)['status'], 'unknown')
        self.assertEqual(self.deliver(), [])

    def test_nachricht_mit_bestaetigung_laeuft_bis_zum_klick(self):
        self.agent(1)
        job = self.queue('nachricht', text='Bitte lesen', confirm_read=True)
        command = self.deliver()[0]
        self.assertEqual(command['params'], {'text': 'Bitte lesen', 'sender': 'lehrer', 'confirm': True})
        self.beat(1, result={'id': job, 'ok': True, 'running': True})
        self.assertEqual(self.job(job)['status'], 'running')
        self.beat(1, events=[{'id': job, 'event': 'shown'}, {'id': 'unbekannt', 'event': 'acknowledged'}])
        self.assertEqual(self.job(job)['status'], 'running')
        self.beat(1, events=[{'id': job, 'event': 'acknowledged'}])
        row = self.job(job)
        self.assertEqual(row['status'], 'success')
        self.assertIsNotNone(row['ack_at'])
        self.beat(1, events=[{'id': job, 'event': 'acknowledged'}])  # doppelt: ändert nichts
        self.assertEqual(self.job(job)['status'], 'success')

    def test_nachricht_ohne_klick_wird_nach_zehn_minuten_angezeigt_nicht_bestaetigt(self):
        """C17-039: ein angezeigtes Fenster ohne Klick ist kein unklares Ergebnis."""
        self.agent(1)
        job = self.queue('nachricht', text='Hallo', confirm_read=True)
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True, 'running': True, 'executed': True})
        self.offset = agent_server.RUNNING_TIMEOUT + 5
        self.beat(1)
        row = self.job(job)
        self.assertEqual((row['status'], row['error_code']), ('success', ''))
        view = self.call('/api/jobs?batch=' + row['batch_id'], headers=self.teacher)[2]['jobs'][0]
        self.assertEqual((view['status'], view['unconfirmed']), ('success', True))
        self.beat(1, events=[{'id': job, 'event': 'acknowledged'}])  # später Klick: zählt noch
        row = self.job(job)
        self.assertIsNotNone(row['ack_at'])
        view = self.call('/api/jobs?batch=' + row['batch_id'], headers=self.teacher)[2]['jobs'][0]
        self.assertEqual((view['status'], view['unconfirmed']), ('success', False))

    def test_anderer_laufender_auftrag_ohne_ergebnis_wird_nach_zehn_minuten_unknown(self):
        self.agent(1)
        job = self.queue('programm', app='firefox')
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True, 'running': True})
        self.offset = agent_server.RUNNING_TIMEOUT + 5
        self.beat(1)
        self.assertEqual(self.job(job)['status'], 'unknown')

    def test_datenfeld_der_antwort_wird_gespeichert(self):
        self.agent(1)
        job = self.queue('benutzerinfo')
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True, 'data': {'user': 'schueler1'}})
        view = self.call('/api/jobs?batch=' + self.job(job)['batch_id'], headers=self.teacher)[2]['jobs'][0]
        self.assertEqual((view['status'], view['data'], view['action'], view['name']), ('success', {'user': 'schueler1'}, 'user-info', 'PC-1'))

    # Meldung prüfen

    def test_meldung_grenzen_und_unbekannte_felder(self):
        self.agent(1)
        job = 'a' * 32
        bad = [{'id': job, 'ok': True, 'data': {'x': 'y' * 1100}}, {'id': job, 'ok': True, 'data': [1]},
               {'id': job, 'ok': True, 'executed': 'ja'}, {'id': job, 'ok': True, 'running': 1},
               {'id': job, 'ok': False, 'code': 'Ungültig!'}, {'id': job, 'ok': False, 'code': 5}, {'id': 7, 'ok': True}, 'text']
        for result in bad:
            self.assertEqual(self.beat(1, result=result)[0], 400, result)
        self.assertEqual(self.beat(1, events=[{'id': job, 'event': 'shown'}] * 9)[0], 400)
        self.assertEqual(self.beat(1, events='x')[0], 400)
        # Unbekannte Felder und kaputte Einträge stören nicht.
        self.assertEqual(self.beat(1, events=[{'id': 5}, 'x', {'id': job, 'event': 'boese'}], neu={'a': 1},
                                   result={'id': job, 'ok': True, 'zusatz': [1, 2]})[0], 200)

    def test_bericht_wird_bereinigt_gespeichert_und_angezeigt(self):
        self.agent(1)
        report = {'user': 'schueler1', 'graphical': True, 'hostname': 'pc-1', 'screen_lock': False, 'input_lock': True,
                  'apps': ['firefox', 'Boese App', 'geany'], 'passwort': 'geheim'}
        self.assertEqual(self.beat(1, report=report)[0], 200)
        shown = self.call('/api/agents', headers=self.teacher)[2]['agents'][0]['report']
        self.assertEqual(shown, {'user': 'schueler1', 'graphical': True, 'hostname': 'pc-1', 'screen_lock': False,
                                 'input_lock': True, 'lock_interrupted': False, 'apps': ['firefox', 'geany']})
        self.beat(1, report={'user': 'x' * 40, 'graphical': 'ja', 'apps': 'kaputt'})
        shown = self.call('/api/agents', headers=self.teacher)[2]['agents'][0]['report']
        self.assertEqual((shown['user'], shown['graphical'], shown['apps']), (None, None, []))
        self.beat(1)  # ohne Bericht bleibt der letzte
        self.assertIn('apps', self.call('/api/agents', headers=self.teacher)[2]['agents'][0]['report'])

    # Betriebsarten und Rückfall

    def test_agent_first_nimmt_agent_sonst_veyon(self):
        self.agent(1); self.agent(2, caps=['heartbeat'], version='0.5.0')
        status, _, data = self.act('sperren', [1, 2, 3])
        self.assertEqual(status, '200 OK')
        by = {x['id']: x for x in data['results']}
        self.assertEqual((by[1]['via'], by[1]['ok'], by[1]['status']), ('agent', None, 'pending'))
        self.assertEqual((by[2]['via'], by[2]['ok']), ('veyon', True))
        self.assertEqual((by[3]['via'], by[3]['ok']), ('veyon', True))
        self.assertEqual(sorted(self.veyon_calls), [('pc2', 'sperren'), ('pc3', 'sperren')])
        self.assertTrue(data['batch'])
        # Älterer Agent bekommt nie neue Aufträge.
        self.assertEqual(self.beat(2, caps=['heartbeat'])[1]['commands'], [])

    def test_nur_veyon_ergebnis_hat_keinen_stapel(self):
        status, _, data = self.act('sperren', [3])
        self.assertEqual((data['batch'], data['results']), (None, [{'id': 3, 'ok': True, 'via': 'veyon'}]))

    def test_agent_only_lehnt_ohne_faehigkeit_ab_und_ruft_veyon_nie_auf(self):
        self.mode('agent-only')
        self.agent(1); self.agent(2, caps=['heartbeat'])
        status, _, data = self.act('sperren', [1, 2, 3])
        by = {x['id']: x for x in data['results']}
        self.assertEqual(by[1]['via'], 'agent')
        for device in (2, 3):
            self.assertEqual((by[device]['ok'], by[device]['code']), (False, 'agent-unsupported'))
        self.assertEqual(self.veyon_calls, [])
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0], 1)

    def test_agent_only_funktioniert_ohne_erreichbares_veyon(self):
        self.mode('agent-only')
        self.veyon_error = 'Veyon nicht erreichbar'
        self.agent(1)
        job = self.queue('sperren')
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True})
        self.assertEqual(self.job(job)['status'], 'success')

    def test_legacy_nutzt_nur_veyon_auch_bei_vorhandenem_agent(self):
        self.mode('legacy')
        self.agent(1)
        status, _, data = self.act('sperren', [1])
        self.assertEqual((data['batch'], data['results'][0]['via']), (None, 'veyon'))
        self.assertEqual(self.veyon_calls, [('pc1', 'sperren')])
        self.assertEqual(self.act('benutzerinfo', [1])[0], '400 Bad Request')

    def test_veyon_fehler_bleibt_wie_bisher_sichtbar(self):
        self.veyon_error = 'Veyon nicht erreichbar'
        data = self.act('sperren', [3])[2]
        self.assertEqual(data['results'], [{'id': 3, 'ok': False, 'via': 'veyon', 'error': 'Veyon nicht erreichbar'}])

    def test_betriebsart_nur_fuer_administratoren_mit_csrf(self):
        self.assertEqual(self.call('/api/control-mode', headers=self.teacher)[2]['mode'], 'agent-first')
        self.assertEqual(self.call('/api/control-mode', 'PUT', {'mode': 'legacy'}, self.teacher)[0], '403 Forbidden')
        self.assertEqual(self.call('/api/control-mode', 'PUT', {'mode': 'legacy'}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call('/api/control-mode', 'PUT', {'mode': 'egal'}, self.admin)[0], '400 Bad Request')
        self.assertEqual(self.call('/api/control-mode', 'PUT', {'mode': 'agent-only'}, self.admin)[2]['mode'], 'agent-only')
        self.assertEqual(self.call('/api/control-mode', headers=self.teacher)[2]['mode'], 'agent-only')
        self.assertEqual(self.call('/api/control-mode')[0], '403 Forbidden')

    # Rechte

    def test_rechte_csrf_und_bestaetigung(self):
        self.agent(1)
        self.assertEqual(self.act('sperren', who={'Cookie': self.teacher['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call('/api/action', 'POST', {'action': 'sperren', 'device_ids': [1]})[0], '403 Forbidden')
        for action in ('neustarten', 'herunterfahren'):
            self.assertEqual(self.act(action, who=self.teacher, confirm=True)[0], '403 Forbidden')
            self.assertEqual(self.act(action, who=self.admin)[0], '400 Bad Request')
        self.assertEqual(self.act('abmelden', who=self.teacher)[0], '400 Bad Request')
        self.assertEqual(self.act('abmelden', who=self.teacher, confirm=True)[0], '200 OK')
        self.agent(2)
        self.assertEqual(self.act('neustarten', [2], self.admin, confirm=True)[2]['results'][0]['via'], 'agent')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0], 2)

    def test_leistungsaktion_gegen_pruefungsgeraet(self):
        self.agent(1); self.agent(2)
        with app.con() as c:
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices) VALUES('e1','P','lehrer','running',1,2,'[1]')")
        data = self.act('abmelden', [1, 2], confirm=True)[2]
        by = {x['id']: x for x in data['results']}
        self.assertEqual((by[1]['ok'], by[1]['code']), (False, 'exam'))
        self.assertEqual(by[2]['via'], 'agent')
        self.assertEqual(self.act('abmelden', [1], confirm=True, force_exam=True)[0], '403 Forbidden')
        self.assertEqual(self.act('neustarten', [1], self.admin, confirm=True, force_exam=True)[2]['results'][0]['via'], 'agent')
        # Sperren ist keine Leistungsaktion.
        self.assertEqual(self.act('sperren', [1])[2]['results'][0]['via'], 'agent')

    # Klassen und Konkurrenz

    def test_neuere_sperre_ersetzt_aeltere_pending_auftraege_der_klasse(self):
        self.agent(1)
        first = self.queue('sperren', who=self.teacher)
        other = self.queue('eingaben_sperren', who=self.teacher)
        second = self.queue('sperren', who=self.teacher2)
        unlock = self.queue('entsperren', who=self.teacher)
        self.assertEqual([self.job(x)['status'] for x in (first, other, second, unlock)], ['cancelled', 'pending', 'cancelled', 'pending'])
        self.assertEqual([c['action'] for c in self.deliver()], ['input-lock'])

    def test_zugestellter_auftrag_wird_nicht_verworfen(self):
        self.agent(1)
        first = self.queue('sperren')
        self.deliver()
        second = self.queue('entsperren')
        self.assertEqual((self.job(first)['status'], self.job(second)['status']), ('delivered', 'pending'))

    def test_nur_ein_offener_leistungsauftrag_je_geraet(self):
        self.agent(1)
        first = self.queue('abmelden', confirm=True)
        refused = self.act('neustarten', [1], self.admin, confirm=True)[2]['results'][0]
        self.assertEqual((refused['ok'], refused['code']), (False, 'busy'))
        self.deliver()
        self.assertEqual(self.act('herunterfahren', [1], self.admin, confirm=True)[2]['results'][0]['code'], 'busy')
        self.beat(1, result={'id': first, 'ok': True})
        self.assertEqual(self.act('neustarten', [1], self.admin, confirm=True)[2]['results'][0]['via'], 'agent')

    def test_eingabesperre_wird_bei_fernsteuerung_verweigert(self):
        self.agent(1)
        with app.con() as c:
            session = agent_server.live_create(c, 'lehrer2', 1, 'v=0', 'steuern')
        result = self.act('eingaben_sperren')[2]['results'][0]
        self.assertEqual((result['ok'], result['code']), (False, 'busy'))
        with app.con() as c:
            agent_server.live_end(c, 'id=?', (session,))
        self.assertEqual(self.act('eingaben_sperren')[2]['results'][0]['via'], 'agent')

    def test_grenzen_je_geraet_gesamt_und_je_minute(self):
        self.agent(1); self.agent(2)
        for i in range(agent_server.MAX_OPEN_DEVICE):
            self.assertEqual(self.act('nachricht', [1], text=f'Nr {i}')[2]['results'][0]['via'], 'agent')
        sixth = self.act('nachricht', [1], text='zu viel')[2]['results'][0]
        self.assertEqual((sixth['ok'], sixth['code']), (False, 'limit'))
        self.assertEqual(self.act('nachricht', [2], text='anderes Gerät')[2]['results'][0]['via'], 'agent')
        with patch.object(agent_server, 'MAX_OPEN_TOTAL', 7):
            self.assertEqual(self.act('nachricht', [2], text='sieben')[2]['results'][0]['via'], 'agent')
            self.assertEqual(self.act('nachricht', [2], text='acht')[2]['results'][0]['code'], 'limit')
        with patch.object(app, 'ACTION_RATE_LIMIT', 3):
            app.ACTION_RATE.clear()
            self.agent(3)
            codes = [self.act('entsperren', [3], who=self.teacher2)[0] for _ in range(4)]
            self.assertEqual(codes, ['200 OK'] * 3 + ['429 Too Many Requests'])
            self.assertEqual(self.act('entsperren', [3], who=self.admin)[0], '200 OK')  # je Benutzer
        self.assertEqual(self.act('sperren', list(range(1, 102)))[0], '400 Bad Request')

    # Parameter

    def test_parameter_werden_geprueft(self):
        self.agent(1)
        bad = [('sperren', {'seconds': 5}), ('sperren', {'seconds': 14401}), ('sperren', {'seconds': True}), ('sperren', {'text': 'x' * 501}),
               ('eingaben_sperren', {'seconds': 3601}), ('nachricht', {}), ('nachricht', {'text': ' '}), ('nachricht', {'text': 'x' * 1001}),
               ('nachricht', {'text': 'a\x00b'}), ('nachricht', {'text': 5}), ('webseite', {'url': 'javascript:alert(1)'}),
               ('webseite', {'url': 'ftp://example.org'}), ('webseite', {'url': 'https://'}), ('webseite', {'url': 'https://a.de/\nb'}),
               ('webseite', {'url': 'http://a.de/ b'}), ('webseite', {'url': 'https://a.de/' + 'x' * 2000}), ('webseite', {'url': 5}),
               ('webseite', {}), ('programm', {'app': 'nicht-im-katalog'}), ('programm', {'app': 'Firefox'}), ('programm', {'app': '../x'}),
               ('programm', {'app': 5}), ('programm', {})]
        for action, extra in bad:
            self.assertEqual(self.act(action, **extra)[0], '400 Bad Request', (action, extra))
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0], 0)
        job = self.queue('webseite', url='https://example.org/seite?a=1')
        self.assertEqual(self.deliver()[0]['params'], {'url': 'https://example.org/seite?a=1'})
        job = self.queue('programm', app='firefox')
        self.beat(1, result={'id': self.job(job)['id'], 'ok': True})

    def test_nur_katalog_programme_und_nur_aktivierte(self):
        self.agent(1)
        status, _, data = self.call('/api/app-catalog', headers=self.teacher)
        self.assertEqual([x['id'] for x in data['apps']].count('firefox'), 1)
        self.assertEqual(len(data['apps']), 6)
        self.assertEqual(self.call('/api/app-catalog', 'PUT', {'apps': [{'id': 'geany', 'name': 'Geany', 'enabled': False}]}, self.teacher)[0], '403 Forbidden')
        self.assertEqual(self.call('/api/app-catalog', 'PUT', {'apps': [{'id': 'geany', 'enabled': False}]}, {'Cookie': self.admin['Cookie']})[0], '403 Forbidden')
        for bad in ({'id': 'Geany', 'enabled': True}, {'id': 'geany', 'enabled': 'ja'}, {'id': 'geany', 'enabled': True, 'name': '<b>'}, 'x'):
            self.assertEqual(self.call('/api/app-catalog', 'PUT', {'apps': [bad]}, self.admin)[0], '400 Bad Request', bad)
        status, _, data = self.call('/api/app-catalog', 'PUT', {'apps': [{'id': 'geany', 'name': 'Geany', 'enabled': False},
                                                                           {'id': 'gimp', 'name': 'GIMP', 'enabled': True}]}, self.admin)
        self.assertEqual(status, '200 OK')
        self.assertEqual({x['id']: x['enabled'] for x in data['apps']}['geany'], False)
        teacher_view = {x['id'] for x in self.call('/api/app-catalog', headers=self.teacher)[2]['apps']}
        self.assertNotIn('geany', teacher_view)
        self.assertIn('gimp', teacher_view)
        self.assertEqual(self.act('programm', app='geany')[0], '400 Bad Request')
        self.assertEqual(self.act('programm', app='libreoffice-calc')[2]['results'][0]['via'], 'agent')
        self.assertEqual(self.deliver()[0]['params'], {'app': 'libreoffice-calc'})

    def test_programm_rueckfall_auf_veyon_nutzt_application_oder_id(self):
        self.act('programm', [3], app='firefox')
        self.assertEqual(self.veyon_calls, [('pc3', 'programm')])
        # Freier Programmaufruf nur in der Betriebsart legacy; sonst Katalog-ID (Sicherheitsprüfung M1).
        self.assertEqual(self.act('programm', [3], application='notepad')[0], '400 Bad Request')
        self.assertEqual(self.act('programm', [3], app='firefox', application='x;rm -rf')[0], '400 Bad Request')
        self.mode('legacy')
        self.assertEqual(self.act('programm', [3], application='notepad')[0], '200 OK')
        self.assertEqual(self.act('programm', [3], application='bad;rm')[0], '400 Bad Request')

    def test_sicherheitspruefung_rueckfall_und_betriebsart_umgehen_schutz_nicht(self):
        self.agent(1)
        with app.con() as c:
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices) VALUES('e1','P','lehrer','running',1,2,'[1]')")
        # M2: Prüfungsschutz und Bestätigung auch in legacy.
        self.mode('legacy')
        self.assertEqual(self.act('abmelden', [1], confirm=True)[2]['results'][0]['code'], 'exam')
        self.assertEqual(self.act('neustarten', [1], self.admin)[0], '400 Bad Request')
        self.mode('agent-first')
        # H1: Wiederholung über Veyon prüft Prüfung und nutzt gespeicherte Parameter.
        with app.con() as c:
            c.execute("DELETE FROM exams")
        out = self.queue('abmelden', confirm=True)
        self.assertEqual(self.call(f'/api/jobs/{out}/cancel', 'POST', {}, self.teacher)[0], '200 OK')
        with app.con() as c:
            c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices) VALUES('e2','P','lehrer','running',1,2,'[1]')")
        self.assertEqual(self.act('abmelden', [1], confirm=True, via='veyon', retry_of=out)[0], '403 Forbidden')
        job = self.queue('webseite', url='https://example.org/a')
        self.assertEqual(self.call(f'/api/jobs/{job}/cancel', 'POST', {}, self.teacher)[0], '200 OK')
        with app.con() as c:
            c.execute("DELETE FROM exams")
        self.veyon_calls.clear()
        self.assertEqual(self.act('webseite', [1], via='veyon', retry_of=job, url='https://evil.example/')[0], '200 OK')
        self.assertEqual(len(self.veyon_calls), 1)

    def test_url_und_text_pruefung_wie_beim_client(self):
        self.agent(1)
        for url in ('http://evil.example\\@allowed.example/', 'http://user@example.org/', 'https://exa\u200bmple.org/'):
            self.assertEqual(self.act('webseite', [1], url=url)[0], '400 Bad Request', url)
        self.assertEqual(self.act('nachricht', [1], text='Hallo\u202eWelt')[0], '400 Bad Request')

    def test_internetsperre_verweigert_urls_ausser_freigegebene_domains(self):
        self.agent(1); self.agent(2)
        app.save_setting('internet-whitelist.json', ['wikipedia.org'])
        with app.con() as c:
            c.execute("INSERT INTO internet_lock_states(device_id,locked) VALUES(1,1)")
        refused = self.act('webseite', [1], url='https://example.org/')[2]['results'][0]
        self.assertEqual((refused['ok'], refused['code']), (False, 'internet-locked'))
        self.assertEqual(self.act('webseite', [1], url='https://de.wikipedia.org/wiki/X')[2]['results'][0]['via'], 'agent')
        self.assertEqual(self.act('webseite', [2], url='https://example.org/')[2]['results'][0]['via'], 'agent')

    # Löschen, Sperren, Abbrechen

    def test_zertifikatssperre_geraete_und_benutzerende_verwerfen_nur_pending(self):
        for d in (1, 2, 3):
            self.agent(d)
        j1 = self.queue('sperren', 1); j2 = self.queue('sperren', 2); j3 = self.queue('sperren', 3)
        delivered = self.queue('entsperren', 1)
        self.deliver(1)
        self.assertEqual(self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)[0], '200 OK')
        self.assertEqual((self.job(j1)['status'], self.job(delivered)['status']), ('cancelled', 'delivered'))  # Zugestelltes bleibt, wird ohne Ergebnis unknown
        self.assertEqual(self.beat(1)[0], 403)
        self.assertEqual(self.call('/api/devices/2', 'PUT', {'name': 'PC-2', 'host': 'pc2', 'enabled': False}, self.admin)[0], '200 OK')
        self.assertEqual(self.job(j2)['status'], 'cancelled')
        self.assertEqual(self.deliver(2), [])
        self.assertEqual(self.call('/api/devices/3', 'DELETE', None, self.admin)[0], '200 OK')
        with app.con() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_jobs WHERE device_id=3 AND status<>'cancelled'").fetchone()[0], 0)
        self.assertEqual(self.job(j3)['status'], 'cancelled')

    def test_benutzerloeschung_verwirft_pending_nicht_zugestellte(self):
        self.agent(1)
        pending = self.queue('nachricht', text='a', who=self.teacher2)
        self.deliver()
        later = self.queue('nachricht', text='b', who=self.teacher2)
        with app.con() as c:
            uid = c.execute("SELECT id FROM users WHERE username='lehrer2'").fetchone()[0]
        self.assertEqual(self.call(f'/api/users/{uid}', 'DELETE', None, self.admin)[0], '200 OK')
        self.assertEqual((self.job(pending)['status'], self.job(later)['status']), ('delivered', 'cancelled'))

    def test_abbrechen_nur_pending_nur_eigene(self):
        self.agent(1)
        job = self.queue('sperren')
        path = f'/api/jobs/{job}/cancel'
        self.assertEqual(self.call(path, 'POST', {}, {'Cookie': self.teacher['Cookie']})[0], '403 Forbidden')
        self.assertEqual(self.call(path, 'POST', {}, self.teacher2)[0], '404 Not Found')
        self.assertEqual(self.call(path, 'POST', {}, self.teacher)[0], '200 OK')
        self.assertEqual(self.job(job)['status'], 'cancelled')
        self.assertEqual(self.call(path, 'POST', {}, self.teacher)[0], '400 Bad Request')
        self.assertEqual(self.deliver(), [])
        other = self.queue('sperren')
        self.deliver()
        self.assertEqual(self.call(f'/api/jobs/{other}/cancel', 'POST', {}, self.admin)[0], '400 Bad Request')
        self.assertEqual(self.call('/api/jobs/' + 'e' * 32 + '/cancel', 'POST', {}, self.admin)[0], '404 Not Found')

    def test_auftragsliste_sichtbarkeit_und_zusammenfassung(self):
        self.agent(1); self.agent(2)
        data = self.act('sperren', [1, 2])[2]
        batch = data['batch']
        listing = self.call('/api/jobs?batch=' + batch, headers=self.teacher)[2]
        self.assertEqual((len(listing['jobs']), listing['summary']['pending'], listing['done']), (2, 2, False))
        self.assertEqual(sorted(listing['summary']), sorted(agent_server.STATUSES))
        self.assertEqual(self.call('/api/jobs?batch=' + batch, headers=self.teacher2)[2]['jobs'], [])
        self.assertEqual(len(self.call('/api/jobs?batch=' + batch, headers=self.admin)[2]['jobs']), 2)
        self.assertEqual(self.call('/api/jobs?batch=zz', headers=self.teacher)[0], '400 Bad Request')
        self.assertEqual(self.call('/api/jobs?batch=' + batch)[0], '403 Forbidden')
        for key in ('id', 'device_id', 'name', 'action', 'status', 'error_code', 'error', 'data', 'created_at', 'finished_at', 'completion'):
            self.assertIn(key, listing['jobs'][0])

    # Veyon-Wiederholung

    def test_veyon_wiederholung_nur_nach_nichts_ausgefuehrt_ablauf_oder_abbruch(self):
        self.agent(1)
        job = self.queue('sperren')
        retry = lambda: self.act('sperren', [1], via='veyon', retry_of=job)
        self.assertEqual(retry()[0], '400 Bad Request')  # pending
        self.deliver()
        self.beat(1, result={'id': job, 'ok': False, 'error': 'x', 'code': 'failed'})  # möglicherweise ausgeführt
        self.assertEqual(retry()[0], '400 Bad Request')
        second = self.queue('sperren')
        self.deliver()
        self.beat(1, result={'id': second, 'ok': False, 'error': 'x', 'code': 'no-session', 'executed': False})
        status, _, data = self.act('sperren', [1], via='veyon', retry_of=second)
        self.assertEqual((status, data['results'][0]['via'], data['results'][0]['job']), ('200 OK', 'veyon', second))
        self.assertEqual(self.veyon_calls, [('pc1', 'sperren')])
        self.assertEqual(self.act('sperren', [1], via='veyon', retry_of=second)[0], '400 Bad Request')  # nur einmal
        third = self.queue('sperren')
        self.call(f'/api/jobs/{third}/cancel', 'POST', {}, self.teacher)
        self.assertEqual(self.act('sperren', [1], who=self.teacher2, via='veyon', retry_of=third)[0], '400 Bad Request')  # fremd
        self.assertEqual(self.act('entsperren', [1], via='veyon', retry_of=third)[0], '400 Bad Request')  # andere Aktion
        self.assertEqual(self.act('sperren', [1], via='veyon', retry_of=third)[0], '200 OK')

    # Abschluss von Neustart und Herunterfahren

    def test_completion_neustart_und_herunterfahren(self):
        self.agent(1); self.agent(2); self.agent(3)
        reboot = self.queue('neustarten', 1, self.admin, confirm=True)
        down = self.queue('herunterfahren', 2, self.admin, confirm=True)
        silent = self.queue('neustarten', 3, self.admin, confirm=True)
        for device, job in ((1, reboot), (2, down), (3, silent)):
            self.deliver(device)
            self.beat(device, result={'id': job, 'ok': True})
        view = lambda: {j['id']: j['completion'] for j in self.call('/api/jobs', headers=self.admin)[2]['jobs']}
        self.assertEqual(view(), {reboot: None, down: None, silent: None})
        for step in (30, 60, agent_server.ONLINE_AFTER + 5):
            self.offset = step
            self.beat(3)  # Gerät 3 meldet sich weiter (kein Ausfall), 1 und 2 schweigen
        self.assertEqual(view(), {reboot: 'offline', down: 'abgeschaltet', silent: None})
        self.beat(1)  # wieder da
        self.assertEqual(view()[reboot], 'wieder erreichbar')
        for step in range(120, agent_server.COMPLETION_WINDOW + 31, 30):
            self.offset = step
            self.beat(3)
        self.assertEqual(view()[silent], 'unknown')
        self.assertEqual(view()[down], 'abgeschaltet')

    def test_kurzer_ausfall_beim_neustart_wird_am_abstand_erkannt(self):
        self.agent(1)
        job = self.queue('neustarten', 1, self.admin, confirm=True)
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True})
        self.offset = agent_server.OUTAGE_GAP + 5
        self.beat(1)
        self.assertEqual(self.call('/api/jobs', headers=self.admin)[2]['jobs'][0]['completion'], 'wieder erreichbar')

    # Audit

    def test_audit_ohne_nachrichtentext_und_ohne_zugangsdaten(self):
        self.agent(1)
        self.act('nachricht', text='Geheimer Hinweis ' + 'x' * 300, confirm_read=True)
        self.act('sperren', text='Sperrtext')
        entries = self.call('/api/audit?limit=20', headers=self.admin)[2]['entries']
        self.assertTrue(any(e['action'] == 'nachricht' and e['summary'] == {'devices': 1, 'errors': 0} for e in entries))
        with app.con() as c:
            text = json.dumps([tuple(r) for r in c.execute("SELECT * FROM audit")])
        for secret in ('Geheimer Hinweis', 'Sperrtext', 'LehrerPasswort123'):
            self.assertNotIn(secret, text)


    # 0.15.1: Generationszähler und Verbindungswechsel

    def test_aeltere_offene_meldung_stellt_nichts_zu_und_endet_sofort(self):
        self.agent(1)
        job = self.queue('sperren')
        old = {'protocol': 1, 'version': '0.6.0', 'capabilities': ALL, 'wait': 30}
        self.assertEqual(agent_server.heartbeat_begin(app.con, 'fp1', old)[0], None)
        new = {'protocol': 1, 'version': '0.6.0', 'capabilities': ALL, 'wait': 30}
        self.assertEqual(agent_server.heartbeat_begin(app.con, 'fp1', new)[0], None)
        stale, _ = agent_server.heartbeat_poll(app.con, 'fp1', old, 1, None, time.monotonic() + 30)
        self.assertEqual(stale[0], 200)
        self.assertEqual((stale[1]['commands'], stale[1].get('superseded')), ([], True))
        self.assertEqual(self.job(job)['status'], 'pending', 'die abgelöste Meldung stellt nicht zu')
        fresh, _ = agent_server.heartbeat_poll(app.con, 'fp1', new, 1, None, time.monotonic() + 30)
        self.assertEqual([c['id'] for c in fresh[1]['commands']], [job])
        self.assertEqual(self.job(job)['status'], 'delivered')

    def test_client_kann_keine_generation_vorgeben(self):
        self.agent(1)
        job = self.queue('sperren')
        forged = {'protocol': 1, 'version': '0.6.0', 'capabilities': ALL, 'wait': 0, '_generation': 999}
        self.assertEqual(agent_server.heartbeat(app.con, 'fp1', forged)[1]['commands'][0]['id'], job)

    def test_geschlossene_verbindung_legt_zugestellten_auftrag_zurueck(self):
        self.agent(1)
        job = self.queue('sperren')
        status, answer = agent_server.heartbeat(app.con, 'fp1', {'protocol': 1, 'version': '0.6.0', 'capabilities': ALL, 'wait': 0},
                                                alive=lambda: False)
        self.assertEqual((status, answer['commands']), (200, []))
        row = self.job(job)
        self.assertEqual((row['status'], row['delivered_at']), ('pending', None))
        self.assertEqual([c['id'] for c in self.deliver()], [job], 'beim nächsten Verbindungsaufbau wird genau einmal zugestellt')
        self.assertEqual(self.deliver(), [])

    def test_zurueckgelegt_wird_nur_was_zugestellt_und_nicht_bestaetigt_ist(self):
        self.agent(1)
        job = self.queue('sperren')
        self.deliver()
        self.beat(1, result={'id': job, 'ok': True})
        self.assertEqual(agent_server.requeue_undelivered(app.con, [{'id': job}, {'id': 'fremd'}]), 0)
        self.assertEqual(self.job(job)['status'], 'success')


if __name__ == '__main__':
    unittest.main()
