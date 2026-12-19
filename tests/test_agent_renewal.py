#!/usr/bin/env python3
"""Zertifikatserneuerung des Agenten 0.9.0 (Konzept 0.17.0, 8.5): echtes openssl, gefälschter Server und gefälschte Uhr, kein Netzwerk."""
import json, os, subprocess, tempfile, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
agent = SourceFileLoader('slmc_agent_renewal', str(ROOT / 'client/schullinux-agent')).load_module()
DAY = 86400


def openssl(*args, cwd=None):
    return subprocess.run(['openssl', *args], check=True, capture_output=True, text=True, cwd=cwd).stdout


class Crash(BaseException):
    """Simulierter Absturz (kein Exception-Handler des Agenten darf ihn schlucken)."""


class RenewalCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(os.path.realpath(tmp.name))
        self.state, self.ca = self.dir / 'state', self.dir / 'ca'
        self.state.mkdir(mode=0o700)
        self.ca.mkdir()
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', 'ca.key', cwd=self.ca)
        openssl('req', '-new', '-x509', '-sha256', '-key', 'ca.key', '-subj', '/CN=ca', '-days', '3650', '-out', 'ca.crt', cwd=self.ca)
        (self.state / 'ca.crt').write_text((self.ca / 'ca.crt').read_text())
        (self.state / 'agent.json').write_text(json.dumps({'agent_url': 'https://127.0.0.1:1', 'device_id': 1}))
        self.issue_pair(self.state / 'client.crt', self.state / 'client.key', days=30)
        self.old_fp = agent.cert_fingerprint(self.state / 'client.crt')
        self.now = 1.7e9
        self.calls, self.script, self.contexts = [], {}, []
        for patcher in (patch.object(agent, 'STATE', self.state), patch.dict(agent.RENEW, {'next_check': 0.0, 'logged': None, 'status': 'ok'}),
                        patch.object(agent, 'CERT_CACHE', {}), patch.object(agent, 'post', self.post), patch.object(agent, 'close_channel', MagicMock()),
                        patch.object(agent, 'renewal_context', self.context), patch.object(agent.random, 'uniform', lambda a, b: 0.0),
                        patch.object(agent.time, 'time', lambda: self.now)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = self.cert_start() + DAY  # die Uhr steht einen Tag nach der Ausstellung

    # --- Hilfen
    def issue(self, csr_pem, days, serial):
        (self.ca / 'req.csr').write_text(csr_pem)
        return openssl('x509', '-req', '-in', 'req.csr', '-CA', 'ca.crt', '-CAkey', 'ca.key', '-sha256', '-set_serial', str(serial), '-days', str(days), cwd=self.ca).split('Getting')[0]

    def issue_pair(self, crt, key, days):
        openssl('ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(key))
        os.chmod(key, 0o600)
        crt.write_text(self.issue(openssl('req', '-new', '-key', str(key), '-subj', '/CN=pc'), days, 7))

    def cert_start(self):
        return agent.cert_times(self.state / 'client.crt')[0]

    def post(self, url, path, body, context, pin=None):
        self.calls.append((path, json.loads(json.dumps(body)), context))
        handler = self.script.get(path)
        if isinstance(handler, BaseException):
            raise handler
        return handler(body) if callable(handler) else handler

    def context(self, certificate, key):
        self.contexts.append((Path(certificate).name, Path(key).name))
        return ('kontext', Path(certificate).name, Path(key).name)

    def server_issues(self, days=825, renewal_id='r1'):
        """Der Server signiert den Antrag und gibt das Zertifikat zurück."""
        return lambda body: (200, {'renewal_id': renewal_id, 'certificate': self.issue(body['csr'], days, 8), 'ca': 'x', 'not_after': 1})

    def tick(self):
        agent.RENEW['next_check'] = 0.0
        agent.renewal_tick()

    def paths(self, path):
        return [c for c in self.calls if c[0] == path]

    def active_pair_loads(self):
        return agent.pair_matches(self.state / 'client.crt', self.state / 'client.key')

    def leftovers(self):
        return sorted(p.name for p in self.state.iterdir() if p.name.startswith(('client.crt.', 'client.key.', 'renew')))

    def due(self):
        self.now = agent.cert_times(self.state / 'client.crt')[1] - 10 * DAY


class RenewalFlowTest(RenewalCase):
    def test_a_certificate_with_more_than_sixty_days_left_is_not_renewed(self):
        self.issue_pair(self.state / 'client.crt', self.state / 'client.key', days=200)
        self.now = agent.cert_times(self.state / 'client.crt')[0] + DAY
        self.tick()
        self.assertEqual((self.calls, self.leftovers()), ([], []))
        self.assertEqual(agent.cert_report()['state'], 'ok')

    def test_a_due_certificate_is_renewed_and_swapped_after_the_counter_proof(self):
        self.due()
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
        old_key = (self.state / 'client.key').read_text()
        self.tick()
        self.assertEqual([c[0] for c in self.calls], ['/v1/renew', '/v1/renew/confirm'])
        self.assertEqual(self.contexts, [('client.crt', 'client.key'), ('client.crt.new', 'client.key.new')])  # Antrag alt, Gegenbeweis neu
        confirm = self.paths('/v1/renew/confirm')[0][1]
        self.assertEqual((confirm['renewal_id'], confirm['previous_fingerprint']), ('r1', self.old_fp))
        self.assertNotEqual(agent.cert_fingerprint(self.state / 'client.crt'), self.old_fp)
        self.assertTrue(self.active_pair_loads())
        self.assertNotEqual((self.state / 'client.key').read_text(), old_key)
        self.assertEqual(oct((self.state / 'client.key').stat().st_mode & 0o777), '0o600')
        self.assertEqual(self.leftovers(), [])  # keine Reste, kein Zustand
        agent.close_channel.assert_called_once()

    def test_the_private_key_never_leaves_the_client(self):
        self.due()
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
        self.tick()
        for _, body, _ in self.calls:
            self.assertNotIn('PRIVATE KEY', json.dumps(body))
        self.assertIn('BEGIN CERTIFICATE REQUEST', self.paths('/v1/renew')[0][1]['csr'])
        self.assertEqual(set(self.paths('/v1/renew')[0][1]), {'protocol', 'csr'})

    def test_the_random_delay_postpones_the_request_without_losing_it(self):
        self.due()
        with patch.object(agent.random, 'uniform', lambda a, b: 3600.0):
            self.tick()
            self.assertEqual(self.calls, [])
            self.assertEqual(agent.cert_report()['state'], 'due')
        self.now += 3601
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
        self.tick()
        self.assertEqual(len(self.calls), 2)  # die Verzögerung überlebt den Neustart (renew.json)

    def test_an_old_or_unwilling_server_means_a_silent_pause_of_24_hours(self):
        for status in (404, 409, 429, 403):
            self.setUp()
            self.due()
            self.script = {'/v1/renew': (status, {'error': 'x'})}
            self.tick()
            self.assertEqual(len(self.calls), 1, status)
            self.assertEqual(self.leftovers(), ['renew.json'], status)  # nur die Pause; der neue Schlüssel ist weg
            self.now += DAY - 10
            self.tick()
            self.assertEqual(len(self.calls), 1, status)  # noch Pause
            self.now += 20
            self.tick()
            self.assertEqual(len(self.calls), 2, status)  # danach ein neuer Versuch
            self.assertTrue(self.active_pair_loads())

    def test_a_refused_confirmation_discards_the_new_pair_and_keeps_the_old_one(self):
        self.due()
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (403, {})}
        crt = (self.state / 'client.crt').read_text()
        self.tick()
        self.assertEqual((self.state / 'client.crt').read_text(), crt)
        self.assertTrue(self.active_pair_loads())
        self.assertEqual(self.leftovers(), ['renew.json'])
        self.tick()
        self.assertEqual(len(self.calls), 2)  # Pause statt Dauerfeuer

    def test_a_network_failure_keeps_the_pending_pair_and_the_restart_confirms_first(self):
        self.due()
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': OSError('weg')}
        self.tick()
        self.assertEqual(sorted(self.leftovers()), ['client.crt.new', 'client.key.new', 'renew.json'])
        self.assertTrue(self.active_pair_loads())
        self.calls.clear()
        self.script = {'/v1/renew': AssertionError('kein zweiter Antrag'), '/v1/renew/confirm': (200, {})}
        self.tick()  # "Neustart": vorhandenes .new wird zuerst bestätigt
        self.assertEqual([c[0] for c in self.calls], ['/v1/renew/confirm'])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.calls[0][1]['previous_fingerprint'], self.old_fp)

    def test_a_crash_after_the_key_was_made_reuses_the_key(self):
        self.due()
        self.script = {'/v1/renew': Crash()}
        with self.assertRaises(Crash):
            self.tick()
        key = (self.state / 'client.key.new').read_text()
        self.assertEqual(oct((self.state / 'client.key.new').stat().st_mode & 0o777), '0o600')
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
        self.tick()
        self.assertEqual(agent.cert_report()['state'], 'ok')
        self.assertIn(key, (self.state / 'client.key').read_text())  # derselbe Schlüssel, derselbe öffentliche Schlüssel im Antrag

    def test_every_crash_point_of_the_swap_leaves_a_consistent_and_finishable_state(self):
        for crash_at in (1, 2, 3, 4):  # os.replace/fsync innerhalb von commit_swap
            self.setUp()
            self.due()
            self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
            real, count = os.replace, [0]

            def replace(a, b, *args, **kwargs):
                if Path(a).name in ('client.key.new', 'client.crt.new') and Path(b).name in ('client.key', 'client.crt'):
                    count[0] += 1
                    if count[0] == crash_at:
                        raise Crash()
                return real(a, b, *args, **kwargs)
            with patch.object(os, 'replace', replace):
                try:
                    self.tick()
                except Crash:
                    pass
            context = agent.ssl.create_default_context()
            agent.load_pair(context)  # heilt oder lädt das unveränderte alte Paar: nie ein unbrauchbarer Zustand
            self.assertTrue(self.active_pair_loads(), crash_at)
            self.script = {'/v1/renew': AssertionError('kein neuer Antrag'), '/v1/renew/confirm': (200, {})}
            self.tick()
            self.assertTrue(self.active_pair_loads(), crash_at)
            self.assertEqual(self.leftovers(), [], crash_at)

    def test_a_certificate_that_does_not_fit_is_rejected_and_the_old_one_stays(self):
        self.due()
        other = self.dir / 'fremd'
        self.issue_pair(other.with_suffix('.crt'), other.with_suffix('.key'), days=825)  # gehört nicht zum neuen Schlüssel
        foreign = other.with_suffix('.crt').read_text()
        self.script = {'/v1/renew': (200, {'renewal_id': 'r1', 'certificate': foreign, 'ca': 'x'}), '/v1/renew/confirm': AssertionError('nie')}
        self.tick()
        self.assertEqual([c[0] for c in self.calls], ['/v1/renew'])
        self.assertTrue(self.active_pair_loads())
        self.assertEqual(self.leftovers(), ['renew.json'])

    def test_a_planted_link_is_never_written_through(self):
        self.due()
        victim = self.dir / 'fremd.txt'
        victim.write_text('bleibt')
        (self.state / 'client.key.new').symlink_to(victim)
        (self.state / 'client.crt.new.tmp').symlink_to(victim)
        self.script = {'/v1/renew': self.server_issues(), '/v1/renew/confirm': (200, {})}
        self.tick()
        self.assertEqual(victim.read_text(), 'bleibt')
        self.assertTrue(self.active_pair_loads())
        self.assertEqual(self.leftovers(), [])


