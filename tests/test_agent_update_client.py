#!/usr/bin/env python3
"""Agent 0.7.0 und Root-Helfer für zentrale Updates: Annahme, Download, Vorprüfung, Übergabe, Statusmeldung."""
import json, os, tempfile, time, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

from tests.test_agent_update import make_package

ROOT = Path(__file__).resolve().parents[1]
agent = SourceFileLoader('slmc_agent_update', str(ROOT / 'client/schullinux-agent')).load_module()
helper = SourceFileLoader('slmc_helper_update', str(ROOT / 'client/schullinux-helper')).load_module()
JOB = 'a' * 32


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        (self.dir / 'state').mkdir()
        (self.dir / 'trust').mkdir()
        self.kid = {}
        self.folder = make_package(self.dir, self.kid, '0.10.0')
        (self.dir / 'state/agent.json').write_text(json.dumps({'agent_url': 'https://server:8444', 'device_id': 1}))
        self.updater = ROOT / 'client/schullinux-updater'
        self.helper_calls = []
        self.helper_answer = {'ok': True, 'executed': True}
        (self.dir / 'os-release').write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
        for patcher in (patch.object(agent, 'STATE', self.dir / 'state'), patch.object(agent, 'TRUST_DIR', self.dir / 'trust'),
                        patch.object(agent, 'UPDATER', self.updater), patch.object(agent, 'UPDATE_STATUS', self.dir / 'status.json'),
                        patch.object(agent, 'HELPER', str(self.dir / 'helper.sock')), patch.object(agent, 'LINK', None),
                        patch.object(agent, 'SEEN', agent.collections.OrderedDict()), patch.object(agent, 'MODES', {}),
                        patch.object(agent, 'UPDATE', {}), patch.object(agent, 'helper', self.fake_helper),
                        patch.object(agent, 'fetch', self.fake_fetch), patch.object(agent.ssl, 'create_default_context', lambda **k: type('C', (), {'minimum_version': None, 'load_cert_chain': lambda s, *a: None})())):
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.dir / 'helper.sock').touch()
        self.served = {n: (self.folder / n).read_bytes() for n in agent.UPDATE_FILES}
        # Das Betriebssystem des Prüfers ist hier das des Testrechners; die Prüfung liest os-release über die Wurzel des Updaters.
        self.up = agent.load_updater()
        self.os_patch = patch.object(self.up, 'check_os', lambda manifest: None)
        self.os_patch.start()
        self.addCleanup(self.os_patch.stop)
        patch.object(agent, 'load_updater', lambda: self.up).start()
        self.addCleanup(patch.stopall)

    def fake_helper(self, request):
        self.helper_calls.append(request)
        return self.helper_answer

    def fake_fetch(self, url, path, limit, context):
        name = path.rsplit('/', 1)[1]
        raw = self.served[name]
        if len(raw) > limit:
            raise ValueError('Download zu groß')
        return raw

    def command(self, **kw):
        import hashlib
        return {'id': JOB, 'action': 'agent-update', 'version': '0.10.0', 'server_version': '0.13.0',
                'manifest_sha256': hashlib.sha256(self.served['manifest.json']).hexdigest(), **kw}

    def run_update(self, **kw):
        agent.start_update(self.command(**kw), time.monotonic())
        for thread in [t for t in agent.threading.enumerate() if t.name == 'agent-update']:
            thread.join(10)
        return dict(agent.UPDATE)


