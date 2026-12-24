#!/usr/bin/env python3
"""Agent 0.9.0 und Root-Helfer: Aufträge, Prüfung, Frist, Wiederholung, Rückmeldung, Notfallfreigabe. Ohne Root, X11 und Veyon."""
import json, os, socket, subprocess, sys, tempfile, threading, time, types, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
agent = SourceFileLoader('slmc_agent_jobs', str(ROOT / 'client/schullinux-agent')).load_module()
helper = SourceFileLoader('slmc_helper_jobs', str(ROOT / 'client/schullinux-helper')).load_module()
JOB = 'a' * 32


class Link:
    """Sitzungs-Agent aus Sicht des Agenten: antwortet mit dem, was der Test vorgibt."""

    def __init__(self, caps=None, answer=None, apps=('firefox', 'thunar')):
        self.caps = list(agent.SESSION_CAPS) if caps is None else caps
        self.report = {'user': 'schueler', 'graphical': True, 'screen_lock': False, 'input_lock': False, 'apps': list(apps)}
        self.apps, self.answer, self.requests, self.up = list(apps), answer or {'ok': True, 'executed': True}, [], True
        self.preview = self.control = False
        self.events = []
        self.tampered = False  # ein Programm der Sitzung blendet das Sperrfenster gleich wieder aus

    def sync(self, sessions):
        for message, _ in self.requests:
            key = {'lock': 'screen_lock', 'input-lock': 'input_lock'}.get(message.get('op'))
            if key and not self.tampered:
                self.report[key] = True
        return sessions

    def connected(self):
        return self.up

    def request(self, message, timeout=8):
        self.requests.append((message, timeout))
        return self.answer(message) if callable(self.answer) else self.answer


class AgentCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.helper_socket = self.dir / 'helper.sock'
        for patcher in (patch.object(agent, 'HELPER', str(self.helper_socket)), patch.object(agent, 'LINK', None),
                        patch.object(agent, 'INTERNET_CONF', self.dir / 'nicht-da'), patch.object(agent, 'SEEN', agent.collections.OrderedDict()),
                        patch.object(agent, 'WAITING', {}), patch.object(agent, 'HELD', {}), patch.object(agent, 'SENT', {'interrupted': False}),
                        patch.object(agent, 'STATE', self.dir), patch.object(agent, 'EMERGENCY', self.dir / 'unlock'), patch.dict(os.environ, {'SCHULLINUX_NO_CHANNEL': '1'})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.helper_calls = []

    def link(self, **kwargs):
        link = Link(**kwargs)
        patcher = patch.object(agent, 'LINK', link)
        patcher.start()
        self.addCleanup(patcher.stop)
        return link

    def with_helper(self, answer=None):
        self.helper_socket.touch()
        patcher = patch.object(agent, 'helper', lambda request: self.helper_calls.append(request) or (answer or {'ok': True, 'executed': True}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_job(self, action, params=None, job=JOB, ttl=60, **extra):
        command = {'id': job, 'action': action, 'params': {} if params is None else params, 'ttl': ttl, **extra}
        return agent.execute(command, received=time.monotonic())


class VersionAndCapabilityTest(AgentCase):
    def test_version_and_protocol(self):
        self.assertEqual((agent.VERSION, agent.PROTOCOL), ('0.9.16', 1))

    def test_the_agent_needs_no_veyon(self):
        self.assertNotIn('veyon', (ROOT / 'client/schullinux-agent').read_text().lower())
        # Jede Auftragsart läuft ohne einen einzigen Unterprozess (nur die Registrierung ruft openssl).
        self.link()
        self.with_helper()
        with patch.object(agent.subprocess, 'run', side_effect=AssertionError('Unterprozess')), \
                patch.object(agent.subprocess, 'Popen', side_effect=AssertionError('Unterprozess')):
            for number, (action, params) in enumerate((('screen-lock', {'text': 'x', 'seconds': 60}), ('screen-unlock', {}),
                                                       ('input-lock', {'seconds': 60}), ('input-unlock', {}),
                                                       ('message', {'text': 'x'}), ('launch', {'app': 'firefox'}),
                                                       ('open-url', {'url': 'https://example.org/'}), ('user-info', {}),
                                                       ('logout', {}), ('reboot', {}), ('shutdown', {}))):
                self.assertTrue(self.run_job(action, params, job='j%d' % number)['ok'], action)

    def test_without_a_session_or_helper_only_the_base_is_reported(self):
        self.assertEqual(agent.capabilities(), ['heartbeat'])

    def test_power_actions_need_only_the_helper_socket(self):
        self.helper_socket.touch()
        self.assertEqual(agent.capabilities(), ['heartbeat', 'logout', 'reboot', 'shutdown'])

    def test_session_actions_are_reported_only_when_the_session_agent_confirms_them(self):
        link = self.link(caps=['screen-lock', 'message', 'user-info'])
        link.up = False
        self.assertEqual(agent.capabilities(), ['heartbeat'])  # nicht verbunden: nichts
        link.up = True
        self.assertEqual(agent.capabilities(), ['heartbeat', 'live', 'screen-lock', 'message', 'user-info'])
        link.caps = []  # älterer Sitzungs-Agent: keine neuen Fähigkeiten
        self.assertEqual(agent.capabilities(), ['heartbeat', 'live'])
        self.assertLessEqual(len(['heartbeat', 'internet-lock', 'live', 'preview', 'control', *agent.SESSION_CAPS, *agent.POWER_ACTIONS,
                                 'agent-update', 'agent-restore', agent.EXAM_CLOSE, agent.CERT_RENEW]), 20)  # Grenze des Servers


class ValidationTest(AgentCase):
    def test_valid_parameters_are_cleaned_to_exactly_the_contract(self):
        c = agent.clean_params
        self.assertEqual(c('screen-lock', {'text': 'Ä\nö', 'seconds': 10, 'x': 1}), {'text': 'Ä\nö', 'seconds': 10})
        self.assertEqual(c('screen-lock', {'text': '', 'seconds': 14400}), {'text': '', 'seconds': 14400})
        self.assertEqual(c('input-lock', {'seconds': 3600}), {'seconds': 3600})
        self.assertEqual(c('message', {'text': 'Hallo', 'extra': 1}), {'text': 'Hallo', 'sender': '', 'confirm': False})
        self.assertEqual(c('message', {'text': 'x' * 1000, 'sender': 'y' * 80, 'confirm': True})['confirm'], True)
        self.assertEqual(c('launch', {'app': 'libreoffice-writer', 'args': ['x']}), {'app': 'libreoffice-writer'})
        self.assertEqual(c('open-url', {'url': 'http://a.de/?q=1'}), {'url': 'http://a.de/?q=1'})
        for action in ('screen-unlock', 'input-unlock', 'user-info', 'logout', 'reboot', 'shutdown'):
            self.assertEqual(c(action, {'beliebig': 'x'}), {})
        self.assertEqual(c('logout', None), {})

    def test_invalid_parameters_are_refused(self):
        bad = (('screen-lock', {'text': 'x', 'seconds': 9}), ('screen-lock', {'text': 'x', 'seconds': 14401}),
               ('screen-lock', {'text': 'x', 'seconds': True}), ('screen-lock', {'text': 'x', 'seconds': '60'}),
               ('screen-lock', {'text': 'x' * 501, 'seconds': 60}), ('screen-lock', {'text': 'a\x07', 'seconds': 60}),
               ('screen-lock', {'text': 'a\u202eb', 'seconds': 60}), ('screen-lock', {'text': 3, 'seconds': 60}),
               ('screen-lock', {'seconds': 60.0}), ('screen-lock', []), ('screen-lock', 'x'),
               ('input-lock', {'seconds': 3601}), ('input-lock', {}), ('input-lock', {'seconds': float('nan')}),
               ('message', {'text': ''}), ('message', {'text': ' \n '}), ('message', {'text': 'x' * 1001}),
               ('message', {'text': 'x', 'sender': 'x' * 81}), ('message', {'text': 'x', 'sender': 'a\nb'}),
               ('message', {'text': 'x', 'confirm': 'true'}), ('message', {'text': 'x', 'confirm': 1}), ('message', {'text': None}),
               ('launch', {'app': ''}), ('launch', {'app': 'Firefox'}), ('launch', {'app': 'a' * 41}), ('launch', {'app': '../sh'}),
               ('launch', {'app': 'a;b'}), ('launch', {'app': '-x'}), ('launch', {'app': 'x\n'}), ('launch', {'app': ['firefox']}),
               ('launch', {}), ('open-url', {}), ('open-url', {'url': 7}))
        for action, params in bad:
            with self.assertRaises(ValueError, msg=(action, params)):
                agent.clean_params(action, params)

    def test_malicious_addresses_are_refused(self):
        for url in ('javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'file:///etc/passwd', 'data:text/html,<b>', 'ftp://a.de/', 'vbscript:x',
                    'http://', 'https:///x', '//a.de', 'a.de', 'http://u:p@a.de/', 'http://a@evil.de/', 'http://a.de/ b', 'http://a.de/\n',
                    'http://a.de/\r\nHost: x', 'http://a.de/\x00', 'http://a.de\\@b.de', 'http://a.de:70000/', 'http://[::1/', ' http://a.de',
                    'http://a.de/\u202e', 'http://a.de/' + 'a' * 2000, '-x', ''):
            with self.assertRaises(ValueError, msg=url):
                agent.clean_url(url)
        for url in ('http://a.de', 'https://a.de/p?q=%27;id|x&r=$(x)#f', 'https://[::1]:8443/', 'HTTP://A.DE', 'https://bücher.de/ü'):
            self.assertEqual(agent.clean_url(url), url)

    def test_parsing_of_what_the_session_agent_reports_is_strict(self):
        report = agent.parse_report({'report': {'user': 'schueler', 'graphical': True, 'screen_lock': 1, 'input_lock': True,
                                                'apps': ['firefox', 'Bad', 'x;y', 5, 'firefox', 'a' * 41] + ['app%d' % i for i in range(10)]}})
        self.assertEqual((report['user'], report['graphical'], report['screen_lock'], report['input_lock']), ('schueler', True, False, True))
        self.assertEqual(len(agent.parse_report({'report': {'apps': ['a%d' % i for i in range(60)]}})['apps']), 32)
        self.assertTrue(all(agent.APP_PATTERN.fullmatch(a) for a in report['apps']))
        self.assertEqual(report['apps'].count('firefox'), 1)
        for junk in (None, {}, {'report': 'x'}, {'report': {'user': 'a b\n'}}, {'report': {'user': 'x' * 33}}):
            parsed = agent.parse_report(junk)
            self.assertEqual((parsed['user'], parsed['graphical'], parsed['apps']), (None, False, []))
        self.assertEqual(agent.parse_caps({'capabilities': ['message', 'reboot', 'screen-lock', 5, 'shell']}), ['screen-lock', 'message'])
        self.assertEqual(agent.parse_caps({'capabilities': 'message'}), [])
        events = [{'id': JOB, 'event': 'shown'}, {'id': JOB, 'event': 'gone'}, {'id': 'a b', 'event': 'shown'}, 'x', {'id': 5, 'event': 'shown'},
                  {'id': JOB, 'event': 'acknowledged', 'extra': 1}] + [{'id': JOB, 'event': 'shown'}] * 20
        parsed = agent.parse_events({'events': events})
        self.assertEqual(parsed[:2], [{'id': JOB, 'event': 'shown'}, {'id': JOB, 'event': 'acknowledged'}])
        self.assertLessEqual(len(parsed), 8)


class JobRulesTest(AgentCase):
    def test_expired_jobs_are_never_executed(self):
        link = self.link()
        for number, ttl in enumerate((0, -1, -0.5, float('nan'), float('inf'), '60', None, True)):
            answer = agent.execute({'id': 't%d' % number, 'action': 'screen-unlock', 'params': {}, **({} if ttl is None else {'ttl': ttl})},
                                   received=time.monotonic())
            self.assertFalse(answer['ok'], ttl)
            self.assertEqual((answer['code'], answer['executed']), ('expired' if ttl in (0, -1, -0.5) else 'invalid', False), ttl)
        self.assertEqual(link.requests, [])

    def test_the_time_since_arrival_counts_against_the_deadline(self):
        link = self.link()
        late = time.monotonic() - 11  # der Auftrag lag 11 s bei einem Abgleich
        answer = agent.execute({'id': JOB, 'action': 'screen-unlock', 'params': {}, 'ttl': 10}, received=late)
        self.assertEqual((answer['code'], answer['executed']), ('expired', False))
        self.assertEqual(link.requests, [])
        fresh = agent.execute({'id': 'b' * 32, 'action': 'screen-unlock', 'params': {}, 'ttl': 10}, received=time.monotonic() - 1)
        self.assertTrue(fresh['ok'])

    def test_the_same_job_is_never_executed_twice(self):
        link = self.link()
        self.assertTrue(self.run_job('screen-unlock')['ok'])
        self.assertIsNone(self.run_job('screen-unlock'))  # zweite Zustellung: nichts tun, nichts melden
        self.assertIsNone(self.run_job('screen-unlock', ttl=-5))
        self.assertEqual(len(link.requests), 1)

    def test_the_last_256_ids_are_remembered(self):
        self.link()
        for number in range(agent.SEEN_LIMIT):
            self.run_job('screen-unlock', job='j%d' % number)
        self.assertIsNone(self.run_job('screen-unlock', job='j0'))
        self.assertIsNone(self.run_job('screen-unlock', job='j255'))
        self.run_job('screen-unlock', job='neu')  # verdrängt die älteste
        self.assertEqual(len(agent.SEEN), agent.SEEN_LIMIT)
        self.assertTrue(self.run_job('screen-unlock', job='j0')['ok'])

    def test_an_expired_job_is_still_remembered(self):
        link = self.link()
        self.run_job('screen-unlock', ttl=0)
        self.assertIsNone(self.run_job('screen-unlock', ttl=60))
        self.assertEqual(link.requests, [])

    def test_unknown_actions_and_bad_ids_are_refused_without_effect(self):
        link = self.link()
        for action in ('format-disk', 'shell', 'reboot; id', '', None, 5, ['reboot'], 'REBOOT', 'live', 'internet'):
            answer = self.run_job(action)
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'unsupported', False), action)
        for job in ('', 'a b', 'x' * 65, None, 5, ['a'], 'a/b', 'a\n'):
            answer = agent.execute({'id': job, 'action': 'screen-unlock', 'params': {}, 'ttl': 60}, received=time.monotonic())
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'invalid', False), job)
            self.assertLessEqual(len(answer['id']), 64)
        self.assertEqual(link.requests, [])

    def test_invalid_parameters_run_nothing(self):
        link = self.link()
        self.with_helper()
        answer = self.run_job('open-url', {'url': 'javascript:alert(1)'})
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'invalid', False))
        self.assertEqual((link.requests, self.helper_calls), ([], []))

    def test_no_session_means_nothing_executed(self):
        for action, params in (('screen-lock', {'text': 'x', 'seconds': 60}), ('input-lock', {'seconds': 60}),
                               ('message', {'text': 'x'}), ('launch', {'app': 'firefox'}), ('open-url', {'url': 'https://a.de/'}),
                               ('user-info', {})):
            answer = self.run_job(action, params, job='n' + action)  # kein Sitzungs-Agent
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'no-session', False), action)
        link = self.link()
        link.up = False  # die grafische Sitzung ist weg
        answer = self.run_job('screen-lock', {'text': 'x', 'seconds': 60}, job='weg')
        self.assertEqual((answer['code'], answer['executed']), ('no-session', False))

    def test_an_old_session_agent_is_unsupported(self):
        link = self.link(caps=[])
        answer = self.run_job('message', {'text': 'x'})
        self.assertEqual((answer['code'], answer['executed']), ('unsupported', False))
        self.assertEqual(link.requests, [])
        link = self.link(caps=list(agent.SESSION_CAPS), answer={'ok': False, 'error': 'Aktion nicht erlaubt'})
        answer = self.run_job('message', {'text': 'x'}, job='b' * 32)
        self.assertEqual((answer['code'], answer['executed']), ('unsupported', False))

    def test_a_program_the_client_does_not_list_is_not_available(self):
        link = self.link(apps=('firefox',))
        answer = self.run_job('launch', {'app': 'geany'})
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'not-available', False))
        self.assertEqual(link.requests, [])
        self.assertTrue(self.run_job('launch', {'app': 'firefox'}, job='b' * 32)['ok'])

    def test_user_info_comes_from_the_session_report(self):
        self.link()
        answer = self.run_job('user-info')
        self.assertEqual((answer['ok'], answer['data']['user'], answer['data']['graphical']), (True, 'schueler', True))
        self.assertEqual(set(answer['data']), {'user', 'graphical', 'hostname'})


