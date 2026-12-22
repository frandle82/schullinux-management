#!/usr/bin/env python3
"""Zertifikatslebenszyklus 0.17.0 (certlife.py): Migration, Zustandsautomat, Erneuerung, Widerruf, Kanal; mTLS-Endpunkte in beiden Engines."""
import json, re, socket, sqlite3, ssl, threading, time, unittest
from pathlib import Path

import agent_channel
import agent_server
import certlife
import app
import tests.test_agent as base
from tests.test_agent_channel import Socket, BODY

ROOT = Path(__file__).resolve().parents[1]
DAY = 86400
NOW = 1_800_000_000


def memory():
    c = sqlite3.connect(':memory:')
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,enabled INTEGER NOT NULL DEFAULT 1)')
    agent_server.migrate(c)
    return c


def add_device(c, device_id, status='active', fp=None, enrolled=NOW - 10 * DAY, enabled=1):
    c.execute('INSERT INTO devices(id,name,enabled) VALUES(?,?,?)', (device_id, f'PC{device_id}', enabled))
    c.execute('INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,status) VALUES(?,?,?,?)', (device_id, fp or f'fp{device_id}', enrolled, status))
    c.commit()


class Signer:
    def __init__(self):
        self.count = 0

    def __call__(self, csr):
        self.count += 1
        return f'PEM-{self.count}', f'new{self.count}', 'CA'