class AcceptTest(Case):
    def test_the_capability_needs_helper_updater_and_trust(self):
        self.assertIn('agent-update', agent.capabilities())
        with patch.object(agent, 'TRUST_DIR', self.dir / 'keine-schluessel'):
            self.assertNotIn('agent-update', agent.capabilities())

    def test_a_valid_package_is_downloaded_prechecked_and_handed_over(self):
        state = self.run_update()
        self.assertEqual(state['state'], 'installing', state)
        self.assertEqual(self.helper_calls, [{'action': 'agent-update', 'job': JOB, 'version': '0.10.0', 'server_version': '0.13.0'}])
        stage = self.dir / 'state/update' / JOB
        self.assertEqual(sorted(p.name for p in stage.iterdir()), sorted(agent.UPDATE_FILES))

    def test_a_manifest_that_is_not_the_announced_one_is_refused(self):
        state = self.run_update(manifest_sha256='0' * 64)
        self.assertEqual((state['state'], state['code']), ('failed', 'signature'))
        self.assertEqual(self.helper_calls, [])

    def test_a_bad_signature_or_unknown_key_stops_before_the_helper(self):
        self.served['manifest.sig'] = b'x' * 70
        state = self.run_update()
        self.assertEqual((state['state'], state['code']), ('failed', 'signature'))
        self.assertEqual(self.helper_calls, [])

    def test_an_incompatible_server_version_is_refused(self):
        state = self.run_update(server_version='0.12.0')
        self.assertEqual((state['state'], state['code']), ('failed', 'server-incompatible'))

    def test_an_agent_that_is_not_older_is_refused(self):
        with patch.object(agent, 'VERSION', '0.10.0'):
            state = self.run_update()
        self.assertEqual(state['code'], 'not-newer')

    def test_a_running_remote_control_defers_the_update(self):
        agent.MODES['x'] = 'steuern'
        state = self.run_update()
        self.assertEqual((state['state'], state['code']), ('failed', 'busy'))
        self.assertEqual(self.helper_calls, [])

    def test_a_refusing_helper_is_reported_not_hidden(self):
        self.helper_answer = {'ok': False, 'error': 'Nicht gestartet (läuft bereits ein Update?)', 'code': 'busy'}
        state = self.run_update()
        self.assertEqual(state['state'], 'failed')
        self.assertIn('läuft bereits', state['error'])

    def test_a_download_failure_is_reported(self):
        def broken(url, path, limit, context):
            raise ValueError('Download abgelehnt (HTTP 404)')
        with patch.object(agent, 'fetch', broken):
            state = self.run_update()
        self.assertEqual(state['state'], 'failed')

    def test_malformed_commands_do_nothing_and_a_replay_is_ignored(self):
        for bad in ({'id': 'x'}, {'id': JOB, 'version': '0.7', 'manifest_sha256': 'a' * 64, 'server_version': '0.13.0'},
                    {'id': JOB, 'version': '0.7.0', 'manifest_sha256': 'zz', 'server_version': '0.13.0'},
                    {'id': JOB, 'version': '0.7.0', 'manifest_sha256': 'a' * 64, 'server_version': '../x'}):
            agent.start_update(bad, 0)
            self.assertEqual(agent.UPDATE, {})
        self.run_update()
        calls = len(self.helper_calls)
        self.run_update()
        self.assertEqual(len(self.helper_calls), calls)

    def test_without_the_updater_the_failure_is_reported_instead_of_ignored(self):
        with patch.object(agent, 'UPDATER', self.dir / 'fehlt'):
            agent.start_update(self.command(), 0)
        self.assertEqual(agent.UPDATE['code'], 'unsupported')


class FollowUpTest(Case):
    """C17-011: Scheitert der Updater nach der Übergabe, ohne dass der Agent neu startet, nimmt der Agent weitere Aufträge an."""
    JOB2 = 'b' * 32

    def status(self, state, job=JOB, at=None, **kw):
        (self.dir / 'status.json').write_text(json.dumps({'job': job, 'state': state, 'version': '0.10.0', 'error': kw.get('error', ''),
                                                           'code': kw.get('code', ''), 'at': int(time.time()) if at is None else at}))

    def hand_over(self):
        self.assertEqual(self.run_update()['state'], 'installing')
        self.assertEqual(len(self.helper_calls), 1)

    def test_a_failed_update_after_the_handover_does_not_block_the_next_job(self):
        self.hand_over()
        self.status('failed', error='Prüfsumme stimmt nicht', code='checksum')
        state = self.run_update(id=self.JOB2)
        self.assertEqual(len(self.helper_calls), 2, 'der zweite Auftrag wurde nicht übergeben')
        self.assertEqual((state['job'], state['state']), (self.JOB2, 'installing'))

    def test_the_failure_of_the_first_job_is_still_reported(self):
        self.hand_over()
        self.status('failed', error='Prüfsumme stimmt nicht', code='checksum')
        report = agent.update_report()
        self.assertEqual((report['job'], report['state'], report['code']), (JOB, 'failed', 'checksum'))

    def test_a_running_updater_still_blocks_a_second_job(self):
        self.hand_over()
        self.status('checking')
        self.run_update(id=self.JOB2)
        self.assertEqual(len(self.helper_calls), 1)
        self.assertEqual(agent.UPDATE['job'], JOB)

    def test_a_status_of_another_job_does_not_release_the_agent(self):
        self.hand_over()
        self.status('failed', job='c' * 32)
        self.run_update(id=self.JOB2)
        self.assertEqual(len(self.helper_calls), 1)

    def test_an_updater_that_never_reports_blocks_only_for_a_limited_time(self):
        self.hand_over()
        agent.UPDATE['handed_over'] = time.time() - agent.UPDATE_STALE - 1
        self.run_update(id=self.JOB2)
        self.assertEqual(len(self.helper_calls), 2)

    def test_success_and_restored_also_release_the_agent(self):
        for final in ('success', 'restored'):
            with self.subTest(final):
                agent.UPDATE.clear()
                agent.SEEN.clear()
                self.helper_calls.clear()
                self.hand_over()
                self.status(final)
                self.run_update(id=self.JOB2)
                self.assertEqual(len(self.helper_calls), 2)