class SessionJobResultTest(AgentCase):
    def test_only_the_cleaned_parameters_and_the_job_id_reach_the_session_agent(self):
        link = self.link()
        self.run_job('open-url', {'url': 'https://a.de/', 'cmd': 'id', 'args': ['x']})
        message, timeout = link.requests[0]
        self.assertEqual(message, {'op': 'open-url', 'id': JOB, 'url': 'https://a.de/'})
        self.assertEqual(timeout, agent.JOB_TIMEOUT)
        self.run_job('screen-lock', {'text': 'Pause', 'seconds': 120}, job='b' * 32)
        self.assertEqual(link.requests[1][0], {'op': 'lock', 'id': 'b' * 32, 'text': 'Pause', 'seconds': 120})
        self.run_job('screen-unlock', job='c' * 32)
        self.assertEqual(link.requests[2][0]['op'], 'unlock')

    def test_the_result_has_the_contract_fields_and_limits(self):
        long = 'x' * 900
        self.link(answer={'ok': True, 'executed': True, 'running': True, 'data': {'a': 1}, 'error': 'ignoriert', 'code': 'busy'})
        answer = self.run_job('message', {'text': 'x', 'confirm': True})
        self.assertEqual(answer, {'id': JOB, 'ok': True, 'error': '', 'executed': True, 'running': True, 'data': {'a': 1}})
        self.assertIn(JOB, agent.WAITING)  # wartet auf den Klick
        self.link(answer={'ok': False, 'error': long, 'code': 'busy', 'executed': False, 'data': {'k': long * 2}})
        answer = self.run_job('input-lock', {'seconds': 60}, job='b' * 32)
        self.assertEqual((answer['ok'], answer['code'], answer['executed'], len(answer['error'])), (False, 'busy', False, 300))
        self.assertNotIn('data', answer)  # über 1 KB

    def test_untrusted_answers_are_sanitised(self):
        self.link(answer={'ok': 'yes', 'executed': 'ja', 'running': 1, 'code': 'weird', 'data': 'x', 'error': 5})
        answer = self.run_job('message', {'text': 'x'})
        self.assertEqual(answer, {'id': JOB, 'ok': False, 'error': '5', 'code': 'failed'})
        self.link(answer={'ok': False, 'code': 'x' * 100})
        self.assertEqual(self.run_job('message', {'text': 'x'}, job='b' * 32)['code'], 'failed')

    def test_a_silent_session_agent_is_a_failure_with_unknown_execution(self):
        self.link(answer=lambda message: None)
        answer = self.run_job('message', {'text': 'x'})
        self.assertEqual((answer['ok'], answer['code']), (False, 'failed'))
        self.assertNotIn('executed', answer)  # "möglicherweise ausgeführt"

    def test_a_message_without_confirmation_does_not_wait(self):
        self.link(answer={'ok': True, 'executed': True})
        self.run_job('message', {'text': 'x'})
        self.assertEqual(agent.WAITING, {})