class ExpiredAndCapabilityTest(RenewalCase):
    def test_an_expired_certificate_never_tries_to_renew_itself(self):
        self.now = agent.cert_times(self.state / 'client.crt')[1] + 1
        self.script = {'/v1/renew': AssertionError('nie')}
        with patch('sys.stderr') as err:
            self.tick()
            self.tick()
        self.assertEqual((self.calls, self.leftovers()), ([], []))
        self.assertEqual(agent.cert_report()['state'], 'expired')
        self.assertLess(agent.cert_report()['days_left'], 0)
        self.assertEqual(err.write.call_args_list.count(err.write.call_args_list[0]), 1) if err.write.call_args_list else None

    def test_a_wrong_clock_never_triggers_a_renewal(self):
        self.now = self.cert_start() - 10 * DAY
        self.tick()
        self.assertEqual(self.calls, [])
        self.assertEqual(agent.cert_report()['state'], 'clock')

    def test_the_report_has_only_lifetime_and_state(self):
        report = agent.cert_report()
        self.assertEqual(set(report), {'not_after', 'days_left', 'state'})
        self.assertNotIn('KEY', json.dumps(report))

    def test_the_capability_is_reported_with_a_certificate_and_dropped_for_an_old_server(self):
        self.assertIn(agent.CERT_RENEW, agent.capabilities())
        (self.state / 'client.crt').unlink()
        self.assertNotIn(agent.CERT_RENEW, agent.capabilities())

    def test_an_old_server_rejecting_slash_capabilities_gets_a_second_report_without_them(self):
        sent = []

        def channel(settings, context, body):
            return None

        def post(url, path, body, context, pin=None):
            sent.append(list(body['capabilities']))
            return (400, {'error': 'Meldung ungültig'}) if any('/' in c for c in body['capabilities']) else (200, {'commands': []})
        with patch.object(agent, 'post', post), patch.object(agent, 'channel_beat', channel), patch.object(agent, 'LINK', None), \
                patch.object(agent, 'SLASH_BLOCK', 0.0), patch.object(agent, 'update_report', lambda: None), \
                patch.object(agent.ssl, 'create_default_context', MagicMock()):
            self.assertEqual(agent.beat(), {'commands': []})
            self.assertIn(agent.CERT_RENEW, sent[0])
            self.assertEqual([c for c in sent[1] if '/' in c], [])
            self.assertEqual(len(sent), 2)
            agent.beat()
            self.assertEqual(len(sent), 3)  # danach gleich ohne (eine Stunde lang), kein erneuter Fehlschlag
            self.assertNotIn(agent.CERT_RENEW, sent[2])


if __name__ == '__main__':
    unittest.main()
