#!/usr/bin/env python3
"""Abschluss-ID am Client (Konzept 0.17.0, 8.6): Agent (Auftrag, Fähigkeit), Root-Helfer (ID schreiben, Lauf, Ergebnis) und
Synchronisation (Manifest-Feld, Wiederholungslauf). Ohne Root; Eigentümerprüfungen laufen gegen die eigene Benutzerkennung."""
import contextlib, hashlib, importlib.machinery, importlib.util, io, json, os, pathlib, pwd, subprocess, sys, tempfile, time, types, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


agent, helper, ts = load('closure_agent', 'client/schullinux-agent'), load('closure_helper', 'client/schullinux-helper'), load('closure_sync', 'client/schullinux-transfer-sync')
NONCE = '0123456789abcdef0123456789abcdef'
HASH = hashlib.sha256(NONCE.encode()).hexdigest()
DIGEST = 'ab' * 32
JOB = 'c' * 32
ME = os.geteuid()


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(os.path.realpath(tmp.name))

    def patch(self, module, name, value):
        patcher = mock.patch.object(module, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class AgentTest(Temp):
    def setUp(self):
        super().setUp()
        self.marker, self.socket = self.base / 'closure-caps', self.base / 'helper.sock'
        self.socket.touch()
        self.marker.write_text('exam-close/1\n')
        self.patch(agent, 'CLOSURE_CAPS_FILE', self.marker)
        self.patch(agent, 'HELPER', str(self.socket))
        self.patch(agent, 'TRUSTED_UID', ME)
        self.patch(agent, 'STATE', self.base / 'state')
        self.patch(agent, 'INTERNET_CONF', self.base / 'nein')
        self.patch(agent, 'LINK', None)
        self.patch(agent, 'SEEN', agent.collections.OrderedDict())
        self.calls = []
        self.answer = {'ok': True, 'executed': True, 'data': {'closure_ok': True, 'manifest_sha256': DIGEST, 'complete': True}}
        self.patch(agent, 'helper', lambda request: self.calls.append(request) or self.answer)

    def run_job(self, closure=NONCE, job=JOB):
        return agent.execute({'id': job, 'action': 'abgabe-abschluss', 'params': {'closure': closure}, 'ttl': 60}, received=time.monotonic())

    def test_exam_start_needs_the_installer_marker_and_reports_the_count(self):
        job = {'id': 'd' * 32, 'action': 'abgabe-beginn', 'params': {}, 'ttl': 60}
        start = self.base / 'start-caps'
        self.patch(agent, 'START_CAPS_FILE', start)
        self.assertNotIn('exam-start/1', agent.capabilities())
        self.assertEqual(agent.execute(job, received=time.monotonic())['code'], 'unsupported')
        start.write_text('exam-start/1\n')
        self.assertIn('exam-start/1', agent.capabilities())
        self.answer = {'ok': True, 'executed': True, 'data': {'moved': 3, 'namen': ['geheim']}}
        result = agent.execute({**job, 'id': 'e' * 32}, received=time.monotonic())
        self.assertTrue(result['ok'])
        self.assertEqual(result['data'], {'moved': 3})
        self.assertEqual(self.calls, [{'action': 'abgabe-beginn'}])

    def test_the_nonce_is_validated_strictly(self):
        self.assertEqual(agent.clean_params('abgabe-abschluss', {'closure': NONCE, 'x': 1}), {'closure': NONCE})
        for bad in (None, 5, '', NONCE.upper(), NONCE[:-1], NONCE + '0', NONCE[:-1] + 'g', NONCE + '\n', '../' + NONCE[3:], ['a'], NONCE.replace('0', ' ')):
            with self.assertRaises(ValueError, msg=bad):
                agent.clean_params('abgabe-abschluss', {'closure': bad})
        with self.assertRaises(ValueError):
            agent.clean_params('abgabe-abschluss', {})

    def test_the_capability_needs_the_marker_of_the_installer_and_the_helper(self):
        self.assertIn(agent.EXAM_CLOSE, agent.capabilities())
        for breaker in (lambda: self.marker.write_text('exam-close/2\n'), lambda: self.marker.write_text(''), lambda: self.marker.chmod(0o666),
                        lambda: (self.marker.unlink(), self.marker.symlink_to(self.base / 'ziel')), lambda: self.marker.unlink()):
            self.marker.unlink(missing_ok=True)
            self.marker.write_text('exam-close/1\n')
            self.marker.chmod(0o644)
            breaker()
            self.assertNotIn(agent.EXAM_CLOSE, agent.capabilities())
        self.marker.unlink(missing_ok=True)
        self.marker.write_text('exam-close/1\n')
        self.socket.unlink()
        self.assertNotIn(agent.EXAM_CLOSE, agent.capabilities())
        self.socket.touch()
        with mock.patch.object(agent, 'TRUSTED_UID', ME + 1):  # fremder Eigentümer
            self.assertNotIn(agent.EXAM_CLOSE, agent.capabilities())

    def test_the_job_passes_exactly_the_action_and_the_nonce_to_the_helper_and_returns_only_the_contract_fields(self):
        result = self.run_job()
        self.assertEqual(self.calls, [{'action': 'abgabe-abschluss', 'closure': NONCE}])
        self.assertEqual(result, {'id': JOB, 'ok': True, 'error': '', 'data': {'closure_ok': True, 'manifest_sha256': DIGEST, 'complete': True}})
        self.assertNotIn(NONCE, json.dumps(result))  # die Nonce kommt nie zurück

    def test_without_the_capability_nothing_runs(self):
        self.marker.unlink()
        result = self.run_job()
        self.assertEqual((result['ok'], result['code'], result['executed'], self.calls), (False, 'unsupported', False, []))

    def test_an_invalid_nonce_runs_nothing(self):
        result = self.run_job(closure='nicht gültig')
        self.assertEqual((result['ok'], result['code'], self.calls), (False, 'invalid', []))

    def test_the_same_job_is_never_run_twice(self):
        self.assertTrue(self.run_job()['ok'])
        self.assertIsNone(self.run_job())
        self.assertEqual(len(self.calls), 1)

    def test_helper_data_is_checked_and_failures_carry_no_data(self):
        for data in ({'closure_ok': 'ja', 'manifest_sha256': DIGEST, 'complete': True}, {'closure_ok': True, 'manifest_sha256': 'x', 'complete': True},
                     {'closure_ok': True, 'manifest_sha256': DIGEST}, {'closure_ok': True, 'manifest_sha256': DIGEST, 'complete': 1}):
            self.answer = {'ok': True, 'data': data}
            self.assertEqual(self.run_job(job='j' + str(len(self.calls)))['ok'], False)
        self.answer = {'ok': False, 'error': 'kaputt', 'code': 'failed', 'data': {'closure_ok': True, 'manifest_sha256': DIGEST, 'complete': True}}
        result = self.run_job(job='letzter')
        self.assertEqual((result['ok'], result['code']), (False, 'failed'))
        self.assertNotIn('data', result)

    def test_the_agent_never_opens_the_transfer_files_itself(self):
        text = (ROOT / 'client/schullinux-agent').read_text()
        self.assertNotIn('/srv/schullinux-transfer', text)
        self.assertNotIn('/run/schullinux-transfer', text)


class HelperTest(Temp):
    def setUp(self):
        super().setUp()
        self.dir, self.program = self.base / 'run', self.base / 'sync'
        self.dir.mkdir(mode=0o700)
        self.program.write_text('CLOSURE_PROTOCOL = 1\n')
        self.patch(helper, 'CLOSURE_DIR', str(self.dir))
        self.patch(helper, 'SYNC_PROGRAM', str(self.program))
        self.patch(helper, 'TRUSTED_UID', ME)
        self.runs, self.behaviour = [], 'ok'
        self.patch(helper, 'run', self.fake_run)

    def fake_run(self, args, timeout):
        """Die Synchronisation: liest die ID und schreibt das Ergebnis, wie schullinux-transfer-sync."""
        self.runs.append((list(args), timeout))
        if self.behaviour == 'timeout':
            raise subprocess.TimeoutExpired(args, timeout)
        closure = (self.dir / 'closure').read_text().strip()
        self.seen = ((self.dir / 'closure').stat().st_mode & 0o777, closure)
        if self.behaviour == 'silent':
            return types.SimpleNamespace(returncode=1)
        shown = closure if self.behaviour == 'ok' or len(self.runs) > 1 else '0' * 32  # 'stale': der erste Lauf kannte die ID noch nicht
        result = self.dir / 'closure.result'
        result.write_text(json.dumps({'closure': hashlib.sha256(shown.encode()).hexdigest(), 'manifest_sha256': DIGEST, 'complete': True}))
        result.chmod(0o600)
        return types.SimpleNamespace(returncode=0)

    def ask(self, **fields):
        return helper.handle(json.dumps({'action': 'abgabe-abschluss', 'closure': NONCE, **fields}).encode())

    def test_writes_the_id_runs_the_sync_and_returns_only_hashes_and_state(self):
        self.assertEqual(self.ask(), {'ok': True, 'executed': True, 'data': {'closure_ok': True, 'manifest_sha256': DIGEST, 'complete': True}})
        self.assertEqual(self.seen, (0o600, NONCE))
        self.assertEqual(self.runs, [([helper.SYSTEMCTL, 'start', 'schullinux-transfer-sync.service'], self.runs[0][1])])
        self.assertLessEqual(self.runs[0][1], helper.CLOSURE_WAIT)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ['closure', 'closure.lock', 'closure.result'])

    def test_exam_start_runs_only_the_marked_program_without_arguments_from_the_caller(self):
        ask = lambda **extra: helper.handle(json.dumps({'action': 'abgabe-beginn', **extra}).encode())
        self.assertEqual(ask()['code'], 'unsupported')
        self.program.write_text('CLOSURE_PROTOCOL = 1\nEXAM_START_PROTOCOL = 1\n')
        self.patch(helper, 'run', lambda args, timeout: self.runs.append((list(args), timeout)) or types.SimpleNamespace(returncode=0, stdout=b'{"moved": 2}\n'))
        self.assertEqual(ask(), {'ok': True, 'executed': True, 'data': {'moved': 2}})
        self.assertEqual(self.runs[-1][0], [str(self.program), '--pruefungsbeginn'])
        self.assertFalse(ask(pfad='/etc')['ok'])
        self.patch(helper, 'run', lambda args, timeout: types.SimpleNamespace(returncode=1, stdout=b''))
        self.assertEqual(ask()['code'], 'failed')

    def test_only_the_exact_request_form_is_accepted(self):
        for line in (json.dumps({'action': 'abgabe-abschluss'}), json.dumps({'action': 'abgabe-abschluss', 'closure': NONCE, 'pfad': '/etc'}),
                     json.dumps({'action': 'abgabe-abschluss', 'closure': NONCE.upper()}), json.dumps({'action': 'abgabe-abschluss', 'closure': 7}),
                     json.dumps({'action': 'abgabe-abschluss', 'closure': NONCE + '\n'})):
            self.assertEqual(helper.handle(line.encode()), {'ok': False, 'error': 'Aktion nicht erlaubt'}, line)
        self.assertEqual(self.runs, [])

    def test_a_stale_result_from_an_earlier_run_is_never_taken_over(self):
        (self.dir / 'closure.result').write_text(json.dumps({'closure': HASH, 'manifest_sha256': 'cd' * 32, 'complete': True}))
        self.behaviour = 'silent'
        answer = self.ask()
        self.assertFalse(answer['ok'])
        self.assertNotIn('data', answer)
        self.assertFalse((self.dir / 'closure.result').exists())

    def test_a_result_for_another_id_means_one_second_run_and_then_closure_ok_false_or_true(self):
        self.behaviour = 'stale'
        self.assertEqual(self.ask()['data']['closure_ok'], True)  # der zweite Lauf kennt die ID
        self.assertEqual(len(self.runs), 2)

    def test_a_timeout_is_a_failure_without_data(self):
        self.behaviour = 'timeout'
        answer = self.ask()
        self.assertEqual((answer['ok'], answer['code'], 'data' in answer), (False, 'failed', False))

    def test_without_the_marker_in_the_installed_sync_nothing_is_written_or_started(self):
        self.program.write_text('alt\n')
        answer = self.ask()
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'unsupported', False))
        self.assertEqual((self.runs, list(self.dir.iterdir())), ([], []))

    def test_a_directory_open_to_others_is_refused(self):
        self.dir.chmod(0o755)
        answer = self.ask()
        self.assertEqual((answer['ok'], answer['executed'], self.runs), (False, False, []))

    def test_a_planted_link_is_replaced_and_never_followed(self):
        victim = self.base / 'fremd'
        victim.write_text('bleibt')
        (self.dir / 'closure').symlink_to(victim)
        (self.dir / 'closure.result').symlink_to(victim)
        self.assertTrue(self.ask()['ok'])
        self.assertEqual(victim.read_text(), 'bleibt')
        self.assertFalse((self.dir / 'closure').is_symlink())

    def test_a_linked_directory_is_refused(self):
        real = self.dir
        link = self.base / 'link'
        link.symlink_to(real)
        self.patch(helper, 'CLOSURE_DIR', str(link))
        self.assertFalse(self.ask()['ok'])
        self.assertEqual(self.runs, [])

    def test_the_nonce_is_never_logged(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
            self.ask()
        self.assertNotIn(NONCE, err.getvalue() + out.getvalue())


class SyncCase(Temp):
    def setUp(self):
        super().setUp()
        self.src, self.home, self.dst = self.base / 'unterricht', self.base / 'home', self.base / 'abgabe'
        self.run_dir, self.state = self.base / 'run', self.base / 'state'
        for d in (self.src, self.home / 'Unterricht', self.home / 'Abgabe', self.dst):
            d.mkdir(parents=True)
        self.run_dir.mkdir(mode=0o700)
        me = pwd.getpwuid(ME)
        self.patch(ts, 'MIN_FREE', 0)
        self.patch(ts, 'STATE_DIR', str(self.state))
        self.patch(ts, 'LOCK_DIR', str(self.run_dir))
        self.patch(ts, 'CLOSURE_OWNER', ME)
        self.patch(ts, 'UNTERRICHT', str(self.src))
        self.patch(ts, 'HOME', str(self.home))
        self.patch(ts, 'ABGABE', str(self.dst))
        self.patch(ts, 'pwd', types.SimpleNamespace(getpwnam=lambda name: me, getpwuid=pwd.getpwuid))

    def put(self, text=NONCE):
        tmp = self.run_dir / '.t'
        tmp.write_text(text)
        tmp.chmod(0o600)
        os.replace(tmp, self.run_dir / 'closure')

    def go(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
            ok = ts.run_sync()
        return ok, err.getvalue()

    def manifest(self):
        return json.loads((self.dst / '.manifest.json').read_text())

    def result(self):
        return json.loads((self.run_dir / 'closure.result').read_text())


class SyncClosureTest(SyncCase):
    def test_the_marker_for_the_installer_is_present(self):
        self.assertEqual(ts.CLOSURE_PROTOCOL, 1)
        self.assertRegex((ROOT / 'client/schullinux-transfer-sync').read_text(), r'(?m)^CLOSURE_PROTOCOL = 1$')
        self.assertIn(helper.SYNC_MARK, (ROOT / 'client/schullinux-transfer-sync').read_bytes())

    def test_without_an_id_the_manifest_is_as_before(self):
        (self.home / 'Abgabe' / 'a.txt').write_text('1')
        self.assertTrue(self.go()[0])
        self.assertEqual(sorted(self.manifest()), ['complete', 'files', 'reset_at', 'version', 'written_at'])
        self.assertFalse((self.run_dir / 'closure.result').exists())

    def test_the_manifest_carries_the_hash_of_the_id_not_the_id(self):
        (self.home / 'Abgabe' / 'a.txt').write_text('1')
        self.put()
        self.assertTrue(self.go()[0])
        manifest, raw = self.manifest(), (self.dst / '.manifest.json').read_bytes()
        self.assertEqual((manifest['version'], manifest['closure']), (1, HASH))
        self.assertNotIn(NONCE.encode(), raw)
        self.assertEqual(self.result(), {'closure': HASH, 'manifest_sha256': hashlib.sha256(raw).hexdigest(), 'complete': True})
        self.assertEqual(oct((self.run_dir / 'closure.result').stat().st_mode & 0o777), '0o600')
        self.assertNotIn(NONCE, (self.run_dir / 'closure.result').read_text())

    def test_the_reported_hash_stays_valid_when_the_minute_timer_runs_again(self):
        (self.home / 'Abgabe' / 'a.txt').write_text('1')
        self.put()
        self.go()
        first, inode = self.result(), os.stat(self.dst / '.manifest.json').st_ino
        with mock.patch.object(ts, 'time', types.SimpleNamespace(time=lambda: 1800000000.0)):
            self.go()
        self.assertEqual(self.result()['manifest_sha256'], first['manifest_sha256'])
        self.assertEqual(os.stat(self.dst / '.manifest.json').st_ino, inode)  # nicht neu geschrieben
        (self.home / 'Abgabe' / 'b.txt').write_text('2')  # eine neue Datei ändert das Manifest sehr wohl
        self.go()
        self.assertNotEqual(self.result()['manifest_sha256'], first['manifest_sha256'])
        self.assertEqual(len(self.manifest()['files']), 2)

    def test_a_changed_id_after_the_run_means_exactly_one_more_run(self):
        calls, real = [], ts.sync
        other = 'f' * 32

        def sync(*args, **kwargs):
            calls.append(args[5])
            if len(calls) == 1:
                self.put(other)  # der Agent ersetzt die ID während des Laufs
            if len(calls) == 2:
                self.put('e' * 32)  # und noch einmal: kein dritter Lauf
            return real(*args, **kwargs)
        self.put()
        with mock.patch.object(ts, 'sync', sync):
            self.go()
        self.assertEqual(calls, [NONCE, other])
        self.assertEqual(self.manifest()['closure'], hashlib.sha256(other.encode()).hexdigest())
        self.assertEqual(self.result()['closure'], hashlib.sha256(other.encode()).hexdigest())

    def test_the_id_is_read_after_the_lock_is_held(self):
        order = []
        real_flock, real_read = ts.fcntl.flock, ts.read_closure
        self.patch(ts.fcntl, 'flock', lambda *a: order.append('flock') or real_flock(*a))
        self.patch(ts, 'read_closure', lambda: order.append('read') or real_read())
        self.patch(ts, 'run_sync', ts.run_sync)
        with mock.patch.object(ts, 'LOCK_DIR', str(self.run_dir)), contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ts.main([]), 0)
        self.assertEqual(order[0], 'flock')
        self.assertIn('read', order)

    def test_only_a_clean_root_owned_id_counts(self):
        def attempt(prepare):
            for name in ('closure',):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(self.run_dir / name)
            self.run_dir.chmod(0o700)
            prepare()
            with contextlib.redirect_stderr(io.StringIO()):
                return ts.read_closure()
        write = lambda text, mode=0o600: ((self.run_dir / 'closure').write_text(text), (self.run_dir / 'closure').chmod(mode))
        self.assertEqual(attempt(lambda: write(NONCE + '\n')), NONCE)
        for text in (NONCE.upper(), NONCE[:-1], NONCE + 'a', 'x' * 100, '../etc', NONCE + ' ' + NONCE, ''):
            self.assertIsNone(attempt(lambda: write(text)), text)
        self.assertIsNone(attempt(lambda: write(NONCE, 0o644)))
        self.assertIsNone(attempt(lambda: ((self.run_dir / 'closure').symlink_to(self.base / 'ziel'), (self.base / 'ziel').write_text(NONCE))))
        self.assertIsNone(attempt(lambda: os.mkfifo(self.run_dir / 'closure')))  # blockiert nicht
        self.assertIsNone(attempt(lambda: (write(NONCE), self.run_dir.chmod(0o755))))
        with mock.patch.object(ts, 'CLOSURE_OWNER', ME + 1):
            self.assertIsNone(attempt(lambda: write(NONCE)))

    def test_security_boundaries_are_unchanged_with_an_id(self):
        victim = self.base / 'geheim'
        victim.write_text('geheim')
        a = self.home / 'Abgabe'
        (a / 'link').symlink_to(victim)
        os.link(victim, a / 'hart')
        os.mkfifo(a / 'fifo')
        (a / 'gut.txt').write_text('ok')
        self.put()
        self.assertTrue(self.go()[0])
        self.assertEqual([f['name'] for f in self.manifest()['files']], ['gut.txt'])
        self.assertEqual(victim.read_text(), 'geheim')

    def test_an_edited_student_file_is_still_never_overwritten(self):
        (self.src / 'blatt.txt').write_text('original')
        self.go()
        work = self.home / 'Unterricht' / 'blatt.txt'
        os.chmod(work, 0o644)
        work.write_text('bearbeitet')
        (self.src / 'blatt.txt').write_text('neue Fassung')
        self.put()
        self.go()
        self.assertEqual(work.read_text(), 'bearbeitet')

    def test_without_a_manifest_there_is_no_result(self):
        self.put()
        (self.run_dir / 'closure.result').write_text('{}')
        with mock.patch.object(ts, 'write_manifest', side_effect=OSError(5, 'kaputt')):
            self.go()
        self.assertFalse((self.run_dir / 'closure.result').exists())

    def test_the_restore_mode_ignores_the_id(self):
        self.put()
        with mock.patch.object(ts, 'run_sync', side_effect=AssertionError('nie')), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ts.main(['--zurueckholen', 'xx']), 2)


if __name__ == '__main__':
    unittest.main()