class ReviveSessionTest(AgentCase):
    """C17-019: Fehlt während einer Sperre der Sitzungs-Agent samt Aufseher, startet ihn der Helfer; die Lehrkraft erfährt es."""

    def setUp(self):
        super().setUp()
        self.now = 100.0
        for patcher in (patch.object(agent, 'REVIVE', {'lost': None, 'tried': None}), patch.object(agent.time, 'monotonic', lambda: self.now)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def locked(self):
        link = self.link()
        self.with_helper()
        self.assertTrue(self.run_job('screen-lock', {'text': '', 'seconds': 600})['ok'])
        link.report['screen_lock'] = True
        return link

    def after(self, seconds):
        self.now += seconds
        agent.restore_held()

    def test_a_missing_session_agent_is_started_after_the_grace_period_and_not_in_a_hurry(self):
        link = self.locked()
        link.up = False
        self.after(0)
        self.after(agent.REVIVE_AFTER - 1)
        self.assertEqual((self.helper_calls, agent.status_report()['lock_interrupted']), ([], False))
        self.after(1)
        self.assertEqual((self.helper_calls, agent.status_report()['lock_interrupted']), ([{'action': 'session-restart'}], True))
        self.after(3)
        self.assertEqual(len(self.helper_calls), 1)
        self.after(agent.REVIVE_EVERY)
        self.assertEqual(len(self.helper_calls), 2)

    def test_a_short_reconnect_is_no_interruption(self):
        link = self.locked()
        link.up = False
        self.after(0)
        link.up = True
        self.after(5)
        link.up = False
        self.after(20)
        self.assertEqual((self.helper_calls, agent.interrupted()), ([], False))

    def test_without_a_lock_nothing_is_started(self):
        link = self.link()
        self.with_helper()
        link.up = False
        self.after(0)
        self.after(60)
        self.assertEqual(self.helper_calls, [])

    def test_a_lifted_lock_is_reported_until_the_teacher_ends_it(self):
        link = self.locked()
        link.report['screen_lock'] = False
        agent.restore_held()
        self.assertTrue(agent.status_report()['lock_interrupted'])
        agent.HELD.clear()
        agent.load_held()
        self.assertTrue(agent.interrupted(), 'überlebt einen Neustart dieses Agenten')
        self.run_job('screen-unlock', job='b' * 32)
        self.assertFalse(agent.status_report()['lock_interrupted'])


class HeldLockTest(AgentCase):
    """C17-019: Ein beendeter Sitzungs-Agent hebt eine Sperre nicht auf."""

    def locked(self, **kwargs):
        link = self.link(**kwargs)
        self.assertTrue(self.run_job('screen-lock', {'text': 'Klausur', 'seconds': 600})['ok'])
        link.requests.clear()
        link.report['screen_lock'] = False   # neu gestarteter Sitzungs-Agent
        return link

    def test_a_lost_lock_is_set_again_with_the_remaining_time(self):
        link = self.locked()
        agent.restore_held()
        message = link.requests[0][0]
        self.assertEqual((message['op'], message['text']), ('lock', 'Klausur'))
        self.assertTrue(590 <= message['seconds'] <= 600)
        agent.restore_held()
        self.assertEqual(len(link.requests), 1, 'wiederhergestellt: nicht noch einmal')

    def test_a_lock_that_does_not_hold_is_not_reported_as_active(self):
        link = self.locked()
        link.tampered = True
        agent.restore_held()
        self.assertFalse(link.report['screen_lock'])
        agent.restore_held()
        self.assertEqual(len(link.requests), 2, 'weiter versuchen')

    def test_input_lock_is_restored_too(self):
        link = self.link()
        self.run_job('input-lock', {'seconds': 60})
        link.requests.clear()
        link.report['input_lock'] = False
        agent.restore_held()
        self.assertEqual(link.requests[0][0]['op'], 'input-lock')

    def test_a_held_lock_survives_a_restart_of_this_agent(self):
        link = self.locked()
        agent.HELD.clear()
        agent.load_held()
        agent.restore_held()
        self.assertEqual(link.requests[0][0]['op'], 'lock')

    def test_an_intact_lock_and_a_missing_session_are_left_alone(self):
        link = self.locked()
        link.report['screen_lock'] = True
        agent.restore_held()
        link.report['screen_lock'], link.caps = False, []
        agent.restore_held()
        self.assertEqual(link.requests, [])
        self.assertIn('screen-lock', agent.HELD)

    def test_a_lock_is_held_before_the_session_agent_answers(self):
        """C17-029: Abbruch zwischen Zustellung und Antwort; nach dem Neustart wird die Sperre gehalten, ohne „unterbrochen“."""
        link = self.locked()
        agent.HELD.clear()
        answer = link.request

        def crash(*args, **kwargs):
            raise SystemExit('Abbruch')
        link.request = crash
        with self.assertRaises(SystemExit):
            self.run_job('screen-lock', {'seconds': 600, 'text': 'x'}, job='c' * 32)
        link.request, link.requests[:] = answer, []
        agent.HELD.clear()
        agent.load_held()
        self.assertIn('screen-lock', agent.HELD)
        agent.restore_held()
        self.assertEqual(link.requests[0][0]['op'], 'lock')
        self.assertFalse(agent.interrupted())
        self.assertNotIn('pending', agent.HELD['screen-lock'])

    def test_unlock_ends_the_hold_even_if_the_session_agent_cannot_answer(self):
        self.locked()
        self.link(caps=[])
        self.assertFalse(self.run_job('screen-unlock', job='b' * 32)['ok'])
        self.assertEqual(agent.HELD, {})

    def test_logout_by_the_teacher_ends_the_hold(self):
        self.locked()
        self.with_helper()
        self.run_job('logout', job='b' * 32)
        self.assertEqual(agent.HELD, {})

    def test_emergency_release_on_the_device_wins(self):
        link = self.locked()
        agent.EMERGENCY.write_text('1')
        os.utime(agent.EMERGENCY, (time.time() + 5,) * 2)
        agent.restore_held()
        self.assertEqual((link.requests, agent.HELD), ([], {}))

    def test_an_expired_lock_is_forgotten_and_a_failed_lock_is_not_held(self):
        link = self.locked()
        agent.HELD['screen-lock']['until'] = time.time() + 5
        agent.restore_held()
        self.assertEqual((link.requests, agent.HELD), ([], {}))
        self.link(answer={'ok': False, 'error': 'x', 'code': 'failed', 'executed': False})
        self.run_job('screen-lock', {'text': 'x', 'seconds': 60}, job='c' * 32)
        self.assertEqual(agent.HELD, {})

    def test_the_wait_between_heartbeats_checks_locally(self):
        link = self.locked()
        link.sync = MagicMock(return_value=[])
        agent.HELD['screen-lock']['interrupted'] = 1
        agent.SENT['interrupted'] = True  # schon gemeldet: die Pause läuft ganz
        clock = [0.0]
        with patch.object(agent.time, 'monotonic', lambda: clock[0]), patch.object(agent, 'CHANNEL', None), \
                patch.object(agent.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s)):
            agent.idle(25)
        self.assertGreaterEqual(link.sync.call_count, 7)
        self.assertEqual(clock[0], 25)

    def test_an_interruption_noticed_after_the_last_report_ends_the_next_wait(self):
        link = self.locked()
        link.report['screen_lock'] = True
        link.sync = MagicMock(return_value=[])
        agent.HELD['screen-lock']['interrupted'] = 1  # nach dem Zusammenstellen der letzten Meldung bemerkt
        clock = [0.0]
        with patch.object(agent.time, 'monotonic', lambda: clock[0]), patch.object(agent, 'CHANNEL', None), \
                patch.object(agent.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s)):
            agent.idle(25)
        self.assertEqual(clock[0], agent.HELD_CHECK)

    def test_a_tampered_but_restored_window_is_reported_as_interrupted(self):
        link = self.locked()
        link.report.update(screen_lock=True, tampered=True)
        agent.restore_held()
        report = agent.status_report()
        self.assertEqual((report['lock_interrupted'], 'tampered' in report, link.requests), (True, False, []))
        self.assertEqual(agent.parse_report({'report': {'tampered': True}})['tampered'], True)
        self.assertNotIn('tampered', agent.parse_report({'report': {'tampered': 'ja'}}))

    def test_a_new_interruption_ends_the_wait_so_it_is_reported_at_once(self):
        link = self.locked()
        link.sync = MagicMock(return_value=[])
        clock = [0.0]
        with patch.object(agent.time, 'monotonic', lambda: clock[0]), patch.object(agent, 'CHANNEL', None), \
                patch.object(agent.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s)):
            agent.idle(25)
        self.assertEqual((clock[0], agent.interrupted()), (agent.HELD_CHECK, True))