class LifeTest(unittest.TestCase):
    def setUp(self):
        self.c = memory()
        certlife.migrate(self.c)
        add_device(self.c, 1)
        certlife.migrate(self.c)  # Nachfüllung
        self.sign = Signer()

    def rows(self, where='1'):
        return [tuple(r) for r in self.c.execute(f'SELECT fingerprint,state FROM agent_certs WHERE {where} ORDER BY created_at,fingerprint')]

    def renew(self, key='k1', fp='fp1', now=NOW, window=certlife.RENEW_WINDOW):
        return certlife.begin_renewal(self.c, 1, fp, 'csr', key, self.sign, 'CA', now=now, window=window)

    def due(self):
        self.c.execute("UPDATE agent_certs SET not_after=?,not_after_source='peer' WHERE fingerprint='fp1'", (NOW + 30 * DAY,))
        self.c.commit()

    # Migration

    def test_migration_is_idempotent_and_backfills_a_016_database(self):
        c = memory()
        add_device(c, 1)
        add_device(c, 2, status='revoked')
        c.execute('INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at) VALUES(99,"orphan",1)')  # Gerät gelöscht
        before = [tuple(r) for r in c.execute('SELECT * FROM agents ORDER BY device_id')]
        for _ in range(2):
            certlife.migrate(c)
            agent_server.migrate(c)
        got = {r[0]: r for r in c.execute('SELECT fingerprint,state,not_after,not_after_source,device_id FROM agent_certs')}
        self.assertEqual(set(got), {'fp1', 'fp2'})
        self.assertEqual((got['fp1'][1], got['fp2'][1]), ('active', 'revoked'))
        self.assertEqual((got['fp1'][2], got['fp1'][3]), (NOW - 10 * DAY + 825 * DAY, 'estimated'))
        self.assertEqual(before, [tuple(r) for r in c.execute('SELECT * FROM agents ORDER BY device_id')])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='0.17.0-certs'").fetchone()[0], 1)

    def test_at_most_one_active_and_one_pending_per_device(self):
        ins = "INSERT INTO agent_certs(fingerprint,device_id,state,created_at) VALUES(?,1,?,1)"
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.execute(ins, ('x', 'active'))
        self.c.execute(ins, ('p1', 'pending'))
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.execute(ins, ('p2', 'pending'))

    # authenticate

    def test_authenticate_purposes_and_states(self):
        a = certlife.authenticate
        self.assertEqual(a(self.c, 'fp1', 'agent', now=NOW), 1)
        self.assertEqual(a(self.c, 'fp1', 'renew', now=NOW), 1)
        with self.assertRaises(certlife.Refused) as r:
            a(self.c, 'fp1', 'confirm', now=NOW)
        self.assertEqual(r.exception.status, 403)
        with self.assertRaises(certlife.Refused) as r:
            a(self.c, 'nobody', 'agent', now=NOW)
        self.assertEqual(r.exception.status, 403)
        self.due()
        pending = self.renew()
        # pending: nur zur Bestätigung zugelassen, nie als Agent
        with self.assertRaises(certlife.Refused) as r:
            a(self.c, pending['fingerprint'], 'agent', now=NOW)
        self.assertEqual(r.exception.status, 403)
        self.assertEqual(a(self.c, pending['fingerprint'], 'confirm', now=NOW), 1)
        certlife.confirm_renewal(self.c, pending['fingerprint'], pending['renewal_id'], 'fp1', now=NOW)
        with self.assertRaises(certlife.Refused) as r:  # abgelöst: 409, kein 403
            a(self.c, 'fp1', 'agent', now=NOW)
        self.assertEqual((r.exception.status, r.exception.code), (409, 'superseded'))

    def test_expired_certificate_is_refused_but_an_estimate_never_refuses(self):
        self.c.execute("UPDATE agent_certs SET not_after=?,not_after_source='signed' WHERE fingerprint='fp1'", (NOW - 1,))
        with self.assertRaises(certlife.Refused) as r:
            certlife.authenticate(self.c, 'fp1', 'agent', now=NOW)
        self.assertEqual((r.exception.status, r.exception.code), (403, 'expired'))
        self.c.execute("UPDATE agent_certs SET not_after_source='estimated' WHERE fingerprint='fp1'")
        self.assertEqual(certlife.authenticate(self.c, 'fp1', 'agent', now=NOW), 1)
        # der echte Ablauf aus dem TLS-Handschlag überschreibt die Schätzung und gilt dann
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, 'fp1', 'agent', peer_not_after=NOW - 5, now=NOW)
        self.assertEqual(tuple(self.c.execute("SELECT not_after,not_after_source FROM agent_certs WHERE fingerprint='fp1'").fetchone()), (NOW - 5, 'peer'))

    def test_certificate_only_in_agents_is_adopted_and_replaces_the_old_active(self):
        # Rückfall auf 0.16.0: dort neu registriert, agents zeigt ein Zertifikat, das agent_certs nicht kennt
        self.c.execute("UPDATE agents SET certificate_fingerprint='fp-neu' WHERE device_id=1")
        self.assertEqual(certlife.authenticate(self.c, 'fp-neu', 'agent', now=NOW), 1)
        self.assertEqual(self.rows(), [('fp-neu', 'active'), ('fp1', 'revoked')] if self.rows()[0][0] == 'fp-neu' else [('fp1', 'revoked'), ('fp-neu', 'active')])
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, 'fp1', 'agent', now=NOW)

    def test_revoked_or_disabled_devices_are_refused(self):
        self.c.execute("UPDATE devices SET enabled=0")
        self.assertEqual(certlife.authenticate(self.c, 'fp1', 'agent', now=NOW), 1)
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, 'fp1', 'renew', now=NOW)
        self.c.execute("UPDATE agents SET status='revoked'")
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, 'fp1', 'agent', now=NOW)

    # Erneuerung

    def test_renewal_only_when_due(self):
        with self.assertRaises(certlife.Refused) as r:
            self.renew()
        self.assertEqual((r.exception.status, r.exception.code), (409, 'not_due'))
        self.due()
        done = self.renew()
        self.assertEqual((done['renewal_id'] != '', done['certificate'], done['ca']), (True, 'PEM-1', 'CA'))
        self.assertEqual(self.rows(), [('fp1', 'active'), ('new1', 'pending')])

    def test_same_key_is_the_same_pending_and_another_key_replaces_it(self):
        self.due()
        first = self.renew('k1')
        self.assertEqual(self.renew('k1', now=NOW + 5), first)
        self.assertEqual(self.sign.count, 1)
        second = self.renew('k2', now=NOW + 10)
        self.assertNotEqual(second['fingerprint'], first['fingerprint'])
        self.assertEqual(dict(self.rows())['new1'], 'revoked')
        self.assertEqual(dict(self.rows())['new2'], 'pending')
        # ein weiterer Schlüssel innerhalb von 24 h: 429
        with self.assertRaises(certlife.Refused) as r:
            self.renew('k3', now=NOW + 20)
        self.assertEqual((r.exception.status, r.exception.code), (429, 'rate'))
        self.assertEqual(self.renew('k2', now=NOW + 30), second)  # idempotent trotz Begrenzung
        # nach 24 h wieder möglich
        self.assertEqual(self.renew('k3', now=NOW + DAY + 100)['fingerprint'], 'new3')

    def test_confirm_swaps_atomically_and_is_idempotent(self):
        self.due()
        pending = self.renew()
        for wrong in (('x', 'fp1'), (pending['renewal_id'], 'fp-fremd')):
            with self.assertRaises(certlife.Refused):
                certlife.confirm_renewal(self.c, pending['fingerprint'], wrong[0], wrong[1], now=NOW)
        self.assertEqual(self.rows(), [('fp1', 'active'), ('new1', 'pending')])  # Fehlversuche ändern nichts
        done = certlife.confirm_renewal(self.c, pending['fingerprint'], pending['renewal_id'], 'fp1', now=NOW)
        self.assertEqual((done['device_id'], done['changed']), (1, True))
        self.assertEqual(dict(self.rows()), {'fp1': 'retiring', 'new1': 'active'})
        self.assertEqual(self.c.execute('SELECT certificate_fingerprint FROM agents').fetchone()[0], 'new1')  # Invariante
        self.assertFalse(certlife.confirm_renewal(self.c, 'new1', pending['renewal_id'], 'fp1', now=NOW + 5)['changed'])
        self.assertEqual(dict(self.rows()), {'fp1': 'retiring', 'new1': 'active'})
        self.assertEqual(certlife.authenticate(self.c, 'new1', 'confirm', now=NOW + 6), 1)  # wiederholte Bestätigung bleibt zugelassen

    def test_confirm_needs_the_previous_certificate_of_the_same_device(self):
        add_device(self.c, 2)
        self.due()
        pending = self.renew()
        with self.assertRaises(certlife.Refused):  # active eines anderen Geräts als Vorgänger
            certlife.confirm_renewal(self.c, pending['fingerprint'], pending['renewal_id'], 'fp2', now=NOW)
        self.assertEqual(dict(self.rows('device_id=1')), {'fp1': 'active', 'new1': 'pending'})

    def test_revocation_during_pending_blocks_the_confirmation(self):
        self.due()
        pending = self.renew()
        self.assertEqual(certlife.revoke_all(self.c, 1, 'test', now=NOW + 1), 2)
        self.assertEqual(set(s for _, s in self.rows()), {'revoked'})
        with self.assertRaises(certlife.Refused):
            certlife.authenticate(self.c, pending['fingerprint'], 'confirm', now=NOW + 2)
        with self.assertRaises(certlife.Refused):
            certlife.confirm_renewal(self.c, pending['fingerprint'], pending['renewal_id'], 'fp1', now=NOW + 2)

    def test_crash_before_confirm_keeps_the_old_certificate_and_after_confirm_it_is_idempotent(self):
        self.due()
        pending = self.renew()
        # Absturz des Agenten vor der Bestätigung: das alte gilt weiter, das pending verfällt nach 24 h
        self.assertEqual(certlife.authenticate(self.c, 'fp1', 'agent', now=NOW + 100), 1)
        self.assertEqual(certlife.sweep(self.c, NOW + DAY - 1), {'pending': 0, 'retiring': 0})
        self.assertEqual(certlife.sweep(self.c, NOW + DAY), {'pending': 1, 'retiring': 0})
        with self.assertRaises(certlife.Refused):
            certlife.confirm_renewal(self.c, pending['fingerprint'], pending['renewal_id'], 'fp1', now=NOW + DAY + 1)
        # Absturz nach der Bestätigung (Antwort verloren): zweiter Versuch mit demselben Paar
        again = self.renew('k9', now=NOW + 2 * DAY)
        certlife.confirm_renewal(self.c, again['fingerprint'], again['renewal_id'], 'fp1', now=NOW + 2 * DAY)
        self.assertFalse(certlife.confirm_renewal(self.c, again['fingerprint'], again['renewal_id'], 'fp1', now=NOW + 2 * DAY + 9)['changed'])

    def test_retiring_is_revoked_after_seven_days(self):
        self.due()
        p = self.renew()
        certlife.confirm_renewal(self.c, p['fingerprint'], p['renewal_id'], 'fp1', now=NOW)
        self.assertEqual(certlife.sweep(self.c, NOW + 7 * DAY - 1)['retiring'], 0)
        self.assertEqual(certlife.sweep(self.c, NOW + 7 * DAY)['retiring'], 1)
        self.assertEqual(dict(self.rows()), {'fp1': 'revoked', 'new1': 'active'})

    def test_reenroll_revokes_everything_and_keeps_the_device(self):
        self.due()
        self.renew()
        certlife.reenroll(self.c, 1, 'fp-neu', NOW)
        self.c.execute("UPDATE agents SET certificate_fingerprint='fp-neu' WHERE device_id=1")  # setzt in der Praxis enroll()
        self.assertEqual(dict(self.rows()), {'fp1': 'revoked', 'new1': 'revoked', 'fp-neu': 'active'})
        self.assertEqual(certlife.authenticate(self.c, 'fp-neu', 'agent', now=NOW), 1)

    def test_status_for_the_device_list(self):
        caps = lambda: self.c.execute("UPDATE agents SET capabilities=?", (json.dumps([certlife.CAPABILITY]),))
        self.assertEqual(certlife.status(self.c, 1, NOW)['state'], 'nicht unterstützt')
        caps()
        s = certlife.status(self.c, 1, NOW)
        self.assertEqual((s['state'], s['not_after_source'], s['warn']), ('ok', 'estimated', False))
        self.due()
        self.assertEqual(certlife.status(self.c, 1, NOW)['state'], 'bald')
        p = self.renew()
        self.assertEqual(certlife.status(self.c, 1, NOW)['state'], 'ausstehend')
        certlife.confirm_renewal(self.c, p['fingerprint'], p['renewal_id'], 'fp1', now=NOW + 1)
        s = certlife.status(self.c, 1, NOW + 2)
        self.assertEqual((s['state'], s['last_renewal']), ('ok', NOW + 1))
        self.assertEqual(certlife.status(self.c, 1, NOW + 900 * DAY)['state'], 'abgelaufen')

    def test_status_shows_only_failures_of_the_current_certificate(self):
        """C17-023: Ein verworfener Antrag vor dem jetzigen Zertifikat ist erledigt, einer danach nicht."""
        self.due()
        self.renew()
        certlife.reenroll(self.c, 1, 'fp-neu', NOW + 10)
        status = lambda: certlife.status(self.c, 1, NOW + 20, window=10**10)['error']
        self.assertEqual(status(), '')
        self.c.execute("UPDATE agent_certs SET created_at=? WHERE fingerprint='new1'", (NOW + 15,))
        self.assertEqual(status(), 'Erneuerung fehlgeschlagen')

    def test_state_of_distinguishes_revoked_from_superseded(self):
        self.due()
        p = self.renew()
        self.assertEqual(certlife.state_of(self.c, 'fp1'), 'active')
        certlife.confirm_renewal(self.c, p['fingerprint'], p['renewal_id'], 'fp1', now=NOW)
        self.assertEqual(certlife.state_of(self.c, 'fp1'), 'retiring')
        certlife.revoke_all(self.c, 1)
        self.assertEqual(certlife.state_of(self.c, 'new1'), 'revoked')