class ReportTest(Case):
    def test_progress_comes_from_memory_until_the_updater_takes_over(self):
        agent.UPDATE.update(job=JOB, state='verifying', version='0.7.0', error='', code='')
        self.assertEqual(agent.update_report()['state'], 'verifying')
        (self.dir / 'status.json').write_text(json.dumps({'job': JOB, 'state': 'checking', 'version': '0.7.0', 'at': int(time.time())}))
        self.assertEqual(agent.update_report()['state'], 'checking')

    def test_after_the_agent_restarted_the_status_file_is_reported_for_a_while(self):
        (self.dir / 'status.json').write_text(json.dumps({'job': JOB, 'state': 'success', 'version': '0.7.0', 'at': int(time.time())}))
        self.assertEqual(agent.update_report(), {'job': JOB, 'state': 'success', 'version': '0.7.0', 'error': '', 'code': ''})
        (self.dir / 'status.json').write_text(json.dumps({'job': JOB, 'state': 'success', 'version': '0.7.0', 'at': int(time.time()) - 3600}))
        self.assertIsNone(agent.update_report())

    def test_a_foreign_or_garbled_status_file_is_ignored(self):
        agent.UPDATE.update(job=JOB, state='downloading', version='0.7.0')
        (self.dir / 'status.json').write_text(json.dumps({'job': 'b' * 32, 'state': 'success', 'version': '0.7.0', 'at': int(time.time())}))
        self.assertEqual(agent.update_report()['job'], JOB)
        (self.dir / 'status.json').write_text('{kaputt')
        self.assertEqual(agent.update_report()['state'], 'downloading')

    def test_the_health_file_is_written_after_an_accepted_report(self):
        agent.write_health()
        health = json.loads((self.dir / 'state/health.json').read_text())
        self.assertEqual((health['version'], health['ok']), (agent.VERSION, True))


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = patch.object(helper, 'run', lambda args, timeout: self.calls.append(args) or type('R', (), {'returncode': 0, 'stdout': b''})())
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(helper.os.path, 'isfile', lambda p: True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, request):
        return helper.handle(json.dumps(request))

    def test_update_starts_only_the_fixed_updater_with_validated_arguments(self):
        answer = self.ask({'action': 'agent-update', 'job': JOB, 'version': '0.7.0', 'server_version': '0.13.0'})
        self.assertTrue(answer['ok'])
        args = self.calls[0]
        self.assertEqual(args[0], helper.SYSTEMD_RUN)
        self.assertEqual(args[-5:], [helper.UPDATER, 'apply', JOB, '0.7.0', '0.13.0'])
        self.assertIn('--unit=schullinux-agent-update', args)

    def test_restore_starts_only_restore(self):
        self.assertTrue(self.ask({'action': 'agent-restore', 'job': JOB})['ok'])
        self.assertEqual(self.calls[0][-3:], [helper.UPDATER, 'restore', JOB])

    def test_everything_else_is_refused_and_starts_nothing(self):
        for bad in ({'action': 'agent-update', 'job': JOB, 'version': '0.7.0'},
                    {'action': 'agent-update', 'job': JOB, 'version': '0.7.0', 'server_version': '0.13.0', 'path': '/tmp/x'},
                    {'action': 'agent-update', 'job': '../../x', 'version': '0.7.0', 'server_version': '0.13.0'},
                    {'action': 'agent-update', 'job': JOB, 'version': '0.7.0; id', 'server_version': '0.13.0'},
                    {'action': 'agent-update', 'job': JOB, 'version': 7, 'server_version': '0.13.0'},
                    {'action': 'agent-restore', 'job': JOB, 'extra': 1}, {'action': 'agent-restore'}, {'action': 'run', 'cmd': 'id'}):
            self.assertFalse(self.ask(bad)['ok'], bad)
        self.assertEqual(self.calls, [])

    def test_a_second_update_while_one_runs_is_not_started(self):
        patcher = patch.object(helper, 'run', lambda args, timeout: type('R', (), {'returncode': 1, 'stdout': b''})())
        patcher.start()
        self.addCleanup(patcher.stop)
        answer = self.ask({'action': 'agent-update', 'job': JOB, 'version': '0.7.0', 'server_version': '0.13.0'})
        self.assertEqual((answer['ok'], answer['code']), (False, 'busy'))


if __name__ == '__main__':
    unittest.main()