class PowerTest(AgentCase):
    def test_power_actions_send_exactly_the_action_name_to_the_helper(self):
        self.with_helper()
        for number, action in enumerate(('logout', 'reboot', 'shutdown')):
            answer = self.run_job(action, {'path': '/bin/sh', 'cmd': 'id'}, job='p%d' % number)
            self.assertEqual(answer, {'id': 'p%d' % number, 'ok': True, 'error': '', 'executed': True})
        self.assertEqual(self.helper_calls, [{'action': 'logout'}, {'action': 'reboot'}, {'action': 'shutdown'}])

    def test_helper_failures_keep_their_meaning(self):
        self.with_helper({'ok': False, 'error': 'Keine Schülersitzung angemeldet', 'code': 'no-session', 'executed': False})
        answer = self.run_job('logout')
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'no-session', False))

    def test_without_the_helper_socket_nothing_runs(self):
        answer = self.run_job('reboot')
        self.assertEqual((answer['code'], answer['executed']), ('unsupported', False))

    def test_an_unreachable_helper_means_nothing_was_sent(self):
        answer = agent.helper({'action': 'reboot'})  # kein Socket unter diesem Pfad
        self.assertEqual((answer['ok'], answer['executed']), (False, False))

    def test_helper_round_trip_over_a_unix_socket(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as short:
            path = os.path.join(short, 'h.sock')
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(path)
            server.listen(1)
            seen = []

            def serve():
                connection, _ = server.accept()
                with connection, connection.makefile('rwb') as stream:
                    seen.append(json.loads(stream.readline()))
                    stream.write(b'{"ok": true, "executed": true}\n')
                    stream.flush()
            thread = threading.Thread(target=serve)
            thread.start()
            with patch.object(agent, 'HELPER', path):
                self.assertEqual(agent.helper({'action': 'shutdown'}), {'ok': True, 'executed': True})
            thread.join(5)
            server.close()
        self.assertEqual(seen, [{'action': 'shutdown'}])


class SessionRestartTest(unittest.TestCase):
    """Der Helfer startet nur den festen Sitzungs-Agenten, nur in der X11-Sitzung von schueler, gebunden an deren Anmeldung."""
    SESSION = {'Name': 'schueler', 'Type': 'x11', 'State': 'active', 'Display': ':0', 'Scope': 'session-c2.scope'}

    def restart(self, number='c2', code=0, **changes):
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            out = b''
            if args[1] == 'show-user':
                out = number.encode()
            elif args[1] == 'show-session':
                out = '\n'.join(f'{k}={v}' for k, v in {**self.SESSION, **changes}.items()).encode()
            return types.SimpleNamespace(returncode=code if args[0] == helper.SYSTEMD_RUN else 0, stdout=out)
        account = types.SimpleNamespace(pw_uid=1001, pw_gid=1001, pw_dir='/home/schueler')
        with patch.object(helper.subprocess, 'run', run), patch.object(helper.pwd, 'getpwnam', lambda name: account):
            return helper.handle(b'{"action": "session-restart"}'), [c for c in calls if c[0] == helper.SYSTEMD_RUN]

    def test_the_agent_starts_as_the_student_bound_to_the_login(self):
        answer, started = self.restart()
        self.assertEqual(answer, {'ok': True, 'executed': True})
        argv = started[0]
        self.assertEqual(argv[-3:], ['/usr/bin/python3', '-I', '/usr/local/libexec/schullinux-session-agent'])
        for part in ('--uid=1001', '--unit=schullinux-session-restore', '--property=BindsTo=session-c2.scope', '--setenv=DISPLAY=:0',
                     '--setenv=XAUTHORITY=/home/schueler/.Xauthority'):
            self.assertIn(part, argv)

    def test_no_graphical_student_session_starts_nothing(self):
        for case in ({'number': ''}, {'Type': 'tty'}, {'State': 'closing'}, {'Name': 'root'}, {'Display': ':0 --uid=0'}, {'Scope': 'x.service'}):
            answer, started = self.restart(**case)
            self.assertEqual((answer['ok'], answer['code'], started), (False, 'no-session', []), case)

    def test_extra_keys_are_refused_and_a_failed_start_is_reported(self):
        self.assertEqual(helper.handle(b'{"action": "session-restart", "user": "root"}'), {'ok': False, 'error': 'Aktion nicht erlaubt'})
        self.assertFalse(self.restart(code=1)[0]['ok'])


class HelperTest(unittest.TestCase):
    """Der Root-Helfer: nur feste Aktionen; Befehle, Pfade und Argumente kommen nie vom Aufrufer."""

    def run_helper(self, line, **results):
        calls = []

        def run(args, **kwargs):
            calls.append((args, kwargs))
            code = results.get(args[1] if args[0] == helper.SYSTEMD_RUN else args[1], 0)
            return types.SimpleNamespace(returncode=code, stdout=b'')
        with patch.object(helper.subprocess, 'run', run):
            return helper.handle(line), calls

    def test_every_other_input_is_refused_and_nothing_runs(self):
        refused = {'ok': False, 'error': 'Aktion nicht erlaubt'}
        for line in (b'', b'x', b'[]', b'null', b'5', b'{}', b'{"action": 5}', b'{"action": ["reboot"]}', b'{"action": {"reboot": 1}}',
                     b'{"action": "REBOOT"}', b'{"action": "reboot "}', b'{"action": "reboot; id"}', b'{"action": "/sbin/reboot"}',
                     b'{"action": "reboot", "cmd": "id"}', b'{"action": "logout", "user": "root"}', b'{"action": "shutdown", "args": []}',
                     b'{"action": "poweroff"}', b'{"action": "halt"}', b'{"action": "internet-lock"}', b'{"action": "status"}',
                     b'{"action": "logout"', b'\xff\xfe'):
            answer, calls = self.run_helper(line)
            self.assertEqual((answer, calls), (refused, []), line)

    def test_logout_ends_only_the_student_session_with_fixed_arguments(self):
        answer, calls = self.run_helper(b'{"action": "logout"}')
        self.assertEqual(answer, {'ok': True, 'executed': True})
        self.assertEqual([c[0] for c in calls], [[helper.LOGINCTL, 'show-user', 'schueler'], [helper.LOGINCTL, 'terminate-user', 'schueler']])
        self.assertTrue(all(c[1]['env']['PATH'] == '/usr/sbin:/usr/bin:/sbin:/bin' and 'shell' not in c[1] for c in calls))

    def test_logout_without_a_session_is_no_session_and_executes_nothing(self):
        answer, calls = self.run_helper(b'{"action": "logout"}', **{'show-user': 1})
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'no-session', False))
        self.assertEqual(len(calls), 1)  # terminate-user wurde nie aufgerufen

    def test_a_failing_terminate_is_failed_with_unknown_execution(self):
        answer, calls = self.run_helper(b'{"action": "logout"}', **{'terminate-user': 1})
        self.assertEqual((answer['ok'], answer['code'], 'executed' in answer), (False, 'failed', False))

    def test_reboot_and_shutdown_are_delayed_transient_timers(self):
        for name, verb in (('reboot', 'reboot'), ('shutdown', 'poweroff')):
            answer, calls = self.run_helper(json.dumps({'action': name}).encode())
            self.assertEqual(answer, {'ok': True, 'executed': True})
            self.assertEqual(calls[0][0], [helper.SYSTEMD_RUN, '--quiet', '--no-block', '--unit=schullinux-power', '--on-active=5s',
                                           helper.SYSTEMCTL, verb])
            self.assertEqual(len(calls), 1)

    def test_a_second_power_action_while_one_is_pending_is_not_scheduled(self):
        answer, _ = self.run_helper(b'{"action": "reboot"}', **{'--quiet': 1})
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))

    def test_missing_tools_mean_nothing_executed(self):
        def broken(args, **kwargs):
            raise FileNotFoundError(args[0])
        with patch.object(helper.subprocess, 'run', broken):
            for name in (b'logout', b'reboot', b'shutdown'):
                answer = helper.handle(b'{"action": "%s"}' % name)
                self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))

    def test_internet_actions_are_unchanged(self):
        def run(args, **kwargs):
            self.assertEqual(args, [helper.INTERNET, 'on'])
            return types.SimpleNamespace(stdout=b'{"ok": true, "blocked": true}\n')
        with patch.object(helper.subprocess, 'run', run):
            self.assertEqual(helper.handle(b'{"action": "internet-lock", "domains": ["a.de"]}'), {'ok': True, 'blocked': True})