class StructureTest(unittest.TestCase):
    MODULES = [p for p in ROOT.glob('*.py')]

    def test_only_app_imports_app_and_leaf_modules_import_nothing_of_the_project(self):
        names = {p.stem for p in self.MODULES}
        for path in self.MODULES:
            found = set(re.findall(r'^\s*(?:import|from)\s+([A-Za-z_][\w]*(?:\s*,\s*[A-Za-z_]\w*)*)', path.read_text(), re.M))
            found = {n.strip() for chunk in found for n in chunk.split(',')}
            project = found & (names - {path.stem})
            if path.stem not in ('app', 'manage'):
                self.assertNotIn('app', project, f'{path.name} importiert app')
            if path.stem in ('storage', 'certlife'):
                self.assertEqual(project, set(), f'{path.name} ist ein Blattmodul')

    def test_no_sql_on_the_fingerprint_outside_certlife_registration_and_migration(self):
        allowed = {'certlife.py'}
        for path in self.MODULES:
            if path.name in allowed:
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if 'certificate_fingerprint' not in line:
                    continue
                # erlaubt: Tabellenanlage, Registrierung (INSERT) und die reine Anzeige der Spalte in der Verwaltung
                ok = any(k in line for k in ('CREATE TABLE IF NOT EXISTS agents', 'INSERT OR REPLACE INTO agents', 'item["certificate_fingerprint"]'))
                self.assertTrue(ok, f'{path.name}:{number}: {line.strip()[:100]}')