class BeatCase(AgentCase):
    """Grundlage: Zustandsverzeichnis, Meldungen landen in self.sent statt im Netz."""

    def setUp(self):
        super().setUp()
        state = self.dir / 'state'
        state.mkdir()
        (state / 'agent.json').write_text(json.dumps({'agent_url': 'https://127.0.0.1:1', 'device_id': 1}))
        self.sent = []
        self.status = 200
        for patcher in (patch.object(agent, 'STATE', state), patch.object(agent.ssl, 'create_default_context', MagicMock()),
                        patch.object(agent, 'post', self.post), patch.object(agent, 'STREAMS', [])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, url, path, body, context, pin=None):
        self.sent.append(json.loads(json.dumps(body)))
        return self.status, {'commands': []}


class HeartbeatTest(BeatCase):
    """beat() ohne Netzwerk: Inhalt der Meldung, Zustellung von Ereignissen, Wartezeit."""

    def test_the_report_has_the_contract_fields_without_a_session(self):
        agent.beat()
        report = self.sent[0]['report']
        self.assertEqual(set(report), {'user', 'graphical', 'hostname', 'screen_lock', 'input_lock', 'apps', 'lock_interrupted'})
        self.assertEqual((report['user'], report['graphical'], report['apps']), (None, False, []))
        self.assertLessEqual(len(report['hostname']), 63)
        self.assertNotIn('events', self.sent[0])

    def test_events_are_delivered_once_after_acceptance_and_at_most_eight(self):
        link = self.link()
        for number in range(11):
            link.events.append({'id': 'j%d' % number, 'event': 'shown'})
        link.pending_events = lambda: list(link.events)[:8]
        link.delivered = lambda count: [link.events.pop(0) for _ in range(count)]
        self.status = 500
        self.assertRaises(ValueError, agent.beat)  # nicht angenommen: bleiben erhalten
        self.assertEqual(len(link.events), 11)
        self.status = 200
        agent.beat()
        self.assertEqual(len(self.sent[-1]['events']), 8)
        self.assertEqual(len(link.events), 3)
        agent.beat()
        self.assertEqual([e['id'] for e in self.sent[-1]['events']], ['j8', 'j9', 'j10'])
        agent.beat()
        self.assertNotIn('events', self.sent[-1])

    def test_a_real_session_link_collects_events_across_a_dropped_connection(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as short:
            link = agent.SessionLink(os.path.join(short, 's.sock'))
            self.addCleanup(link.server.close)
            answer = {'streams': [], 'capabilities': ['message'], 'events': [{'id': JOB, 'event': 'shown'}],
                      'report': {'user': 'schueler', 'graphical': True, 'screen_lock': True, 'input_lock': False, 'apps': ['firefox']}}
            with patch.object(link, 'request', lambda message: answer):
                link.sync([])
            self.assertEqual((link.caps, link.apps, link.report['screen_lock']), (['message'], ['firefox'], True))
            link.drop()
            self.assertEqual((link.caps, link.apps, link.report['screen_lock']), ([], [], False))
            self.assertEqual(link.pending_events(), [{'id': JOB, 'event': 'shown'}])  # bleibt bis zur Zustellung
            link.delivered(1)
            self.assertEqual(link.pending_events(), [])
            with patch.object(link, 'request', lambda message: {'streams': []}):  # älterer Sitzungs-Agent
                link.sync([])
            self.assertEqual((link.caps, link.pending_events()), ([], []))

    def test_waiting_for_a_click_shortens_the_long_poll_until_it_is_acknowledged(self):
        waits = []
        link = self.link()
        link.pending_events = lambda: [{'id': JOB, 'event': 'acknowledged'}] if self.sent else []
        link.delivered = lambda count: None
        link.sync = lambda sessions: []
        agent.WAITING[JOB] = time.monotonic()
        with patch.object(agent, 'beat', lambda result=None, wait=0: waits.append(wait) or {'commands': []}):
            agent.step(None, wait=25)
        self.assertEqual(waits, [3])
        agent.WAITING.clear()
        with patch.object(agent, 'beat', lambda result=None, wait=0: waits.append(wait) or {'commands': []}):
            agent.step(None, wait=25)
        self.assertEqual(waits, [3, 25])
        # Der Klick löscht den Eintrag bei der Zustellung des Ereignisses.
        agent.WAITING[JOB] = time.monotonic()
        link.pending_events = lambda: [{'id': JOB, 'event': 'acknowledged'}]
        agent.beat()
        self.assertEqual(agent.WAITING, {})

    def test_an_expired_wait_is_dropped(self):
        agent.WAITING[JOB] = time.monotonic() - agent.ACK_WAIT - 1
        with patch.object(agent, 'beat', lambda result=None, wait=0: {'commands': []}):
            agent.step(None, wait=25)
        self.assertEqual(agent.WAITING, {})

    def test_step_executes_one_job_syncs_and_ignores_a_replay(self):
        link = self.link()
        syncs = []
        link.sync = lambda sessions: syncs.append(list(sessions)) or []
        command = {'id': JOB, 'action': 'screen-unlock', 'params': {}, 'ttl': 30}
        with patch.object(agent, 'beat', lambda result=None, wait=0: {'commands': [command, {'id': 'x', 'action': 'reboot'}], 'interval': 1}):
            result, pause = agent.step(None)
            self.assertEqual((result['id'], result['ok'], pause), (JOB, True, 0))
            self.assertEqual(len(syncs), 2)  # vor und nach dem Auftrag
            self.assertEqual(agent.step(None), (None, 0))  # zweite Zustellung
        self.assertEqual(len(link.requests), 1)


class FakeClock:
    """Ersetzt das time-Modul des Agenten: nichts wartet wirklich; idle()/sleep rücken nur die Uhr vor."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def time(self):
        return 1.7e9 + self.now

    def sleep(self, seconds):
        self.now += seconds


class StartLink(Link):
    """Sitzungs-Agent, der sich erst zu einem bestimmten Zeitpunkt anmeldet; Fähigkeiten gibt es erst nach dem ersten Abgleich."""

    def __init__(self, clock, connects_at):
        super().__init__(caps=[])
        self.clock, self.connects_at, self.synced = clock, connects_at, 0

    def pending_events(self):
        return []

    def delivered(self, count):
        pass

    def connected(self):
        return self.clock.now >= self.connects_at

    def sync(self, sessions):
        if self.connected():
            self.synced += 1
            self.caps = list(agent.SESSION_CAPS)
        else:
            self.caps = []
        return []


class StudentSessionDetectionTest(unittest.TestCase):
    """C17-007 (Latenz): Der Dienst läuft mit ProtectHome=true, /run/user ist dort unsichtbar. Ohne den logind-Zustand sah der Agent die
    Schülersitzung nie und nutzte den schnellen Startpfad nicht (25 s bis zur Meldung der Sitzungsfähigkeiten)."""

    def detect(self, run_user, logind):
        paths = {'/run/user/1001': run_user, '/run/systemd/users/1001': logind}
        with patch.object(agent.pwd, 'getpwnam', lambda name: type('P', (), {'pw_uid': 1001})()), \
                patch.object(agent.os.path, 'isdir', lambda p: paths.get(p, False) and p.startswith('/run/user')), \
                patch.object(agent.os.path, 'exists', lambda p: paths.get(p, False)):
            return agent.student_session()

    def test_session_is_seen_through_logind_when_run_user_is_hidden(self):
        self.assertTrue(self.detect(run_user=False, logind=True))

    def test_session_is_seen_through_run_user(self):
        self.assertTrue(self.detect(run_user=True, logind=False))

    def test_no_session_without_either(self):
        self.assertFalse(self.detect(run_user=False, logind=False))

    def test_unknown_student_account_is_no_session(self):
        def missing(name):
            raise KeyError(name)
        with patch.object(agent.pwd, 'getpwnam', missing):
            self.assertFalse(agent.student_session())


class StartupDeliveryTest(BeatCase):
    """P0 (Praxisabnahme 0.16.0, Szenario 7): Fähigkeiten stehen nach Neustart des Agenten ohne mehrere Pausen beim Server.
    Ohne echtes Warten: gefälschte Uhr, gefälschter Sitzungs-Agent, der sich nach 3 s anmeldet."""

    def setUp(self):
        super().setUp()
        self.clock = FakeClock()
        self.start = self.clock.now
        for patcher in (patch.object(agent, 'time', self.clock), patch.object(agent, 'student_session', lambda: self.session, create=True),
                        patch.object(agent, 'REPORTED', None, create=True), patch.object(agent, 'RECAPS', agent.collections.deque(), create=True),
                        patch.object(agent, 'FAST', {'until': 0.0, 'present': False}, create=True),
                        patch.object(agent, 'AGENT_STARTUP_UNTIL', 0.0, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = True
        self.times = []  # (Sekunden seit Start, gemeldete Fähigkeiten)
        self.answers = []

    def post(self, url, path, body, context, pin=None):
        self.times.append((self.clock.now - self.start, list(body['capabilities'])))
        return 200, self.answers.pop(0) if self.answers else {'commands': [], 'interval': 30}

    def loop(self, link, seconds, **kwargs):
        patcher = patch.object(agent, 'LINK', link)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.helper_socket.touch()
        while self.clock.now - self.start < seconds:
            result, pause = agent.step(None, **kwargs)
            self.clock.now += pause  # idle(): Pause ohne Warten
        return link

    def first_full(self):
        return next((t for t, caps in self.times if 'screen-lock' in caps), None)

    def test_the_full_capability_set_reaches_the_server_within_a_few_seconds_of_the_session_agent(self):
        self.loop(StartLink(self.clock, connects_at=self.start + 3), 120)
        self.assertIsNotNone(self.first_full())
        self.assertLessEqual(self.first_full() - 3, 10, self.times)  # vorher: 57 s (zwei Pausen zu je 30 s)

    def test_agent_restart_rechecks_a_late_session_socket_within_ten_seconds_without_run_user_marker(self):
        """C17-007: Nach einem Dienstneustart kann /run/user kurz fehlen, obwohl der Sitzungs-Agent gleich wieder verbindet.
        Die zusätzliche, begrenzte Startabfrage darf dann keinen 25-s-Zustelltakt verursachen."""
        self.session = False
        agent.AGENT_STARTUP_UNTIL = self.start + agent.AGENT_STARTUP_WINDOW
        self.loop(StartLink(self.clock, connects_at=self.start + 3), 20)
        self.assertIsNotNone(self.first_full())
        self.assertLessEqual(self.first_full(), 10, self.times)

    def test_changed_capabilities_after_sync_are_reported_at_once(self):
        self.session = False  # kein Startfenster: allein die Änderung nach sync() zählt
        link = StartLink(self.clock, connects_at=self.start - 1)  # schon verbunden, Fähigkeiten noch leer
        patch.object(agent, 'LINK', link).start()
        self.addCleanup(patch.stopall)
        self.helper_socket.touch()
        result, pause = agent.step(None)
        self.assertEqual(pause, 0)  # sofort erneut melden, nicht erst nach interval
        agent.step(None)
        self.assertIn('screen-lock', self.times[-1][1])
        self.assertEqual(agent.step(None)[1], 30)  # danach wieder der übliche Takt

    def test_immediate_reports_are_rate_limited(self):
        self.session = False
        link = StartLink(self.clock, connects_at=self.start - 1)
        patch.object(agent, 'LINK', link).start()
        self.addCleanup(patch.stopall)
        self.helper_socket.touch()
        pauses = []
        for _ in range(20):
            link.caps = []  # flatternde Fähigkeiten
            pauses.append(agent.step(None)[1])
        self.assertLessEqual(pauses.count(0), 6)
        self.assertIn(30, pauses)

    def test_without_a_student_session_the_normal_pause_stays(self):
        self.session = False
        link = StartLink(self.clock, connects_at=self.start + 10 ** 6)  # Sitzungs-Agent nie da
        self.loop(link, 200)
        self.assertEqual([round(b - a) for (a, _), (b, _) in zip(self.times, self.times[1:])], [30] * (len(self.times) - 1))

    def test_the_short_pause_is_bounded_in_time_and_in_length(self):
        link = StartLink(self.clock, connects_at=self.start + 10 ** 6)  # Sitzung da, Sitzungs-Agent meldet sich nie
        self.loop(link, 900)
        gaps = [b - a for (a, _), (b, _) in zip(self.times, self.times[1:])]
        self.assertLessEqual(max(gaps[:5]), 5.5)
        self.assertEqual(gaps[-1], 30)  # nach dem Startfenster (300 s) wieder der übliche Takt
        self.assertLess(len([t for t, _ in self.times if t < 300]), 300 // 1)  # kein Dauerfeuer

    def test_a_startup_poll_does_not_hold_the_request_open(self):
        waits = []
        with patch.object(agent, 'beat', lambda result=None, wait=0: waits.append(wait) or {'commands': []}):
            patch.object(agent, 'LINK', StartLink(self.clock, connects_at=self.start + 10 ** 6)).start()
            self.addCleanup(patch.stopall)
            agent.step(None, wait=25)
        self.assertLessEqual(waits[0], 3)

    def test_an_already_delivered_job_is_never_executed_twice_even_after_a_restart(self):
        link = StartLink(self.clock, connects_at=self.start - 1)
        link.sync([])
        patcher = patch.object(agent, 'LINK', link)
        patcher.start()
        self.addCleanup(patcher.stop)
        command = {'id': JOB, 'action': 'screen-unlock', 'params': {}, 'ttl': 30}
        self.answers = [{'commands': [command], 'interval': 1}, {'commands': [command], 'interval': 1}]
        result, pause = agent.step(None)
        self.assertEqual((result['ok'], pause), (True, 0))
        self.assertEqual(agent.step(None), (None, 0))  # zweite Zustellung im selben Prozess
        agent.SEEN.clear()  # Neustart: seen.json wird neu geladen
        agent.load_seen()
        self.answers = [{'commands': [command], 'interval': 1}]
        self.assertEqual(agent.step(None), (None, 0))
        self.assertEqual(len([m for m, _ in link.requests if m['op'] == 'unlock']), 1)


class UnlockCommandTest(unittest.TestCase):
    script = ROOT / 'client/schullinux-unlock'

    def run_script(self, target, **env):
        base = {'PATH': '/usr/bin:/bin', **env}
        return subprocess.run(['bash', str(self.script)], env=base, capture_output=True, text=True, timeout=30)

    def test_syntax_and_permissions(self):
        self.assertEqual(subprocess.run(['bash', '-n', str(self.script)]).returncode, 0)
        self.assertEqual(subprocess.run(['bash', '-n', str(ROOT / 'client/install-agent-client.sh')]).returncode, 0)
        self.assertTrue(os.access(self.script, os.X_OK))

    @unittest.skipIf(os.getuid() == 0, 'als root würde der Befehl wirklich auslösen')
    def test_refuses_without_root_and_ignores_a_path_from_the_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'frei'
            result = self.run_script(target, SCHULLINUX_UNLOCK_FILE=str(target))  # ohne Testmodus
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('root', result.stderr)
            result = self.run_script(target, SCHULLINUX_UNLOCK_FILE=str(target), SCHULLINUX_TEST_MODE='0')
            self.assertEqual((result.returncode, target.exists()), (1, False))

    def test_creates_a_fresh_file_each_time_and_replaces_links_instead_of_following_them(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            target, victim = base / 'frei', base / 'fremd'
            env = {'SCHULLINUX_TEST_MODE': '1', 'SCHULLINUX_UNLOCK_FILE': str(target)}
            self.assertEqual(self.run_script(target, **env).returncode, 0)
            first = target.stat()
            self.assertEqual(first.st_mode & 0o777, 0o644)
            time.sleep(0.01)
            self.assertEqual(self.run_script(target, **env).returncode, 0)
            second = target.stat()
            self.assertNotEqual((first.st_ino, first.st_mtime_ns), (second.st_ino, second.st_mtime_ns))  # der Sitzungs-Agent sieht es
            target.unlink()
            victim.write_text('bleibt')
            target.symlink_to(victim)
            self.assertEqual(self.run_script(target, **env).returncode, 0)
            self.assertEqual((target.is_symlink(), victim.read_text()), (False, 'bleibt'))
            self.assertEqual([p.name for p in base.iterdir() if p.name.startswith('.')], [])  # keine Reste
            target.unlink()
            target.mkdir()
            self.assertNotEqual(self.run_script(target, **env).returncode, 0)


class ScriptsTest(unittest.TestCase):
    def test_the_update_script_ships_the_unlock_command(self):
        text = (ROOT / 'scripts/update.sh').read_text()
        self.assertEqual(text.count('schullinux-unlock'), 2)
        self.assertIn('schullinux-unlock', (ROOT / 'scripts/test.sh').read_text())
        self.assertIn('tests/test_agent_client.py', (ROOT / 'scripts/test.sh').read_text())

    def test_every_client_script_parses(self):
        import ast
        for name in ('schullinux-agent', 'schullinux-helper', 'schullinux-session-agent'):
            ast.parse((ROOT / 'client' / name).read_text())
        for name in ('install-agent-client.sh', 'schullinux-unlock'):
            self.assertEqual(subprocess.run(['bash', '-n', str(ROOT / 'client' / name)]).returncode, 0, name)
        self.assertEqual(subprocess.run(['bash', '-n', str(ROOT / 'scripts/update.sh')]).returncode, 0)


if __name__ == '__main__':
    unittest.main()