class Endpoints(base.AgentTest):
    """Echte mTLS-Verbindungen. Die Unterklassen setzen die Engine."""
    engine = 'threads'

    def setUp(self):
        if type(self) is Endpoints:
            self.skipTest('Basis')
        if self._testMethodName not in Endpoints.__dict__ and self._testMethodName not in type(self).__dict__:
            self.skipTest('geerbert')
        super().setUp()

    def start_server(self):
        server = agent_server.make_server({'bind': '127.0.0.1', 'port': 0, 'server_names': ['127.0.0.1', 'localhost'], 'engine': self.engine}, app.DATA, app.con)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        if hasattr(server, 'ready'):
            self.assertTrue(server.ready.wait(10))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def context(self, crt=None, key=None):
        context = ssl.create_default_context(cafile=str(base.client.STATE / 'ca.crt'))
        context.load_cert_chain(crt or base.client.STATE / 'client.crt', key or base.client.STATE / 'client.key')
        return context

    def post(self, port, path, body, context=None):
        return base.client.post(f'https://127.0.0.1:{port}', path, body, context or self.context())

    def new_pair(self, name):
        key, request = self.base / f'{name}.key', self.base / f'{name}.csr'
        agent_server.openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        agent_server.openssl('req', '-new', '-key', str(key), '-subj', '/CN=pc', '-out', str(request))
        return key, request.read_text()

    def print_of(self, pem):
        return agent_server.fingerprint(ssl.PEM_cert_to_DER_cert(pem))

    def make_due(self):
        # Der TLS-Handschlag überschreibt not_after mit dem echten Ablauf (825 Tage); "fällig" heißt hier ein größeres Fenster.
        patcher = unittest.mock.patch.object(certlife, 'RENEW_WINDOW', 900 * DAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_renewal_over_mtls_end_to_end(self):
        port = self.start_server()
        self.install_client(port)
        old = self.print_of((base.client.STATE / 'client.crt').read_text())
        status, value = self.post(port, '/v1/renew', {'protocol': 1, 'csr': self.new_pair('n1')[1]})
        self.assertEqual((status, value.get('code')), (409, 'not_due'))
        self.make_due()
        key, csr = self.new_pair('n2')
        status, first = self.post(port, '/v1/renew', {'protocol': 1, 'csr': csr})
        self.assertEqual(status, 200, first)
        self.assertEqual(self.post(port, '/v1/renew', {'protocol': 1, 'csr': csr})[1]['renewal_id'], first['renewal_id'])
        (self.base / 'n2.crt').write_text(first['certificate'])
        new_context = self.context(self.base / 'n2.crt', key)
        # pending darf noch nicht melden, nur bestätigen
        self.assertEqual(self.post(port, '/v1/heartbeat', {'protocol': 1, 'version': '1', 'capabilities': []}, new_context)[0], 403)
        self.assertEqual(self.post(port, '/v1/renew/confirm', {'protocol': 1, 'renewal_id': first['renewal_id'], 'previous_fingerprint': 'x' * 64}, new_context)[0], 403)
        # das alte Zertifikat kann nicht selbst bestätigen (es ist nicht pending)
        self.assertEqual(self.post(port, '/v1/renew/confirm', {'protocol': 1, 'renewal_id': first['renewal_id'], 'previous_fingerprint': old})[0], 403)
        done = {'protocol': 1, 'renewal_id': first['renewal_id'], 'previous_fingerprint': old}
        self.assertEqual(self.post(port, '/v1/renew/confirm', done, new_context)[0], 200)
        self.assertEqual(self.post(port, '/v1/renew/confirm', done, new_context)[0], 200)  # idempotent
        beat = {'protocol': 1, 'version': base.client.VERSION, 'capabilities': ['heartbeat']}
        self.assertEqual(self.post(port, '/v1/heartbeat', beat, new_context)[0], 200)
        self.assertEqual(self.post(port, '/v1/heartbeat', beat)[0], 409)  # abgelöst, nicht 403
        with app.con() as c:
            self.assertEqual(c.execute('SELECT certificate_fingerprint FROM agents').fetchone()[0], self.print_of(first['certificate']))

    def test_renewal_is_refused_for_a_revoked_agent_and_bad_requests(self):
        port = self.start_server()
        self.install_client(port)
        self.make_due()
        self.assertEqual(self.post(port, '/v1/renew', {'protocol': 1, 'csr': 'kein Antrag'})[0], 400)
        self.assertEqual(self.post(port, '/v1/renew', {'protocol': 2, 'csr': 'x'})[0], 400)
        self.assertEqual(self.post(port, '/v1/renew', {'protocol': 1, 'csr': self.csr('secp384r1')})[0], 400)
        self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)
        self.assertEqual(self.post(port, '/v1/renew', {'protocol': 1, 'csr': self.new_pair('n3')[1]})[0], 403)

    def test_revocation_while_pending_cannot_be_confirmed(self):
        port = self.start_server()
        self.install_client(port)
        old = self.print_of((base.client.STATE / 'client.crt').read_text())
        self.make_due()
        key, csr = self.new_pair('n4')
        _, first = self.post(port, '/v1/renew', {'protocol': 1, 'csr': csr})
        (self.base / 'n4.crt').write_text(first['certificate'])
        self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)
        status = self.post(port, '/v1/renew/confirm', {'protocol': 1, 'renewal_id': first['renewal_id'], 'previous_fingerprint': old}, self.context(self.base / 'n4.crt', key))[0]
        self.assertEqual(status, 403)
        with app.con() as c:
            self.assertEqual({r[0] for r in c.execute('SELECT state FROM agent_certs')}, {'revoked'})

    def test_reenrollment_revokes_all_certificates_of_the_device(self):
        port = self.start_server()
        self.install_client(port)
        self.install_client(port)
        with app.con() as c:
            rows = [tuple(r) for r in c.execute('SELECT device_id,state FROM agent_certs ORDER BY created_at,rowid')]
        self.assertEqual(sorted(s for _, s in rows), ['active', 'revoked'])
        self.assertEqual({d for d, _ in rows}, {1})
        self.assertEqual(self.agents()[0]['certificate']['state'], 'nicht unterstützt')


class ThreadEndpoints(Endpoints):
    engine = 'threads'


class AsyncEndpoints(Endpoints):
    engine = 'async'

    def test_channel_closes_with_4409_after_the_renewal_is_confirmed_and_4403_on_revocation(self):
        port = self.start_server()
        self.install_client(port)
        old = self.print_of((base.client.STATE / 'client.crt').read_text())
        ws = Socket(port, self.context())
        self.addCleanup(ws.close)
        self.assertEqual(ws.status(), 101)
        ws.message()
        self.make_due()
        key, csr = self.new_pair('n5')
        _, first = self.post(port, '/v1/renew', {'protocol': 1, 'csr': csr})
        (self.base / 'n5.crt').write_text(first['certificate'])
        self.assertEqual(self.post(port, '/v1/renew/confirm', {'protocol': 1, 'renewal_id': first['renewal_id'], 'previous_fingerprint': old},
                                   self.context(self.base / 'n5.crt', key))[0], 200)
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_SUPERSEDED})
        # neuer Kanal mit dem neuen Zertifikat; Widerruf schließt ihn mit 4403
        second = Socket(port, self.context(self.base / 'n5.crt', key))
        self.addCleanup(second.close)
        self.assertEqual(second.status(), 101)
        second.message()
        self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)
        self.assertEqual(second.message(), {'close': agent_channel.CLOSE_REVOKED})
        self.assertEqual(Socket(port, self.context(self.base / 'n5.crt', key)).status(), 403)


import unittest.mock  # noqa: E402  (nach den Klassen, nur für make_due)

if __name__ == '__main__':
    unittest.main()
