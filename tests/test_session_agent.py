#!/usr/bin/env python3
"""Sitzungs-Agent: Grenzen, Vorrang, Qualitätsstufen, Fernsteuerung. GStreamer und X sind Attrappen."""
import ctypes, json, os, shutil, subprocess, sys, tempfile, threading, time, types, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
session = SourceFileLoader('slmc_session_unit', str(ROOT / 'client/schullinux-session-agent')).load_module()

OFFER = ('v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 H264/90000\r\n'
         'a=fmtp:96 packetization-mode=1;profile-level-id=42e01f\r\n')


class Element:
    def __init__(self, pipeline):
        self.pipeline, self.properties, self.handlers = pipeline, {}, {}

    def set_property(self, name, value):
        assert not self.pipeline.stopped, 'Zugriff auf eine beendete Pipeline'
        self.properties[name] = value

    def get_property(self, name):
        if name == 'local-description':
            return types.SimpleNamespace(sdp=types.SimpleNamespace(as_text=lambda: self.pipeline.answer))
        return self.properties.get(name, 'complete' if name == 'ice-gathering-state' else 'new')

    def connect(self, name, handler, *data):
        self.handlers[name] = (handler, data)

    def fire(self, name, *args):
        handler, data = self.handlers[name]
        handler(self, *args, *data)

    def emit(self, *args):
        pass


class Pipeline:
    answer_with = None
    def __init__(self, description):
        self.description, self.stopped, self.elements = description, False, {}
        self.answer, self.events = 'v=0 antwort', []
        if Pipeline.answer_with:
            self.answer = Pipeline.answer_with

    def get_by_name(self, name):
        return self.elements.setdefault(name, Element(self))

    def set_state(self, state):
        self.stopped = state == 'null'
        if self.stopped:
            self.events.append(('pipeline-stop',))


def fake_gi():
    gst = MagicMock()
    gst.State.NULL, gst.State.PLAYING = 'null', 'playing'
    gst.parse_launch.side_effect = Pipeline
    gst.Caps.from_string.side_effect = str
    sdp, rtc = MagicMock(), MagicMock()
    sdp.SDPResult.OK = 'ok'
    sdp.SDPMessage.new_from_text.return_value = ('ok', object())
    rtc.WebRTCPeerConnectionState.FAILED, rtc.WebRTCPeerConnectionState.CLOSED = 'failed', 'closed'
    rtc.WebRTCICEGatheringState.COMPLETE = 'complete'
    repository = types.SimpleNamespace(Gst=gst, GstSdp=sdp, GstWebRTC=rtc)
    gi = types.SimpleNamespace(require_version=lambda *args: None, repository=repository)
    return {'gi': gi, 'gi.repository': repository}


class ScreenshotAppSinkTest(unittest.TestCase):
    """Screenshot: PyGObject kennt try_pull_sample nur mit GstApp; das Signal funktioniert immer (Fehler in 0.13.0)."""

    def streams(self, sink):
        Gst = types.SimpleNamespace(SECOND=10 ** 9, State=types.SimpleNamespace(PLAYING=1, NULL=0), MapFlags=types.SimpleNamespace(READ=1),
                                    ElementFactory=types.SimpleNamespace(find=lambda name: True),
                                    parse_launch=lambda text: types.SimpleNamespace(set_state=lambda state: None, get_by_name=lambda name: sink))
        streams = session.Streams.__new__(session.Streams)
        streams.Gst = Gst
        return streams

    def sink(self, data=b'\xff\xd8\xffjpeg'):
        class Buffer:
            def map(self, flags):
                return True, types.SimpleNamespace(data=data)

            def unmap(self, info):
                pass
        sample = types.SimpleNamespace(get_buffer=lambda: Buffer())
        calls = []

        class Sink:  # absichtlich ohne try_pull_sample
            def emit(self, name, timeout):
                calls.append((name, timeout))
                return sample
        sink = Sink()
        sink.calls = calls
        return sink

    def test_picture_through_signal_without_gstapp_method(self):
        sink = self.sink()
        answer = self.streams(sink).snapshot({'format': 'jpeg', 'width': 1280})
        self.assertTrue(answer['ok'], answer)
        self.assertEqual(sink.calls, [('try-pull-sample', 5 * 10 ** 9)])

    def test_capture_error_does_not_break_the_agent_connection(self):
        class Broken:
            def snapshot(self, request):
                raise AttributeError('kaputt')
        with patch.object(session, 'log', lambda text: None):
            answer = session.handle({'op': 'screenshot', 'id': 'a' * 32, 'format': 'jpeg', 'width': 1280}, Broken())
        self.assertFalse(answer['ok'])


class StreamsTest(unittest.TestCase):
    def setUp(self):
        self.notice = []
        with patch.dict(sys.modules, fake_gi()):
            self.streams = session.Streams(self.notice.append)
        patcher = patch.object(session, 'log', lambda text: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, sid, mode):
        answer = session.handle({'op': 'start', 'session': sid, 'offer': OFFER, 'mode': mode}, self.streams)
        return answer

    def pipeline(self, sid):
        return self.streams.running[sid].pipeline

    def test_profiles(self):
        self.assertTrue(self.start('a', 'ansehen')['ok'])
        single = self.pipeline('a').description
        for part in ('framerate=10/1', 'width=1280,height=720', 'bitrate=2000', 'key-int-max=20',
                     'profile=constrained-baseline', 'payload=96'):
            self.assertIn(part, single)
        self.streams.keep(set())
        self.assertTrue(self.start('v', 'vorschau')['ok'])
        for part in ('framerate=2/1', 'width=480,height=270', 'bitrate=200', 'key-int-max=4'):
            self.assertIn(part, self.pipeline('v').description)

    def test_missing_mode_means_single_view(self):
        session.handle({'op': 'start', 'session': 'a', 'offer': OFFER}, self.streams)
        self.assertEqual(self.streams.running['a'].mode, 'ansehen')

    def test_invalid_mode_starts_nothing(self):
        for bad in ('', 'x', None, 1, [], {}):
            self.assertFalse(self.start('a', bad)['ok'], repr(bad))
        self.assertEqual((self.streams.ids(), self.notice), ([], []))

    def test_two_of_each_mode_and_the_single_view_takes_precedence(self):
        for sid in ('v1', 'v2', 'v3'):
            self.assertTrue(self.start(sid, 'vorschau')['ok'])
        self.assertEqual(self.streams.ids(), ['v2', 'v3'])
        previews = [self.pipeline(s) for s in self.streams.ids()]
        self.assertTrue(self.start('a1', 'ansehen')['ok'])
        self.assertEqual(self.streams.ids(), ['a1'])
        self.assertTrue(all(p.stopped for p in previews))
        refused = self.start('v4', 'vorschau')
        self.assertEqual((refused['ok'], self.streams.ids()), (False, ['a1']))
        self.start('a2', 'ansehen')
        self.start('a3', 'ansehen')
        self.assertEqual(self.streams.ids(), ['a2', 'a3'])
        self.assertTrue(self.notice[-1])
        self.streams.keep({'a3'})
        self.assertTrue(self.notice[-1])  # Hinweis bleibt, solange ein Strom läuft
        self.streams.keep(set())
        self.assertFalse(self.notice[-1])
        self.assertTrue(self.start('v5', 'vorschau')['ok'])

    def test_sync_announces_preview_support(self):
        self.start('v', 'vorschau')
        with patch.object(session, 'current_user', lambda: 'schueler'):
            answer = session.handle({'op': 'sync', 'sessions': ['v']}, self.streams)
        # Ohne Unterrichtsaktionen (kein GTK): nur der Grundzustand, keine Fähigkeiten.
        self.assertEqual(answer, {'ok': True, 'streams': ['v'], 'preview': True, 'control': False, 'capabilities': ['screenshot'], 'events': [],
                                  'report': {'user': 'schueler', 'graphical': True, 'screen_lock': False, 'input_lock': False, 'apps': []}})

    def settings(self, sid):
        elements = self.pipeline(sid).elements
        return tuple(elements[n].properties.get(p) for n, p in (('rate', 'caps'), ('size', 'caps'), ('enc', 'bitrate'))
                     if n in elements)

    def test_adaptation_applies_the_steps_at_runtime(self):
        self.start('a', 'ansehen')
        expected = [(7, 1280, 720, 1500), (7, 960, 540, 1200), (5, 640, 360, 800)]
        for fps, width, height, bitrate in expected:
            self.streams.adapt(95)
            self.streams.adapt(95)
            self.assertEqual(self.settings('a'), (session.rate_caps(fps), session.size_caps(width, height), bitrate))
        for _ in range(6):
            self.streams.adapt(10)
        self.assertEqual(self.settings('a'), (session.rate_caps(7), session.size_caps(960, 540), 1200))

    def test_preview_steps_down_to_180p_at_one_frame(self):
        self.start('v', 'vorschau')
        for _ in range(10):
            self.streams.adapt(99)
        self.assertEqual(self.settings('v'), (session.rate_caps(1), session.size_caps(320, 180), 120))

    def test_stopped_or_unfinished_streams_are_not_touched(self):
        self.start('a', 'ansehen')
        stopped = self.pipeline('a')
        self.streams.stop('a')
        self.streams.adapt(99)
        self.streams.adapt(99)
        self.assertEqual(stopped.elements.keys(), {'w'})
        self.start('b', 'ansehen')
        self.streams.running['b'].ready = False  # Aushandlung läuft noch
        self.streams.adapt(99)
        self.streams.adapt(99)
        self.assertEqual(self.pipeline('b').elements.keys(), {'w'})


SHIFT, CTRL, CTRL_R, ALT, SUPER, ALTGR = 0xffe1, 0xffe3, 0xffe4, 0xffe9, 0xffeb, 0xfe03
RETURN, BACKSPACE, F1, F12 = 0xff0d, 0xff08, 0xffbe, 0xffc9
CONTROL_OFFER = OFFER + 'm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n'
CONTROL_ANSWER = 'v=0\r\nm=video 9 x 96\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n'
FREE = (200, 201, 202)


class FakeX:
    """X-Server-Attrappe: merkt sich, was gedrückt und wie belegt ist."""

    def __init__(self, events):
        self.events, self.codes, self.down, self.typed = events, {}, set(), ''
        self.table = {code: [0, 0] for code in FREE}
        self.table[38] = [0x61, 0x41]
        self.state, self.screen, self.mappings = 0, (1920, 1080), []

    def keycode(self, keysym):
        return self.codes.setdefault(keysym, 10 + len(self.codes))

    def key(self, code, down):
        self.events.append(('key', code, down))
        (self.down.add if down else self.down.discard)(('key', code))
        if down and code in FREE:
            symbol = self.table[code][0]
            self.typed += chr(symbol - 0x01000000 if symbol >= 0x01000000 else symbol)

    def button(self, button, down):
        self.events.append(('button', button, down))
        (self.down.add if down else self.down.discard)(('button', button))

    def motion(self, x, y):
        self.events.append(('motion', x, y))

    def size(self):
        return self.screen

    def modifiers(self):
        return self.state

    def caps_lock(self, on):
        self.events.append(('caps', on))
        self.state = self.state | 2 if on else self.state & ~2

    def mapping(self):
        return {code: list(symbols) for code, symbols in self.table.items()}

    def map_keycode(self, code, keysym):
        self.mappings.append((code, keysym))
        self.table[code] = [keysym, keysym]

    def sync(self):
        pass

    def refresh(self):
        pass

    def guard(self):
        self.guarded = True


class FakeNotice:
    def __init__(self):
        self.visible, self.raised = False, 0

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def raise_(self):
        self.raised += 1


class Channel:
    def __init__(self, label='input'):
        self.label, self.handlers = label, {}

    def get_property(self, name):
        return self.label

    def connect(self, name, handler):
        self.handlers[name] = handler

    def emit(self, *args):
        pass


class ControlCase(unittest.TestCase):
    def setUp(self):
        for patcher in (patch.object(session, 'log', lambda text: None),
                        patch.object(Pipeline, 'answer_with', CONTROL_ANSWER)):
            patcher.start()
            self.addCleanup(patcher.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.record = os.path.join(directory.name, 'keycodes.json')
        self.events, self.posted, self.now, self.sleeps = [], [], 1000.0, []
        self.x, self.notice = FakeX(self.events), FakeNotice()
        self.on_sleep = lambda: None
        with patch.dict(sys.modules, fake_gi()):
            self.streams = session.Streams(lambda active: None)
        self.remote = session.Remote(self.x, self.notice, self.posted.append, clock=lambda: self.now,
                                     sleep=self.sleep, record=self.record)
        self.streams.attach(self.remote)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.on_sleep()

    def run_posted(self):
        while self.posted:
            self.posted.pop(0)()

    def request(self, sid, mode):
        offer = CONTROL_OFFER if mode == 'steuern' else OFFER
        answer = session.handle({'op': 'start', 'session': sid, 'offer': offer, 'mode': mode}, self.streams)
        if answer['ok']:
            self.streams.running[sid].pipeline.events = self.events
        return answer

    def element(self, sid):
        return self.streams.running[sid].web

    def control(self, sid='c', mapped=True):
        answer = self.request(sid, 'steuern')
        self.assertTrue(answer['ok'], answer)
        self.channel = Channel()
        self.element(sid).fire('on-data-channel', self.channel)
        if mapped:
            self.remote.mapped(True)
        return self.streams.running[sid].pipeline

    def raw(self, data):
        self.channel.handlers['on-message-string'](self.channel, data)
        self.run_posted()

    def send(self, **message):
        self.raw(json.dumps(message))

    def hold(self):
        self.send(t='k', k=CTRL, d=True)
        self.send(t='b', b=1, d=True, x=0.5, y=0.5)
        self.assertEqual(len(self.x.down), 2)

    def at(self, seconds):
        self.now = 1000.0 + seconds
        self.remote.tick()
        self.run_posted()


class TerminationTest(ControlCase):
    def assert_ended(self, pipeline):
        self.assertEqual(self.x.down, set())
        self.assertTrue(pipeline.stopped)
        stop = self.events.index(('pipeline-stop',))
        releases = [i for i, e in enumerate(self.events) if e[0] in ('key', 'button') and e[2] is False]
        self.assertEqual(len(releases), 2)
        self.assertLess(max(releases), stop)
        self.assertFalse(self.remote.open())
        self.assertEqual(self.notice.visible, self.remote.session is not None)  # nur noch für eine neue
        before = list(self.events)
        self.channel.handlers['on-message-string'](self.channel, '{"t":"b","b":1,"d":true,"x":0,"y":0}')
        self.run_posted()
        self.assertEqual(self.events, before)

    def keep_alive(self, until, ping=True, activity=False, sync=True):
        """Lässt die Zeit laufen; alle 2 s kommen die angegebenen Lebenszeichen."""
        while self.now < 1000 + until - 2:
            self.now += 2
            if ping:
                self.send(t='ping', h=[CTRL], m=[1])
            if activity:
                self.send(t='m', x=0.5, y=0.5)
            if sync:
                self.streams.keep({'c'})
            self.remote.tick()
        self.assertIn('c', self.streams.ids())

    def test_ending_control_closes_the_data_channel_before_the_pipeline(self):
        pipeline = self.control()
        order = []
        with patch.object(self.channel, 'emit', side_effect=lambda *a: order.append(a[0])), \
             patch.object(pipeline, 'set_state', side_effect=lambda *a: order.append('pipeline')):
            self.streams.keep(set())
        self.assertEqual(order, ['close', 'pipeline'])

    def test_every_path_releases_and_closes_the_gate_before_the_pipeline_stops(self):
        def fire(name):
            def change():
                element = self.element('c')
                element.properties['connection-state'] = types.SimpleNamespace(value_nick=name)
                element.fire('notify::connection-state', types.SimpleNamespace(name='connection-state'))
                self.run_posted()
            return change

        def channel(signal, *args):
            def change():
                self.channel.handlers[signal](self.channel, *args)
                self.run_posted()
            return change

        def watchdog(seconds, **alive):
            def change():
                self.keep_alive(seconds, **alive)
                self.at(seconds - 0.1)
                self.assertIn('c', self.streams.ids())
                self.at(seconds)
            return change

        def broken():
            with patch.object(self.x, 'motion', side_effect=RuntimeError('x')):
                self.send(t='m', x=0.1, y=0.1)

        paths = {
            'sync ohne Sitzung': lambda: session.handle({'op': 'sync', 'sessions': []}, self.streams),
            'Verbindung zum Agenten weg': lambda: self.streams.keep(set()),
            'neue Steuerung': lambda: self.request('d', 'steuern'),
            'dieselbe Sitzung neu': lambda: self.request('c', 'steuern'),
            'disconnected': fire('disconnected'), 'failed': fire('failed'), 'closed': fire('closed'),
            'Kanal geschlossen': channel('on-close'), 'Kanalfehler': channel('on-error', None),
            'Höchstdauer 300 s': watchdog(300, activity=True),
            '6 s ohne Nachricht': watchdog(6, ping=False),
            '120 s ohne Eingabe': watchdog(120),
            '35 s ohne sync': watchdog(35, activity=True, sync=False),
            'Fehler bei der Eingabe': broken,
        }
        for name, path in paths.items():
            with self.subTest(name):
                self.events.clear()
                self.now = 1000.0
                pipeline = self.control()
                pipeline.events = self.events
                self.hold()
                try:
                    path()
                    self.assert_ended(pipeline)
                    replaced = name in ('neue Steuerung', 'dieselbe Sitzung neu')
                    self.assertEqual(self.remote.session is not None, replaced)
                finally:
                    self.streams.keep(set())

    def test_no_channel_ends_after_the_connect_limit(self):
        self.assertTrue(self.request('c', 'steuern')['ok'])
        for seconds in (7, 29):
            self.streams.keep({'c'})
            self.at(seconds)
            self.assertEqual(self.streams.ids(), ['c'])
        self.at(30)
        self.assertEqual((self.streams.ids(), self.notice.visible), ([], False))

    def test_from_the_connection_thread_release_happens_before_the_pipeline_stops(self):
        pipeline = self.control()
        self.hold()
        worker = threading.Thread(target=self.streams.keep, args=(set(),))
        worker.start()
        for _ in range(200):
            if self.posted:
                break
            time.sleep(0.01)
        self.assertFalse(self.remote.open())  # das Tor schließt sofort
        self.assertFalse(pipeline.stopped)  # die Pipeline wartet auf den Hauptthread
        self.run_posted()
        worker.join(5)
        self.assert_ended(pipeline)

    def test_hanging_main_loop_closes_the_gate_and_still_stops_the_pipeline(self):
        pipeline = self.control()
        self.hold()
        with patch.object(session, 'PATIENCE', 0.05):
            worker = threading.Thread(target=self.streams.keep, args=(set(),))
            worker.start()
            worker.join(5)
        self.assertTrue(pipeline.stopped)
        self.assertFalse(self.remote.open())
        self.run_posted()  # sobald der Hauptthread wieder läuft
        self.assertEqual(self.x.down, set())

    def test_a_failing_begin_fails_the_start(self):
        with patch.object(self.x, 'refresh', side_effect=OSError('kein Display')):
            answer = []
            worker = threading.Thread(target=lambda: answer.append(self.request('c', 'steuern')))
            worker.start()
            while worker.is_alive():
                self.run_posted()
                time.sleep(0.01)
        self.assertEqual((answer[0]['ok'], self.streams.ids()), (False, []))

    def test_rejected_data_channel_in_the_answer_aborts(self):
        for answer in ('v=0\r\nm=video 9 x 96\r\nm=application 0 UDP/DTLS/SCTP webrtc-datachannel\r\n',
                       'v=0\r\nm=video 9 x 96\r\n'):
            with patch.object(Pipeline, 'answer_with', answer):
                self.assertFalse(self.request('c', 'steuern')['ok'])
            self.assertEqual((self.streams.ids(), self.notice.visible, self.remote.session), ([], False, None))


class GateTest(ControlCase):
    def inputs(self):
        self.send(t='m', x=0.5, y=0.5)
        self.send(t='b', b=1, d=True, x=0.5, y=0.5)
        self.send(t='w', dx=0, dy=1)
        self.send(t='k', k=RETURN, d=True)
        self.send(t='k', k=CTRL, d=True)
        self.send(t='text', s='a')

    def test_nothing_is_injected_before_the_notice_is_mapped_or_after_unmap(self):
        self.control(mapped=False)
        self.assertTrue(self.notice.visible)
        self.inputs()
        self.assertEqual((self.events, self.x.mappings), ([], []))
        self.remote.mapped(True)
        self.hold()
        self.remote.mapped(False)
        self.assertEqual(self.x.down, set())
        del self.events[:]
        self.inputs()
        self.assertEqual((self.events, self.x.mappings), ([], []))

    def test_only_one_channel_named_input(self):
        self.assertTrue(self.request('c', 'steuern')['ok'])
        self.remote.mapped(True)
        other, first, second = Channel('x'), Channel(), Channel()
        for channel in (other, first, second):
            self.element('c').fire('on-data-channel', channel)
        self.assertEqual([bool(c.handlers) for c in (other, first, second)], [False, True, False])

    def test_views_have_no_data_channel(self):
        self.assertTrue(self.request('a', 'ansehen')['ok'])
        self.assertNotIn('on-data-channel', self.element('a').handlers)
        self.assertFalse(self.notice.visible)

    def test_limits_and_precedence(self):
        self.request('v', 'vorschau')
        self.control('c')
        self.assertEqual(self.streams.ids(), ['c'])
        self.assertFalse(self.request('v', 'vorschau')['ok'])
        self.request('a1', 'ansehen')
        self.request('a2', 'ansehen')  # zusammen höchstens 2; die Ansicht verdrängt nie die Steuerung
        self.assertEqual(self.streams.ids(), ['c', 'a2'])
        self.control('d')
        self.assertEqual(self.streams.ids(), ['a2', 'd'])
        self.request('a3', 'ansehen')
        self.assertEqual(self.streams.ids(), ['d', 'a3'])
        self.assertIn('width=1280,height=720', self.streams.running['d'].pipeline.description)
        self.assertEqual(session.LADDER['steuern'], session.LADDER['ansehen'])

    def test_sync_reports_control_and_it_needs_x(self):
        self.assertTrue(session.handle({'op': 'sync', 'sessions': []}, self.streams)['control'])
        self.streams.remote = None
        self.assertFalse(session.handle({'op': 'sync', 'sessions': []}, self.streams)['control'])
        self.assertFalse(self.request('c', 'steuern')['ok'])
        find = {'sctpenc', 'sctpdec'}.__contains__
        self.assertIsNone(session.control_missing({'XDG_SESSION_TYPE': 'x11'}, find))
        for environ in ({}, {'XDG_SESSION_TYPE': 'wayland'}):
            self.assertIn('X11', session.control_missing(environ, find))
        self.assertIn('sctpdec', session.control_missing({'XDG_SESSION_TYPE': 'x11'}, lambda e: e == 'sctpenc'))


class MessageTest(ControlCase):
    def test_validation(self):
        good = [{'t': 'ping', 'h': [], 'm': []}, {'t': 'm', 'x': 0, 'y': 1}, {'t': 'b', 'b': 3, 'd': False, 'x': .5, 'y': .5},
                {'t': 'w', 'dx': -1, 'dy': 0}, {'t': 'k', 'k': RETURN, 'd': True}, {'t': 'text', 's': 'ä' * 64}]
        for message in good:
            self.assertEqual(session.parse_message(json.dumps(message)), message)
        bad = ['', 'x', '[]', '"t"', 'null', '{}', '{"t":"exec"}', '{"t":["m"]}', '[' * 400,
               '{"t":"m","x":NaN,"y":0}', '{"t":"m","x":Infinity,"y":0}', '{"t":"m","x":1e400,"y":0}']
        bad += [json.dumps(m) for m in (
            {'t': 'm', 'x': -0.1, 'y': 0}, {'t': 'm', 'x': 0, 'y': 1.1}, {'t': 'm', 'x': True, 'y': 0},
            {'t': 'm', 'x': '0', 'y': 0}, {'t': 'm', 'x': 0},
            {'t': 'b', 'b': 4, 'd': True, 'x': 0, 'y': 0}, {'t': 'b', 'b': True, 'd': True, 'x': 0, 'y': 0},
            {'t': 'b', 'b': 1, 'd': 1, 'x': 0, 'y': 0}, {'t': 'b', 'b': 1, 'd': True},
            {'t': 'w', 'dx': 2, 'dy': 0}, {'t': 'w', 'dx': 0.5, 'dy': 0}, {'t': 'w', 'dy': 1},
            {'t': 'k', 'k': 0, 'd': True}, {'t': 'k', 'k': 2 ** 40, 'd': True}, {'t': 'k', 'k': 'a', 'd': True},
            {'t': 'k', 'k': 97}, {'t': 'ping', 'h': [True], 'm': []}, {'t': 'ping', 'h': 1, 'm': []},
            {'t': 'ping', 'h': [0] * 17, 'm': []}, {'t': 'ping'},
            {'t': 'text', 's': ''}, {'t': 'text', 's': 'a' * 65}, {'t': 'text', 's': 'a\n'},
            {'t': 'text', 's': '\x1b'}, {'t': 'text', 's': '\ud800'}, {'t': 'text', 's': '‮'},
            {'t': 'text', 's': 5})]
        for data in bad:
            self.assertIsNone(session.parse_message(data), data)

    def test_size_and_rate_limits(self):
        self.control()
        move = '{"t":"m","x":0,"y":0}'
        self.raw(move + ' ' * (513 - len(move)))
        self.raw(move[:-1] + ',"z":"' + 'ü' * 260 + '"}')  # unter 512 Zeichen, über 512 Byte
        self.assertEqual(self.events, [])
        self.now += 1
        self.raw(move + ' ' * (512 - len(move)))
        self.assertEqual(len(self.events), 1)
        self.now += 1
        del self.events[:]
        for _ in range(250):
            self.channel.handlers['on-message-string'](self.channel, move)
        self.assertEqual(len(self.posted), 1)  # der Hauptthread wird nur einmal geweckt
        self.run_posted()
        self.assertEqual(len(self.events), 200)
        self.now += 1
        self.raw(move)
        self.assertEqual(len(self.events), 201)

    def test_long_text_leaves_room_for_the_watchdogs(self):
        self.control()
        for index in range(100):  # nur freie Keycodes 200 bis 202: jeder Stapel wartet
            self.channel.handlers['on-message-string'](self.channel, json.dumps(
                {'t': 'text', 's': ''.join(chr(0x4e00 + index * 64 + i) for i in range(64))}))
        self.assertLessEqual(self.remote.backlog, session.MAX_BACKLOG)
        self.posted.pop(0)()
        self.assertEqual(len(self.x.typed), session.DRAIN_TEXT)
        self.assertLess(sum(self.sleeps), 1)
        self.assertEqual(len(self.posted), 1)  # der Rest folgt, nachdem die Zeitschaltuhr lief
        self.at(session.CONTROL_MAX)
        self.run_posted()
        self.assertIsNone(self.remote.session)
        self.assertEqual(len(self.x.typed), session.DRAIN_TEXT)

    def test_backlog_stays_bounded_while_typing(self):
        self.control()

        def flood():  # während des Tippens kommt weiter Text an
            self.now += 1
            for _ in range(20):
                self.channel.handlers['on-message-string'](self.channel, json.dumps({'t': 'text', 's': 'a' * 64}))
        self.on_sleep = flood
        flood()
        for _ in range(50):
            if self.posted:
                self.posted.pop(0)()
            self.assertLessEqual(self.remote.backlog, session.MAX_BACKLOG)
            self.assertLessEqual(len(self.remote.queue), 4 * session.MAX_RATE)
            self.assertEqual(self.remote.backlog, sum(len(m['s']) for _, m in self.remote.queue))

    def test_split_text_keeps_its_order(self):
        self.control()
        first = 'ab' * 20
        for text in (first, 'xyz'):
            self.channel.handlers['on-message-string'](self.channel, json.dumps({'t': 'text', 's': text}))
        self.run_posted()
        self.assertEqual(self.x.typed, first + 'xyz')

    def test_releases_survive_a_flood(self):
        self.control()
        self.hold()
        self.now += 1
        for _ in range(250):
            self.channel.handlers['on-message-string'](self.channel, '{"t":"m","x":0,"y":0}')
        self.send(t='k', k=CTRL, d=False)
        self.send(t='b', b=1, d=False, x=0.5, y=0.5)
        self.assertEqual(self.x.down, set())

    def test_error_handler_is_renewed(self):
        self.control()
        self.x.guarded = False
        self.at(1)
        self.assertTrue(self.x.guarded)

    def test_pointer_follows_the_picture_with_its_black_borders(self):
        for size, corners in (((1920, 1080), ((0, 0), (1919, 1079))),
                              ((1366, 768), ((0, 0), (1365, 767)))):
            self.assertEqual((session.screen_point(0, 0, *size), session.screen_point(1, 1, *size)), corners)
        # 4:3 in 16:9: je ein Achtel schwarzer Rand links und rechts
        self.assertEqual(session.screen_point(0.125, 0, 1024, 768), (0, 0))
        self.assertEqual(session.screen_point(0.5, 0.5, 1024, 768), (512, 384))
        self.assertEqual(session.screen_point(0.875, 1, 1024, 768), (1023, 767))
        self.assertEqual(session.screen_point(0, 0.5, 1024, 768), (0, 384))
        # 21:9: Ränder oben und unten
        self.assertEqual(session.screen_point(0.5, 0, 2560, 1080), (1280, 0))

    def test_buttons_and_wheel(self):
        self.control()
        self.send(t='b', b=3, d=False, x=0, y=0)  # nie gedrückt
        self.assertEqual(self.events, [])
        self.send(t='b', b=3, d=True, x=0, y=0)
        self.send(t='b', b=3, d=False, x=1, y=1)
        self.assertEqual(self.events, [('motion', 0, 0), ('button', 3, True), ('motion', 1919, 1079), ('button', 3, False)])
        for message, button in (({'dx': 0, 'dy': -1}, 4), ({'dx': 0, 'dy': 1}, 5), ({'dx': -1, 'dy': 0}, 6),
                                ({'dx': 1, 'dy': 0}, 7)):
            del self.events[:]
            self.send(t='w', **message)
            self.assertEqual(self.events, [('button', button, True), ('button', button, False)])


class KeyTest(ControlCase):
    def test_held_control_alt_delete_is_blocked(self):
        self.control()
        self.send(t='k', k=CTRL, d=True)
        self.send(t='k', k=ALT, d=True)
        self.assertFalse(self.tapped(0xffff))

    def test_control_alt_delete_is_blocked(self):
        self.control()
        self.x.state = 4 | 8
        self.assertFalse(self.tapped(0xffff))

    def tapped(self, keysym):
        del self.events[:]
        self.send(t='k', k=keysym, d=True)
        return bool(self.events)

    def test_only_modifiers_are_held(self):
        self.control()
        self.send(t='k', k=RETURN, d=True)
        code = self.x.codes[RETURN]
        self.assertEqual(self.events, [('key', code, True), ('key', code, False)])
        self.send(t='k', k=RETURN, d=False)
        self.assertEqual(len(self.events), 2)
        self.send(t='k', k=SHIFT, d=True)
        self.send(t='k', k=SHIFT, d=True)  # Tastenwiederholung des Browsers
        self.assertEqual(self.events[2:], [('key', self.x.codes[SHIFT], True)])
        self.send(t='k', k=SHIFT, d=False)
        self.send(t='k', k=SHIFT, d=False)
        self.assertEqual(self.events[3:], [('key', self.x.codes[SHIFT], False)])

    def test_blocked_keys(self):
        self.control()
        vt, terminate, ungrab, clear = 0x1008fe01, 0xfed5, 0x1008fe20, 0x1008fe21
        for keysym in (vt, terminate, ungrab, clear, 0xffe5, 0xffe7, 0x61, 0x31):
            self.assertFalse(self.tapped(keysym), hex(keysym))  # auch Buchstaben nur in Kombinationen
        for keysym in (F1, F12, BACKSPACE, RETURN):
            self.assertTrue(self.tapped(keysym), hex(keysym))
        self.send(t='k', k=SHIFT, d=True)
        self.assertFalse(self.tapped(0x61))  # Umschalt allein ist keine Kombination
        for control in (CTRL, CTRL_R):
            self.send(t='k', k=control, d=True)
            self.assertTrue(self.tapped(0x63))
            self.assertTrue(self.tapped(BACKSPACE))
            self.send(t='k', k=ALT, d=True)
            for keysym in (*range(F1, F12 + 1), BACKSPACE, vt, terminate, ungrab, clear):
                self.assertFalse(self.tapped(keysym), hex(keysym))
            self.send(t='k', k=ALT, d=False)
            self.send(t='k', k=control, d=False)

    def test_blocked_with_modifiers_latched_on_the_device(self):
        self.control()
        self.x.state = 4 | 8  # Strg und Alt wirken, ohne dass die Lehrkraft sie hält
        self.assertFalse(self.tapped(F1))
        self.assertFalse(self.tapped(BACKSPACE))
        self.x.state = 0
        self.send(t='k', k=ALT, d=True)
        self.x.state = 4
        self.assertFalse(self.tapped(F1))

    def test_uppercase_in_combinations_uses_the_letter_key(self):
        self.control()
        self.send(t='k', k=CTRL, d=True)
        self.send(t='k', k=ord('T'), d=True)
        self.assertIn(ord('t'), self.x.codes)
        self.assertNotIn(ord('T'), self.x.codes)

    def test_ping_releases_what_is_missing_and_never_presses(self):
        self.control()
        for keysym in (SHIFT, CTRL):
            self.send(t='k', k=keysym, d=True)
        for button in (1, 3):
            self.send(t='b', b=button, d=True, x=0, y=0)
        del self.events[:]
        self.send(t='ping', h=[CTRL, ALT], m=[3, 2])
        self.assertEqual(self.events, [('button', 1, False), ('key', self.x.codes[SHIFT], False)])
        self.send(t='ping', h=[], m=[])
        self.assertEqual(self.x.down, set())

    def test_startup_releases_modifiers_and_buttons(self):
        self.remote.startup()
        self.assertEqual([e for e in self.events if e[0] == 'button'], [('button', b, False) for b in (1, 2, 3)])
        released = {e[1] for e in self.events if e[0] == 'key' and e[2] is False}
        self.assertEqual(released, {self.x.codes[k] for k in (0xffe1, 0xffe2, CTRL, CTRL_R, ALT, 0xffea, ALTGR, SUPER, 0xffec)})


class TextTest(ControlCase):
    def assert_restored(self):
        self.assertEqual([self.x.table[code] for code in FREE], [[0, 0]] * 3)
        self.assertEqual(self.x.table[38], [0x61, 0x41])
        self.assertFalse(os.path.exists(self.record))
        self.assertEqual(self.x.down, set())

    def test_typing_in_batches_and_restoring_the_pool(self):
        self.control()
        self.send(t='text', s='Hallo Welt! äß€😀')
        self.assertEqual(self.x.typed, 'Hallo Welt! äß€😀')
        symbols = {keysym for _, keysym in self.x.mappings}
        self.assertLessEqual({ord('H'), ord('ä'), 0x010020ac, 0x0101f600, 0}, symbols)
        self.assertNotIn(0x20ac, symbols)
        self.assert_restored()
        del self.x.mappings[:], self.sleeps[:]
        self.send(t='text', s='aaaa')  # ein Stapel, eine Belegung
        self.assertEqual(self.x.mappings, [(200, ord('a')), (200, 0)])
        self.assertEqual(self.sleeps, [session.SETTLE, session.TYPE_WAIT])

    def test_queued_texts_form_one_batch_and_keep_their_order(self):
        self.control()
        for message in ({'t': 'text', 's': 'a'}, {'t': 'text', 's': 'b'}, {'t': 'k', 'k': RETURN, 'd': True},
                        {'t': 'text', 's': 'c'}):
            self.channel.handlers['on-message-string'](self.channel, json.dumps(message))
        self.run_posted()
        self.assertEqual((self.x.typed, len(self.sleeps)), ('abc', 4))
        keys = [e[1] for e in self.events if e[0] == 'key' and e[2]]
        self.assertEqual(keys, [200, 201, self.x.codes[RETURN], 200])

    def test_record_exists_only_while_keycodes_are_mapped(self):
        self.control()
        seen = []

        def look():
            with open(self.record) as handle:
                seen.append(json.load(handle))
        self.on_sleep = look
        self.send(t='text', s='ab')
        self.assertEqual(seen, [{'200': 97, '201': 98}] * 2)
        self.assert_restored()

    def test_refused_while_control_alt_or_super_are_held(self):
        self.control()
        for keysym in (CTRL, CTRL_R, ALT, SUPER):
            self.send(t='k', k=keysym, d=True)
            self.send(t='text', s='x')
            self.send(t='k', k=keysym, d=False)
        for state in (4, 8, 64):
            self.x.state = state
            self.send(t='text', s='x')
        self.assertEqual((self.x.typed, self.x.mappings), ('', []))
        self.x.state = 0
        for keysym in (SHIFT, ALTGR):
            self.send(t='k', k=keysym, d=True)
        self.send(t='text', s='@')
        self.assertEqual(self.x.typed, '@')

    def test_caps_lock_is_off_while_typing_and_restored(self):
        self.control()
        self.x.state = 2
        self.send(t='text', s='a')
        self.assertEqual([e for e in self.events if e[0] == 'caps'], [('caps', False), ('caps', True)])
        self.assertLess(self.events.index(('caps', False)), self.events.index(('key', 200, True)))
        self.assertEqual(self.x.state, 2)

    def test_ending_while_typing_stops_and_restores(self):
        self.control()
        self.on_sleep = lambda: self.remote.revoke('c')  # wie vom Verbindungs-Thread
        self.send(t='text', s='abcdef')
        self.assertEqual(self.x.typed, '')
        self.assert_restored()

    def test_no_free_keycode_types_nothing(self):
        self.control()
        self.x.table = {38: [0x61, 0x41]}
        self.send(t='text', s='a')
        self.assertEqual((self.x.mappings, self.events), ([], []))

    def test_restart_restores_recorded_keycodes_only_if_unchanged(self):
        self.x.table.update({200: [0xe4, 0xe4], 201: [0x78, 0x58]})  # 201 ist inzwischen anders belegt
        with open(self.record, 'w') as handle:
            json.dump({'200': 0xe4, '201': 0xf6, '38': 0x62, '999': 1}, handle)
        self.remote.startup()
        self.assertEqual(self.x.mappings, [(200, 0)])
        self.assertFalse(os.path.exists(self.record))

    def test_damaged_record_and_symlinks_are_not_followed(self):
        for content in ('x', '[]', '{"a":1}', '{"200":null}'):
            with open(self.record, 'w') as handle:
                handle.write(content)
            self.remote.startup()
            self.assertFalse(os.path.exists(self.record), content)
        target = self.record + '.ziel'
        with open(target, 'w') as handle:
            handle.write('{"200": 97}')
        os.symlink(target, self.record)
        self.x.table[200] = [97, 97]
        self.remote.startup()  # nicht gelesen
        self.assertEqual(self.x.mappings, [])
        os.symlink(target, self.record)
        self.assertRaises(OSError, self.remote.store, {98: 201})
        with open(target) as handle:
            self.assertEqual(handle.read(), '{"200": 97}')


class Function:
    """Attrappe einer C-Funktion: prüft Deklaration und Argumente wie ctypes."""

    def __init__(self, name, library):
        self.name, self.library = name, library

    def __call__(self, *args):
        assert 'argtypes' in vars(self) and 'restype' in vars(self), self.name + ' ohne argtypes/restype'
        assert len(args) == len(self.argtypes), self.name
        for kind, value in zip(self.argtypes, args):
            kind.from_param(value)
        self.library.calls.append((self.name, args))
        return self.library.results.get(self.name, 0)


class Library:
    def __init__(self, results):
        self.functions, self.results, self.calls = {}, results, []

    def __getattr__(self, name):
        return self.functions.setdefault(name, Function(name, self))


class X11LayerTest(unittest.TestCase):
    def test_every_call_is_declared_and_errors_are_handled(self):
        forwarded = []
        previous = session.X_ERROR_HANDLER(lambda display, event: forwarded.append(display) or 0)
        library = Library({'XOpenDisplay': 0x7f0000001000, 'XDefaultRootWindow': 0x123, 'XTestQueryExtension': 1,
                           'XSetErrorHandler': ctypes.cast(previous, ctypes.c_void_p).value,
                           'XKeysymToKeycode': 38, 'XPending': 0, 'XGetWindowAttributes': 1, 'XQueryTree': 1})
        loaded, libraries = [], {}  # je Bibliothek eigene Funktionen: ein Aufruf über die falsche fällt auf

        def load(name):
            loaded.append(name)
            libraries[name] = Library(library.results)
            return libraries[name]
        x = session.X11(load=load)
        self.assertEqual(loaded, ['libX11.so.6', 'libXtst.so.6', 'libXext.so.6'])
        x.size(), x.keycode(0x61), x.key(38, True), x.button(1, False), x.motion(3, 4), x.modifiers()
        x.caps_lock(True), x.mapping(), x.map_keycode(200, 0x010020ac), x.click_through(0x400001), x.sync(), x.refresh()
        x.window_state(0x400001)
        for each in libraries.values():
            for function in each.functions.values():
                self.assertIn('argtypes', vars(function), function.name)
        x11 = libraries['libX11.so.6']
        self.assertIs(x11.functions['XOpenDisplay'].restype, ctypes.c_void_p)
        self.assertIs(x11.functions['XDefaultRootWindow'].restype, ctypes.c_ulong)
        event = session.XErrorEvent(error_code=2, request_code=132)  # BadValue
        messages = []
        with patch.object(session, 'log', messages.append):
            self.assertEqual(x.on_error(x.display, ctypes.pointer(event)), 0)
        self.assertEqual((forwarded, len(messages)), ([], 1))
        x.on_error(0x999, ctypes.pointer(event))  # fremde Verbindung: bisheriger Empfänger
        self.assertEqual(forwarded, [0x999])

    def test_missing_display_or_xtest(self):
        for results in ({}, {'XOpenDisplay': 1}):
            self.assertRaises(OSError, session.X11, lambda name: Library(results))


class MainTest(unittest.TestCase):
    """Verdrahtung mit GTK und GLib als Attrappen: Hinweis, Wächter, Signale, Beenden."""

    def run_main(self, x11):
        modules = fake_gi()
        glib, gtk = MagicMock(), MagicMock()
        gtk.init_check.return_value = (True, [])
        modules['gi.repository'].GLib, modules['gi.repository'].Gtk = glib, gtk
        modules['gi.repository'].GdkX11 = MagicMock()
        modules['gi.repository'].Gdk = MagicMock()
        gtk.main.side_effect = lambda: [call.args[2]() for call in glib.unix_signal_add.call_args_list[:1]]  # SIGTERM
        streams = []
        real = session.Streams
        with patch.dict(sys.modules, modules), patch.dict(os.environ, {'XDG_SESSION_TYPE': 'x11'}), \
                patch.object(session.pwd, 'getpwuid', lambda uid: types.SimpleNamespace(pw_name=session.STUDENT)), \
                patch.object(session, 'X11', x11), patch.object(session, 'serve', lambda s: None), \
                patch.object(session.sys, 'argv', ['agent', '--child']), \
                patch.object(session, 'Streams', lambda changed: streams.append(real(changed)) or streams[0]), \
                patch.object(session, 'log', lambda text: None), patch.object(session.faulthandler, 'enable'):
            os.environ.pop('XDG_RUNTIME_DIR', None)
            self.assertEqual(session.main(), 0)
        return streams[0], glib, gtk

    def test_control_is_wired_up(self):
        x = FakeX([])
        x.click_through = MagicMock()
        streams, glib, gtk = self.run_main(lambda: x)
        remote = streams.remote
        self.assertEqual(remote.stop, streams.stop)
        x.click_through.assert_called_once()
        self.assertIn((1000, remote.tick), [call.args for call in glib.timeout_add.call_args_list])
        self.assertEqual(glib.unix_signal_add.call_count, 3)
        gtk.main_quit.assert_called_once()
        window = gtk.Window.return_value
        with patch.object(remote, 'mapped') as mapped:
            remote.notice.connect(remote.mapped)
            events = {call.args[0]: call.args[1] for call in window.connect.call_args_list}
            events['map-event'](window, None), events['unmap-event'](window, None)
        self.assertEqual([call.args for call in mapped.call_args_list], [(True,), (False,)])
        remote.notice.show(), remote.notice.raise_(), remote.notice.hide()

    def test_without_x_the_view_still_runs(self):
        def broken():
            raise OSError('XTEST fehlt')
        streams, glib, gtk = self.run_main(broken)
        self.assertIsNone(streams.remote)
        gtk.main.assert_called_once()


def make_streams():
    """Streams mit Fernsteuerung (Attrappen für GStreamer und X)."""
    with patch.dict(sys.modules, fake_gi()):
        streams = session.Streams(lambda active: None)
    streams.attach(session.Remote(FakeX([]), FakeNotice(), lambda function: function(), sleep=lambda seconds: None))
    return streams


class SnapshotTest(unittest.TestCase):
    def test_parameters_are_validated_before_any_capture(self):
        streams = make_streams()
        for request in ({'format': 'gif', 'width': 800}, {'format': 'png', 'width': 50}, {'format': 'png', 'width': 4000},
                        {'format': 'png', 'width': '800'}, {'format': 'png', 'width': True}, {}):
            answer = streams.snapshot(request)
            self.assertEqual((answer['ok'], answer['code']), (False, 'invalid'), request)

    def test_screenshot_operation_needs_a_valid_id(self):
        streams = make_streams()
        for job in (None, 5, 'a b', 'x' * 65):
            self.assertEqual(session.handle({'op': 'screenshot', 'id': job, 'format': 'png', 'width': 800}, streams)['ok'], False)


class FakeUI:
    """GTK-Schicht als Attrappe: merkt sich, was angezeigt, gegriffen und geschlossen wurde."""

    def __init__(self):
        self.lock_text, self.notice, self.grabbed, self.grab_ok = None, False, [], True
        self.shown, self.refreshed, self.log = {}, 0, []
        self.tampered = set()
        self.fail_lock = self.fail_message = False

    def set_lock(self, text):
        if text is not None and self.fail_lock:
            raise RuntimeError('kein Fenster')
        self.lock_text = text

    def set_notice(self, on):
        self.notice = on

    def grab(self, kind):
        self.log.append(('grab', kind))
        if self.grab_ok:
            self.grabbed.append(kind)
        return self.grab_ok

    def ungrab(self):
        self.log.append(('ungrab',))
        self.grabbed.clear()

    def show_message(self, sender, text, confirm, acknowledged):
        if self.fail_message:
            raise RuntimeError('kein Fenster')
        handle = types.SimpleNamespace(sender=sender, text=text, confirm=confirm, acknowledged=acknowledged, closed=False)
        handle.close = lambda: setattr(handle, 'closed', True)
        self.shown[len(self.shown)] = handle
        return handle

    def refresh(self):
        self.refreshed += 1

    def repair(self):
        found, self.tampered = self.tampered, set()
        return found


class ClassroomCase(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(session, 'log', lambda text: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.ui, self.now, self.busy, self.spawned = FakeUI(), 1000.0, False, []
        self.present = {'firefox', 'libreoffice', 'xdg-open', 'thunar'}
        self.spawn_error = None
        self.state = {'inode': 1, 'time': 1, 'owner': 0, 'mode': 0o100644}  # Notfalldatei: None = fehlt
        self.emergency_file = None
        self.classroom = self.build()

    def which(self, name):
        return '/usr/bin/' + name if name in self.present else None

    def spawn(self, argv, **kwargs):
        if self.spawn_error:
            raise self.spawn_error
        self.spawned.append((argv, kwargs))
        return types.SimpleNamespace(poll=lambda: None)

    def lstat(self, path):
        if path != '/run/test-unlock' or self.emergency_file is None:
            raise FileNotFoundError(path)
        state = self.emergency_file
        return types.SimpleNamespace(st_ino=state['inode'], st_mtime_ns=state['time'], st_uid=state['owner'], st_mode=state['mode'])

    def build(self, **extra):
        options = dict(which=self.which, spawn=self.spawn, apps_file=str(self.dir / 'apps.json'), emergency='/run/test-unlock',
                       environ={'DISPLAY': ':0', 'PYTHONPATH': '/x', 'HOME': '/home/schueler'}, clock=lambda: self.now)
        options.update(extra)
        with patch.object(session.os, 'lstat', self.lstat):
            return session.Classroom(self.ui, lambda function: function(), lambda: self.busy, **options)

    def op(self, op, job='a' * 32, **fields):
        return self.classroom.perform({'op': op, 'id': job, **fields})

    def tick(self, seconds=0, emergency=None):
        self.now += seconds
        with patch.object(session.os, 'lstat', self.lstat):
            self.classroom.tick()


class LockTest(ClassroomCase):
    def test_lock_shows_the_windows_holds_the_input_and_reports_it(self):
        answer = self.op('lock', text='Bitte zuhören.\nRaum 5', seconds=60)
        self.assertEqual(answer, {'ok': True, 'error': '', 'code': None, 'executed': True, 'data': None})
        self.assertEqual((self.ui.lock_text, self.ui.grabbed), ('Bitte zuhören.\nRaum 5', ['lock']))
        self.assertEqual(self.classroom.report()['screen_lock'], True)
        self.assertEqual(self.op('unlock')['ok'], True)
        self.assertEqual((self.ui.lock_text, self.ui.grabbed, self.classroom.report()['screen_lock']), (None, [], False))
        self.assertEqual(self.op('unlock')['ok'], True)  # nochmal: nichts zu tun

    def test_lock_ends_at_the_latest_after_its_duration_and_is_capped(self):
        self.op('lock', text='x', seconds=99999)
        self.assertEqual(self.classroom.lock_until, self.now + session.LOCK_MAX)
        self.tick(session.LOCK_MAX - 1)
        self.assertIsNotNone(self.ui.lock_text)
        self.tick(1)
        self.assertEqual((self.ui.lock_text, self.ui.grabbed), (None, []))

    def test_invalid_parameters_lock_nothing(self):
        for fields in ({'text': 'x', 'seconds': 9}, {'text': 'x', 'seconds': True}, {'text': 'x', 'seconds': '60'},
                       {'text': 'x', 'seconds': 60.5}, {'text': 'x', 'seconds': None}, {'text': 'x' * 501, 'seconds': 60},
                       {'text': 'a\x07b', 'seconds': 60}, {'text': 'a\u202eb', 'seconds': 60}, {'text': 5, 'seconds': 60},
                       {'text': 'a\x00', 'seconds': 60}):
            answer = self.op('lock', **fields)
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'invalid', False), fields)
        self.assertEqual((self.ui.lock_text, self.ui.grabbed, self.classroom.lock_until), (None, [], None))

    def test_markup_is_passed_on_as_plain_text(self):
        self.op('lock', text='<b>fett</b> &amp; <span foreground="red">x</span>', seconds=60)
        self.assertEqual(self.ui.lock_text, '<b>fett</b> &amp; <span foreground="red">x</span>')

    def test_a_failing_window_leaves_no_lock_behind(self):
        self.ui.fail_lock = True
        answer = self.op('lock', text='x', seconds=60)
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))
        self.assertEqual((self.classroom.lock_until, self.ui.grabbed, self.classroom.report()['screen_lock']), (None, [], False))

    def test_emergency_release_ends_every_lock_once(self):
        self.op('lock', text='x', seconds=600)
        self.op('input-lock', job='b' * 32, seconds=600)
        self.tick(5)
        self.assertEqual((self.classroom.report()['screen_lock'], self.classroom.report()['input_lock']), (True, True))
        self.emergency_file = dict(self.state)
        self.tick(1)
        self.assertEqual((self.ui.lock_text, self.ui.notice, self.ui.grabbed), (None, False, []))
        self.assertEqual((self.classroom.report()['screen_lock'], self.classroom.report()['input_lock']), (False, False))
        self.op('lock', job='c' * 32, text='neu', seconds=600)  # dieselbe, alte Datei sperrt nicht erneut frei
        self.tick(5)
        self.assertEqual(self.ui.lock_text, 'neu')
        self.emergency_file = dict(self.state, inode=2)  # root legt sie neu an
        self.tick(1)
        self.assertIsNone(self.ui.lock_text)

    def test_a_file_that_existed_at_the_start_or_is_not_from_root_does_nothing(self):
        self.emergency_file = dict(self.state)
        self.classroom = self.build()  # beim Start vorhanden
        self.op('lock', text='x', seconds=600)
        self.tick(1)
        self.assertIsNotNone(self.ui.lock_text)
        for change in ({'inode': 9, 'owner': 1001}, {'inode': 10, 'mode': 0o120777}, {'inode': 11, 'mode': 0o040755}):
            self.emergency_file = dict(self.state, **change)
            self.tick(1)
            self.assertIsNotNone(self.ui.lock_text, change)

    def test_a_restart_has_no_locks(self):
        self.op('lock', text='x', seconds=600)
        fresh = self.build()
        self.assertEqual((fresh.report()['screen_lock'], fresh.report()['input_lock'], fresh.grabbing()), (False, False, False))


class InputLockTest(ClassroomCase):
    def test_input_lock_grabs_shows_a_notice_and_ends_by_itself(self):
        self.assertEqual(self.op('input-lock', seconds=99999)['ok'], True)
        self.assertEqual((self.ui.grabbed, self.ui.notice, self.classroom.report()['input_lock']), (['input'], True, True))
        self.assertEqual(self.classroom.input_until, self.now + session.INPUT_MAX)
        self.tick(session.INPUT_MAX)
        self.assertEqual((self.ui.grabbed, self.ui.notice, self.classroom.report()['input_lock']), ([], False, False))
        self.op('input-lock', seconds=60)
        self.assertEqual(self.op('input-unlock')['ok'], True)
        self.assertEqual((self.ui.grabbed, self.ui.notice), ([], False))

    def test_refused_while_remote_control_runs(self):
        self.busy = True
        answer = self.op('input-lock', seconds=60)
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'busy', False))
        self.assertEqual((self.ui.grabbed, self.ui.notice, self.classroom.input_until), ([], False, None))

    def test_a_failed_grab_is_an_error_without_a_lock(self):
        self.ui.grab_ok = False
        answer = self.op('input-lock', seconds=60)
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))
        self.assertEqual((self.ui.notice, self.classroom.report()['input_lock']), (False, False))

    def test_a_foreign_grab_is_named_in_the_error(self):
        self.ui.grab_ok, self.ui.grab_reason = False, 'held'
        answer = self.op('input-lock', seconds=60)
        self.assertEqual((answer['ok'], answer['code']), (False, 'failed'))
        self.assertIn('von einem anderen Programm gehalten', answer['error'])

    def test_invalid_duration_and_wayland(self):
        for seconds in (0, 9, True, '60', None, 1.5):
            self.assertEqual(self.op('input-lock', seconds=seconds)['code'], 'invalid', seconds)
        self.classroom = self.build(x11=False)
        self.assertEqual(self.op('input-lock', seconds=60)['code'], 'unsupported')
        self.assertNotIn('input-lock', self.classroom.capabilities())

    def test_remote_control_is_refused_while_the_input_is_held(self):
        streams = make_streams()
        streams.classroom = self.classroom
        self.op('input-lock', seconds=60)
        answer = session.handle({'op': 'start', 'session': 'c', 'offer': CONTROL_OFFER, 'mode': 'steuern'}, streams)
        self.assertEqual((answer['ok'], answer['code']), (False, 'busy'))
        self.op('input-unlock')
        with patch.object(Pipeline, 'answer_with', CONTROL_ANSWER):
            self.assertTrue(session.handle({'op': 'start', 'session': 'c', 'offer': CONTROL_OFFER, 'mode': 'steuern'}, streams)['ok'])

    def test_a_lock_during_remote_control_waits_for_its_end_before_grabbing(self):
        self.busy = True
        self.assertTrue(self.op('lock', text='x', seconds=600)['ok'])
        self.assertEqual((self.ui.lock_text, self.ui.grabbed), ('x', []))
        self.tick(1)
        self.assertEqual(self.ui.grabbed, [])
        self.busy = False
        self.tick(1)
        self.assertEqual(self.ui.grabbed, ['lock'])

    def test_lock_keeps_the_grab_until_both_are_released(self):
        self.op('lock', text='x', seconds=600)
        self.op('input-lock', job='b' * 32, seconds=600)
        self.op('unlock')
        self.assertEqual(self.ui.grabbed, ['input'])
        self.op('input-unlock', job='c' * 32)
        self.assertEqual(self.ui.grabbed, [])


class MessageTest2(ClassroomCase):
    def events(self):
        return self.classroom.take_events()

    def test_message_with_confirmation_waits_for_the_click(self):
        answer = self.op('message', text='Aufräumen!\nZeile 2 äöüß', sender='Frau Müller', confirm=True)
        self.assertEqual((answer['ok'], answer['executed'], answer.get('running')), (True, True, True))
        window = self.ui.shown[0]
        self.assertEqual((window.sender, window.text), ('Frau Müller', 'Aufräumen!\nZeile 2 äöüß'))
        self.assertEqual(self.events(), [{'id': 'a' * 32, 'event': 'shown'}])
        window.acknowledged()
        self.assertEqual((window.closed, self.events()), (True, [{'id': 'a' * 32, 'event': 'acknowledged'}]))
        window.acknowledged()  # zweiter Klick: kein zweites Ereignis
        self.assertEqual(self.events(), [])

    def test_message_without_confirmation_is_shown_and_closes_by_itself(self):
        answer = self.op('message', text='Hallo', sender='', confirm=False)
        self.assertEqual((answer['ok'], 'running' in answer, self.ui.shown[0].sender), (True, False, 'Lehrkraft'))
        self.assertEqual(self.events(), [{'id': 'a' * 32, 'event': 'shown'}])
        self.tick(session.SHOW_SECONDS)
        self.assertTrue(self.ui.shown[0].closed)
        self.assertEqual(self.events(), [])

    def test_confirmation_waits_longer_but_not_forever(self):
        self.op('message', text='x', sender='a', confirm=True)
        self.tick(session.SHOW_SECONDS + 1)
        self.assertFalse(self.ui.shown[0].closed)
        self.tick(session.CONFIRM_SECONDS)
        self.assertTrue(self.ui.shown[0].closed)

    def test_invalid_messages_show_nothing(self):
        bad = ({'text': ''}, {'text': '   '}, {'text': 'x' * 1001}, {'text': None}, {'text': 'x', 'sender': 'x' * 81},
               {'text': 'x', 'sender': 'a\nb'}, {'text': 'x', 'confirm': 'ja'}, {'text': 'x', 'confirm': 1},
               {'text': 'a\x1b[31m'}, {'text': 'a\u202eb'}, {'text': 'x', 'sender': 'a\u202eb'})
        for fields in bad:
            fields = {'sender': 'a', 'confirm': False, **fields}
            self.assertEqual(self.op('message', **fields)['code'], 'invalid', fields)
        self.assertEqual((self.ui.shown, self.events()), ({}, []))
        self.assertTrue(self.op('message', text='x' * 1000, sender='y' * 80, confirm=False)['ok'])  # genau die Grenze

    def test_at_most_three_windows(self):
        for number in range(4):
            self.op('message', job=str(number) * 32, text='n', sender='s', confirm=True)
        self.assertEqual([w.closed for w in self.ui.shown.values()], [True, False, False, False])

    def test_window_failure_is_an_error_without_an_event(self):
        self.ui.fail_message = True
        answer = self.op('message', text='x', sender='a', confirm=True)
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))
        self.assertEqual(self.events(), [])

    def test_events_are_taken_at_most_eight_at_a_time(self):
        for number in range(12):
            self.classroom.add_event('j%d' % number, 'shown')
        self.assertEqual(len(self.events()), 8)
        self.assertEqual(len(self.events()), 4)


class ProgramTest(ClassroomCase):
    def test_a_fixed_program_starts_without_a_shell_and_without_server_arguments(self):
        answer = self.op('launch', app='libreoffice-writer', args=['--evil'], cmd='rm -rf /')
        self.assertEqual((answer['ok'], answer['executed']), (True, True))
        argv, kwargs = self.spawned[0]
        self.assertEqual(argv, ['/usr/bin/libreoffice', '--writer'])
        self.assertIs(kwargs['shell'], False)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertNotIn('PYTHONPATH', kwargs['env'])
        self.assertEqual(kwargs['env']['DISPLAY'], ':0')

    def test_unknown_or_missing_programs_are_not_available(self):
        for app in ('unbekannt', 'geany'):  # geany ist in der Liste, aber nicht installiert
            answer = self.op('launch', app=app)
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'not-available', False), app)
        self.assertEqual(self.spawned, [])

    def test_malicious_ids_are_rejected(self):
        for app in ('../../bin/sh', '/bin/sh', 'firefox; reboot', 'firefox && id', 'Firefox', '', ' firefox', 'firefox\n',
                    'a' * 41, '-firefox', 5, None, ['firefox'], '$(id)', 'fire`id`fox'):
            self.assertEqual(self.op('launch', app=app)['code'], 'invalid', app)
        self.assertEqual(self.spawned, [])

    def test_no_display_or_spawn_error_start_nothing(self):
        self.classroom = self.build(environ={'HOME': '/x'})
        self.assertEqual(self.op('launch', app='firefox')['code'], 'no-session')
        self.classroom = self.build()
        self.spawn_error = OSError('weg')
        answer = self.op('launch', app='firefox')
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'failed', False))

    def test_report_lists_only_installed_programs(self):
        self.assertEqual(self.classroom.report()['apps'], ['firefox', 'libreoffice-calc', 'libreoffice-impress', 'libreoffice-writer', 'thunar'])
        self.present = {'xdg-open'}
        self.assertEqual(self.classroom.report()['apps'], [])
        self.assertNotIn('launch', self.classroom.capabilities())

    def apps_file(self, content, uid=0, mode=0o100644, name='apps.json'):
        path = self.dir / name
        path.write_text(content)
        real = os.fstat

        def fstat(fd):
            info = real(fd)
            return types.SimpleNamespace(st_mode=mode, st_uid=uid, st_size=info.st_size)
        return path, patch.object(session.os, 'fstat', fstat)

    def test_the_optional_list_is_used_only_when_root_owns_it_and_nobody_else_can_write(self):
        content = json.dumps({'tuxpaint': ['/usr/games/tuxpaint', '--fullscreen'], 'relativ': ['tuxpaint'],
                              'Gross': ['/usr/bin/x'], 'firefox': ['/opt/ff/firefox'], 'leer': [], 'zahl': [1]})
        path, owned = self.apps_file(content)
        self.present |= {'/usr/games/tuxpaint', '/opt/ff/firefox'}
        self.which = lambda name: name if name.startswith('/') and name in self.present else '/usr/bin/' + name if name in self.present else None
        self.classroom = self.build(which=self.which)
        with owned:
            apps = self.classroom.catalog()
            self.assertEqual((apps['tuxpaint'], apps['firefox']), (['/usr/games/tuxpaint', '--fullscreen'], ['/opt/ff/firefox']))
            self.assertEqual({'relativ', 'Gross', 'leer', 'zahl'} & set(apps), set())
            self.assertEqual(self.op('launch', app='tuxpaint')['ok'], True)
        for uid, mode in ((1001, 0o100644), (0, 0o100664), (0, 0o100646), (0, 0o040755)):
            path, patched = self.apps_file(content, uid, mode)
            with patched:
                self.assertEqual(self.classroom.catalog(), session.FIXED_APPS, (uid, mode))

    def test_the_real_file_of_a_normal_user_is_ignored_and_links_are_not_followed(self):
        if os.getuid() == 0:
            self.skipTest('als root nicht aussagekräftig')
        path = self.dir / 'apps.json'
        path.write_text('{"tuxpaint": ["/usr/games/tuxpaint"]}')
        self.assertEqual(self.classroom.catalog(), session.FIXED_APPS)
        path.unlink()
        target = self.dir / 'ziel.json'
        target.write_text('{"tuxpaint": ["/usr/games/tuxpaint"]}')
        path.symlink_to(target)
        _, owned = self.apps_file('{"tuxpaint": ["/usr/games/tuxpaint"]}', name='ziel.json')
        with owned:
            self.assertEqual(self.classroom.catalog(), session.FIXED_APPS)

    def test_a_damaged_list_leaves_the_fixed_one(self):
        for content in ('x', '[]', '{"a": ', '"text"', '{"firefox": "/bin/sh"}'):
            path, owned = self.apps_file(content)
            with owned:
                self.assertEqual(self.classroom.catalog(), session.FIXED_APPS, content)


class UrlTest(ClassroomCase):
    def test_http_and_https_start_the_browser_opener_without_a_shell(self):
        for url in ('https://de.wikipedia.org/wiki/Mäuse', 'http://10.1.1.5:8080/a?b=1&c=$(reboot);ls|cat#x',
                    'HTTPS://Example.org', 'http://[::1]:8000/'):
            self.spawned.clear()
            answer = self.op('open-url', url=url)
            self.assertEqual((answer['ok'], answer['executed']), (True, True), url)
            argv, kwargs = self.spawned[0]
            self.assertEqual(argv, ['/usr/bin/xdg-open', url])  # ein einziges Argument, nie durch eine Shell
            self.assertIs(kwargs['shell'], False)

    def test_malicious_or_malformed_addresses_are_rejected(self):
        bad = ('javascript:alert(1)', 'file:///etc/passwd', 'data:text/html,x', 'ftp://example.org/', 'about:blank', 'mailto:a@b.de',
               'http://', 'https:///pfad', '//example.org', 'example.org', 'http://user:pw@example.org/', 'http://a@evil.example/',
               'http://example.org/ x', 'http://example.org/\n', 'http://exa\tmple.org', 'http://example.org/\x00', 'http://example.org/\x7f',
               'http://example.org\\@evil', 'http://example.org:99999/', 'http://example.org:abc/', 'http://[::1/', '-oProxy=x',
               'http://example.org/\u202e', 'https://example.org/' + 'a' * 2000, '', ' http://example.org', 5, None, ['http://a.de'])
        for url in bad:
            answer = self.op('open-url', url=url)
            self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'invalid', False), url)
        self.assertEqual(self.spawned, [])
        self.assertTrue(self.op('open-url', url='https://example.org/' + 'a' * 1980)['ok'])  # unter der Grenze

    def test_without_the_opener_there_is_no_capability_and_no_start(self):
        self.present.discard('xdg-open')
        self.assertNotIn('open-url', self.classroom.capabilities())
        self.assertEqual(self.op('open-url', url='https://example.org/')['code'], 'not-available')


class ClassroomWiringTest(ClassroomCase):
    def test_capabilities_and_report_come_with_every_sync(self):
        streams = make_streams()
        streams.classroom = self.classroom
        self.classroom.add_event('j1', 'shown')
        answer = session.handle({'op': 'sync', 'sessions': []}, streams)
        self.assertEqual(answer['capabilities'], ['screen-lock', 'input-lock', 'message', 'launch', 'open-url', 'user-info', 'screenshot'])
        self.assertEqual(answer['events'], [{'id': 'j1', 'event': 'shown'}])
        self.assertEqual(set(answer['report']), {'user', 'graphical', 'screen_lock', 'input_lock', 'apps'})
        self.assertEqual(session.handle({'op': 'sync', 'sessions': []}, streams)['events'], [])  # nur einmal geliefert

    def test_operations_need_valid_ids_and_known_names(self):
        streams = make_streams()
        streams.classroom = self.classroom
        for request in ({'op': 'lock', 'text': 'x', 'seconds': 60}, {'op': 'lock', 'id': 'a b', 'text': 'x', 'seconds': 60},
                        {'op': 'lock', 'id': 5, 'text': 'x', 'seconds': 60}, {'op': 'lock', 'id': 'x' * 65, 'text': 'x', 'seconds': 60}):
            self.assertEqual(session.handle(request, streams)['code'], 'invalid', request)
        self.assertEqual(self.ui.lock_text, None)
        self.assertEqual(session.handle({'op': 'shell', 'id': 'a', 'cmd': 'id'}, streams), {'ok': False, 'error': 'Aktion nicht erlaubt'})
        streams.classroom = None
        answer = session.handle({'op': 'lock', 'id': 'a', 'text': 'x', 'seconds': 60}, streams)
        self.assertEqual((answer['ok'], answer['code'], answer['executed']), (False, 'unsupported', False))

    def test_operations_run_in_the_main_thread_and_a_stuck_loop_is_reported(self):
        posted, results = [], []
        self.classroom = self.build()
        self.classroom.post = posted.append
        worker = threading.Thread(target=lambda: results.append(self.op('lock', text='x', seconds=60)))
        worker.start()
        while worker.is_alive():
            while posted:
                posted.pop(0)()
            time.sleep(0.01)
        self.assertEqual((results[0]['ok'], self.ui.lock_text), (True, 'x'))
        self.classroom.post = lambda function: None  # Hauptschleife steht
        with patch.object(session, 'PATIENCE', 0.05):
            stuck = []
            worker = threading.Thread(target=lambda: stuck.append(self.op('unlock')))
            worker.start()
            worker.join(5)
        self.assertEqual((stuck[0]['ok'], stuck[0]['code'], 'executed' in stuck[0] and stuck[0]['executed']), (False, 'failed', None))

    def test_shutdown_releases_everything(self):
        self.op('lock', text='x', seconds=600)
        self.op('input-lock', job='b' * 32, seconds=600)
        self.op('message', job='c' * 32, text='x', sender='a', confirm=True)
        self.classroom.shutdown()
        self.assertEqual((self.ui.lock_text, self.ui.notice, self.ui.grabbed, self.ui.shown[0].closed), (None, False, [], True))

    def test_timer_survives_errors(self):
        self.ui.refresh = lambda: 1 / 0
        self.assertTrue(self.classroom.tick())

    def test_main_wires_the_classroom_and_its_timer(self):
        x = FakeX([])
        x.click_through = MagicMock()
        streams, glib, gtk = MainTest.run_main(self, lambda: x)
        self.assertIsInstance(streams.classroom, session.Classroom)
        self.assertIn((1000, streams.classroom.tick), [call.args for call in glib.timeout_add.call_args_list])


class TamperedLockTest(ClassroomCase):
    """C17-022: Ein von außen verändertes Sperrfenster wird neu gegriffen und bis dahin nicht als gesperrt gemeldet."""

    def test_a_tampered_screen_lock_is_grabbed_again_and_reported_only_when_it_held(self):
        self.op('lock', text='', seconds=60)
        self.ui.log.clear()
        self.ui.tampered = {'lock'}
        self.tick(1)
        self.assertEqual(self.ui.log, [('ungrab',), ('grab', 'lock')])
        self.assertFalse(self.classroom.report()['screen_lock'])
        self.tick(1)
        self.assertTrue(self.classroom.report()['screen_lock'])
        self.assertEqual(self.ui.log, [('ungrab',), ('grab', 'lock')])

    def test_tampering_stays_reported_long_enough_for_the_agent_to_see_it(self):
        self.op('lock', text='', seconds=600)
        self.assertNotIn('tampered', self.classroom.report())
        self.ui.tampered = {'lock'}
        self.tick(1)
        self.tick(session.TAMPER_REPORT - 1)
        self.assertEqual((self.classroom.report()['tampered'], self.classroom.report()['screen_lock']), (True, True))
        self.tick(2)
        self.assertNotIn('tampered', self.classroom.report())

    def test_a_tampered_input_lock_is_grabbed_again(self):
        self.op('input-lock', seconds=60)
        self.ui.log.clear()
        self.ui.tampered = {'input'}
        self.tick(1)
        self.assertEqual(self.ui.log, [('ungrab',), ('grab', 'input')])
        self.assertFalse(self.classroom.report()['input_lock'])


class ClassroomUITest(unittest.TestCase):
    """GTK und GDK als Attrappen: Texte gehen nur über set_text, je Monitor ein Fenster, Grab und Aufräumen."""

    def setUp(self):
        self.gtk, self.gdk = MagicMock(), MagicMock()
        self.labels = []

        def label(*args, **kwargs):
            item = MagicMock()
            self.labels.append(item)
            return item
        self.gtk.Label.side_effect = label
        self.windows = []
        self.gtk.Window.side_effect = lambda **kw: self.windows.append(MagicMock()) or self.windows[-1]
        display = self.gdk.Display.get_default.return_value
        display.get_n_monitors.return_value = 2
        areas = [types.SimpleNamespace(x=0, y=0, width=1920, height=1080), types.SimpleNamespace(x=1920, y=0, width=800, height=600)]
        display.get_monitor.side_effect = lambda i: types.SimpleNamespace(get_geometry=lambda: areas[i])
        self.ui = session.ClassroomUI(self.gtk, self.gdk)

    def test_one_lock_window_per_monitor_with_plain_text(self):
        text = '<b>x</b> &amp; %s {0}'
        self.ui.set_lock(text)
        self.assertEqual(len(self.ui.locks), 2)
        self.assertEqual(sorted(w.set_size_request.call_args.args for w in self.windows), [(800, 600), (1920, 1080)])
        for label in self.labels:
            label.set_use_markup.assert_called_with(False)
            self.assertFalse(label.set_markup.called)
        self.assertTrue(any(call.args == (text,) for label in self.labels for call in label.set_text.call_args_list))
        self.ui.set_lock(None)
        self.assertEqual((self.ui.locks, [w.destroy.called for w in self.windows[:2]]), ({}, [True, True]))

    def test_message_is_plain_text_scrolls_and_has_a_button(self):
        sender, text = '<i>Chef</i>', '<script>alert(1)</script>\nZweite Zeile äöü'
        clicks = []
        handle = self.ui.show_message(sender, text, True, lambda: clicks.append(1))
        set_texts = [call.args[0] for label in self.labels for call in label.set_text.call_args_list]
        self.assertIn(text, set_texts)
        self.assertIn('Nachricht von ' + sender, set_texts)
        for label in self.labels:
            self.assertFalse(label.set_markup.called)
            label.set_use_markup.assert_called_with(False)
        self.gtk.Button.new_with_label.assert_called_with('Gelesen')
        self.gtk.Button.new_with_label.return_value.connect.call_args.args[1]()
        self.assertEqual(clicks, [1])
        handle.close()
        self.assertTrue(self.windows[-1].destroy.called)
        self.assertEqual(self.ui.messages, [])

    def test_grab_uses_the_seat_and_reports_failure(self):
        self.ui.set_notice(True)
        seat = self.gdk.Display.get_default.return_value.get_default_seat.return_value
        surface = self.windows[-1].get_window.return_value
        surface.get_display.return_value.get_default_seat.return_value = seat
        seat.grab.return_value = self.gdk.GrabStatus.SUCCESS
        self.assertTrue(self.ui.grab('input'))
        self.assertEqual(seat.grab.call_args.args[:3], (surface, self.gdk.SeatCapabilities.ALL, True))
        seat.grab.return_value = 'ALREADY_GRABBED'
        self.assertFalse(self.ui.grab('input'))
        seat.grab.side_effect = RuntimeError('x')
        self.assertFalse(self.ui.grab('input'))
        self.assertFalse(session.ClassroomUI(self.gtk, self.gdk).grab('lock'))  # kein Fenster
        with patch.object(session, 'log', lambda text: None):
            self.ui.ungrab()


class RepairTest(unittest.TestCase):
    """C17-022: Prüfung der Fenster gegen den X-Server."""

    def setUp(self):
        patcher = patch.object(session, 'log', lambda text: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gtk, self.gdk, self.x = MagicMock(), MagicMock(), MagicMock()
        self.windows = []

        def window(**kwargs):
            item = MagicMock()
            item.get_window.return_value.get_xid.return_value = len(self.windows) + 1
            item.get_window.return_value.get_scale_factor.return_value = 1
            self.windows.append(item)
            return item
        self.gtk.Window.side_effect = window
        display = self.gdk.Display.get_default.return_value
        display.get_n_monitors.return_value = 1
        display.get_monitor.return_value.get_geometry.return_value = types.SimpleNamespace(x=0, y=0, width=1280, height=800)
        self.ui = session.ClassroomUI(self.gtk, self.gdk, x=self.x)
        self.states = {}
        self.x.window_state.side_effect = lambda xid: self.states.get(xid, self.state())

    def state(self, **changes):
        return types.SimpleNamespace(**{'viewable': True, 'top': True, 'shaped': False, 'translucent': False,
                                        'area': (0, 0, 1280, 800), **changes})

    def test_untouched_windows_stay(self):
        self.ui.set_lock('x')
        self.ui.set_notice(True)
        self.assertEqual((self.ui.repair(), len(self.windows)), (set(), 2))

    def test_every_change_from_outside_replaces_the_lock_window(self):
        self.ui.set_lock('x')
        for change in ({'viewable': False}, {'top': False}, {'shaped': True}, {'translucent': True},
                       {'area': (1280, 0, 1280, 800)}, {'area': (0, 0, 10, 10)}, None):
            old = self.ui.locks[(0, 0, 1280, 800)][0]
            self.states[len(self.windows)] = None if change is None else self.state(**change)
            self.assertEqual(self.ui.repair(), {'lock'}, change)
            old.destroy.assert_called_once()
            self.assertIsNot(self.ui.locks[(0, 0, 1280, 800)][0], old)

    def test_a_hidden_notice_of_the_input_lock_is_replaced(self):
        self.ui.set_notice(True)
        self.states[1] = self.state(viewable=False)
        self.assertEqual(self.ui.repair(), {'input'})
        self.assertIs(self.ui.notice, self.windows[1])

    def test_scaled_screens_count_device_pixels(self):
        self.ui.set_lock('x')
        self.windows[0].get_window.return_value.get_scale_factor.return_value = 2
        self.states[1] = self.state(area=(0, 0, 2560, 1600))
        self.assertEqual(self.ui.repair(), set())

    def test_without_an_x_connection_nothing_is_checked(self):
        ui = session.ClassroomUI(self.gtk, self.gdk)
        ui.set_lock('x')
        self.assertEqual(ui.repair(), set())


class ScreensaverGrabTest(unittest.TestCase):
    """C17-008: Ein aktiver Bildschirmschoner hält Tastatur und Zeiger; der Grab beendet ihn einmal und versucht es erneut."""

    def setUp(self):
        self.gtk, self.gdk = MagicMock(), MagicMock()
        self.windows = []
        self.gtk.Window.side_effect = lambda **kw: self.windows.append(MagicMock()) or self.windows[-1]
        self.gdk.GrabStatus.SUCCESS, self.gdk.GrabStatus.ALREADY_GRABBED = 'SUCCESS', 'ALREADY_GRABBED'
        self.commands, self.slept = [], []
        self.ui = session.ClassroomUI(self.gtk, self.gdk, run=lambda argv, **kw: self.commands.append((argv, kw)),
                                      which=lambda name: '/usr/bin/' + name, sleep=self.slept.append)
        self.ui.set_notice(True)
        self.seat = self.gdk.Display.get_default.return_value.get_default_seat.return_value
        self.windows[-1].get_window.return_value.get_display.return_value.get_default_seat.return_value = self.seat

    def test_a_held_grab_is_retried_after_the_screensaver_was_ended(self):
        self.seat.grab.side_effect = ['ALREADY_GRABBED', 'SUCCESS']
        with patch.object(session, 'log', lambda text: None):
            self.assertTrue(self.ui.grab('input'))
        self.assertEqual(self.seat.grab.call_count, 2)
        argv, kw = self.commands[0]
        self.assertEqual(argv, ['/usr/bin/xfce4-screensaver-command', '--deactivate'])
        self.assertIs(kw['shell'], False)
        self.assertEqual(self.slept, [0.3])
        self.assertIsNone(self.ui.grab_reason)

    def test_a_grab_that_stays_held_is_reported_with_its_reason(self):
        self.seat.grab.return_value = 'ALREADY_GRABBED'
        with patch.object(session, 'log', lambda text: None):
            self.assertFalse(self.ui.grab('input'))
        self.assertEqual((self.seat.grab.call_count, self.ui.grab_reason), (2, 'held'))

    def test_without_the_screensaver_tool_there_is_no_second_try(self):
        self.ui.which = lambda name: None
        self.seat.grab.return_value = 'ALREADY_GRABBED'
        with patch.object(session, 'log', lambda text: None):
            self.assertFalse(self.ui.grab('input'))
        self.assertEqual((self.seat.grab.call_count, self.commands, self.ui.grab_reason), (1, [], 'held'))

    def test_a_failing_tool_does_not_break_the_grab(self):
        def broken(argv, **kw):
            raise OSError('weg')
        self.ui.run = broken
        self.seat.grab.return_value = 'ALREADY_GRABBED'
        with patch.object(session, 'log', lambda text: None):
            self.assertFalse(self.ui.grab('input'))
        self.assertEqual(self.seat.grab.call_count, 1)

    def test_a_free_grab_does_not_touch_the_screensaver(self):
        self.seat.grab.return_value = 'SUCCESS'
        self.assertTrue(self.ui.grab('input'))
        self.assertEqual((self.seat.grab.call_count, self.commands), (1, []))


class SessionAgentPrivilegeTest(unittest.TestCase):
    def test_no_shell_and_no_privileged_calls_in_the_session_agent(self):
        source = (ROOT / 'client/schullinux-session-agent').read_text()
        for forbidden in ('shell=True', 'os.system', 'os.popen', 'sudo', 'pkexec', 'eval(', 'exec('):
            self.assertNotIn(forbidden, source)


class InstallerOptInTest(unittest.TestCase):
    """Unprivilegiert: Kopie des Installers mit umgebogenen Pfaden und Attrappen für alle Systembefehle."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ('bin', 'client', 'etc/systemd/system', 'var/lib', 'usr/local/libexec', 'usr/local/sbin'):
            (self.root / name).mkdir(parents=True)
        source = (ROOT / 'client/install-agent-client.sh').read_text()
        for old, new in (('[[ $EUID == 0 ]]', 'true'), ('/etc/', f'{self.root}/etc/'), ('/usr/local/', f'{self.root}/usr/local/'),
                         ('/var/lib/', f'{self.root}/var/lib/')):
            source = source.replace(old, new)
        (self.root / 'client/install.sh').write_text(source)
        for name in ('schullinux-agent', 'schullinux-helper', 'schullinux-session-agent', 'schullinux-unlock', 'schullinux-updater', 'server.crt'):
            (self.root / 'client' / name).write_text('x')
        shutil.copytree(ROOT / 'client/units', self.root / 'client/units')
        shutil.copytree(ROOT / 'deployment/trust', self.root / 'client/trust')
        # systemctl: BAD_START lässt den Dienst nie "active" werden; die Aufrufe landen in calls.log.
        stubs = {'python3': 'case "$3" in *sctpenc*) exit ${NO_SCTP:-0};; esac', 'openssl': '', 'id': '',
                 'systemctl': 'echo "$*" >>"' + str(self.root) + '/calls.log"\n[[ ! ${BAD_START:-0} == 1 || $1 != is-active ]]',
                 'sha256sum': 'if [[ -x /usr/bin/sha256sum ]]; then exec /usr/bin/sha256sum "$@"; fi\nexec /usr/bin/shasum -a 256 "$@"',
                 'sleep': '', 'systemd-run': '', 'loginctl': '', 'xdg-open': '', 'runuser': '', 'useradd': '',
                 # install ohne -o/-g: Eigentümer setzen darf nur root.
                 'install': 'a=(); while (($#)); do case $1 in -o|-g) shift 2;; *) a+=("$1"); shift;; esac; done\n'
                            'exec /usr/bin/install "${a[@]}"'}
        for name, body in stubs.items():
            (self.root / 'bin' / name).write_text('#!/bin/bash\n' + body + '\n')
            (self.root / 'bin' / name).chmod(0o755)
        self.file = self.root / 'etc/schullinux-remote-control'

    def install(self, value=None, **extra):
        env = {'PATH': f'{self.root}/bin:/usr/bin:/bin', **extra}
        if value is not None:
            env['FERNSTEUERUNG'] = value
        return subprocess.run(['bash', str(self.root / 'client/install.sh'), 'https://server:8443', str(self.root / 'client/server.crt')],
                              env=env, input='token\n', capture_output=True, text=True, timeout=60)

    def done(self, *args, **extra):
        result = self.install(*args, **extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_b2_missing_updater_inputs_stop_before_any_file_is_replaced(self):
        for key in (self.root / 'client/trust').glob('*.pub'):
            key.unlink()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'usr/local/libexec/schullinux-agent').exists(), 'der Agent wurde nicht angefasst')
        self.assertFalse((self.root / 'usr/local/libexec/schullinux-helper').exists(), 'der Root-Helfer wurde nicht angefasst')

    def test_b1_a_permanently_revoked_key_is_not_trusted_again_by_the_installer(self):
        tool = SourceFileLoader('slmc_updater_b1', str(ROOT / 'client/schullinux-updater')).load_module()
        keys = sorted((self.root / 'client/trust').glob('*.pub'))
        revoked_id = tool.key_id(keys[0].read_bytes())
        (self.root / 'bin' / 'openssl').write_text('#!/bin/bash\ncase "$1" in pkey) exec /usr/bin/openssl "$@";; esac\n')
        (self.root / 'etc/schullinux-update').mkdir(parents=True, exist_ok=True)
        (self.root / 'etc/schullinux-update/revoked').write_text(revoked_id + '\n')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'etc/schullinux-update/trust' / keys[0].name).exists())
        self.assertIn('widerrufen', result.stdout)

    def test_enable_keep_disable(self):
        self.done()
        self.assertFalse(self.file.exists())  # Standard: aus
        self.done('1')
        self.assertEqual((self.file.read_bytes(), self.file.stat().st_mode & 0o777), (b'', 0o644))
        self.done()
        self.assertTrue(self.file.exists())  # ohne Angabe unverändert
        self.assertIn('Pakete', self.done(NO_SCTP='1').stderr)  # nur Warnung
        self.done('0', NO_SCTP='1')
        self.assertFalse(self.file.exists())

    def test_enabling_needs_the_packages_and_a_valid_value(self):
        for value, extra in (('1', {'NO_SCTP': '1'}), ('ja', {}), ('2', {})):
            self.assertNotEqual(self.install(value, **extra).returncode, 0)
            self.assertFalse(self.file.exists())

    def test_disabling_happens_even_if_the_run_fails_later(self):
        self.done('1')
        (self.root / 'bin/openssl').write_text('#!/bin/bash\nexit 1\n')
        self.assertNotEqual(self.install('0').returncode, 0)
        self.assertFalse(self.file.exists())

    def test_a_planted_link_is_replaced_not_followed(self):
        target = self.root / 'fremd'
        target.write_text('bleibt')
        self.file.symlink_to(target)
        self.done('1')
        self.assertEqual((self.file.is_symlink(), target.read_text()), (False, 'bleibt'))


    def prepare_installed(self):
        """Ein bereits registrierter Client mit älteren Dateien."""
        state = self.root / 'var/lib/schullinux-agent'
        state.mkdir(parents=True)
        for name in ('agent.json', 'client.crt', 'client.key'):
            (state / name).write_text('alt-' + name)
        (self.root / 'usr/local/libexec/schullinux-agent').write_text('alt')
        (self.root / 'etc/systemd/system/schullinux-agent.service').write_text('alte Unit')
        return state

    def calls(self):
        log = self.root / 'calls.log'
        return log.read_text().splitlines() if log.exists() else []

    def test_update_keeps_registration_certificates_and_disabled_remote_control(self):
        state = self.prepare_installed()
        result = self.install()  # kein Token auf stdin nötig: nichts wird neu registriert
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({p.name: p.read_text() for p in state.iterdir()},
                         {'agent.json': 'alt-agent.json', 'client.crt': 'alt-client.crt', 'client.key': 'alt-client.key'})
        self.assertFalse(self.file.exists())  # deaktivierte Fernsteuerung wird nicht aktiviert
        libexec = self.root / 'usr/local/libexec'
        self.assertEqual((libexec / 'schullinux-agent').read_text(), 'x')
        self.assertEqual((libexec / 'schullinux-agent.bak').read_text(), 'alt')
        self.assertEqual((self.root / 'etc/systemd/system/schullinux-agent.service.bak').read_text(), 'alte Unit')
        unlock = self.root / 'usr/local/sbin/schullinux-unlock'
        self.assertEqual(unlock.stat().st_mode & 0o777, 0o750)

    def test_a_second_identical_run_keeps_the_backup_of_the_real_previous_version(self):
        self.prepare_installed()
        self.done()
        self.done()
        self.assertEqual((self.root / 'usr/local/libexec/schullinux-agent.bak').read_text(), 'alt')

    def test_failed_service_start_restores_the_previous_files_and_never_enables_remote_control(self):
        self.prepare_installed()
        result = self.install('1', BAD_START='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stelle die vorherigen', result.stderr)
        libexec = self.root / 'usr/local/libexec'
        self.assertEqual((libexec / 'schullinux-agent').read_text(), 'alt')
        self.assertEqual((self.root / 'etc/systemd/system/schullinux-agent.service').read_text(), 'alte Unit')
        for fresh in (libexec / 'schullinux-helper', self.root / 'usr/local/sbin/schullinux-unlock',
                      self.root / 'etc/systemd/system/schullinux-helper.socket'):
            self.assertFalse(fresh.exists(), fresh)
        self.assertFalse(self.file.exists())  # erst nach erfolgreichem Start
        self.assertEqual(self.calls()[-2:], ['daemon-reload', 'restart schullinux-agent.service'])
        self.assertEqual(self.install('1').returncode, 0)  # danach funktioniert ein neuer Versuch

    def test_failed_fresh_install_leaves_no_files_behind(self):
        result = self.install(BAD_START='1')
        self.assertNotEqual(result.returncode, 0)
        leftovers = [p for p in (self.root / 'usr/local').rglob('*') if p.is_file()]
        self.assertEqual(leftovers, [])

    def test_the_unlock_command_is_required_and_systemd_tools_are_checked(self):
        (self.root / 'client/schullinux-unlock').unlink()
        self.assertIn('Fehlt', self.install().stderr)
        (self.root / 'client/schullinux-unlock').write_text('x')
        (self.root / 'bin/systemd-run').unlink()
        env = {'PATH': f'{self.root}/bin:/usr/bin:/bin'}
        result = subprocess.run(['bash', str(self.root / 'client/install.sh'), 'https://server:8443', str(self.root / 'client/server.crt')],
                                env=env, input='token\n', capture_output=True, text=True, timeout=60)
        if not Path('/usr/bin/systemd-run').exists():  # auf Linux gäbe es das echte Werkzeug
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('systemd-run fehlt', result.stderr)


class AdaptationTest(unittest.TestCase):
    def run_loads(self, loads, state=(0, 0, 0), steps=4):
        for load in loads:
            state = session.ladder(state, load, steps)
        return state[0]

    def test_hysteresis(self):
        self.assertEqual(self.run_loads([81]), 0)
        self.assertEqual(self.run_loads([81, 81]), 1)
        self.assertEqual(self.run_loads([81, 60, 81, 80, 80]), 0)
        self.assertEqual(self.run_loads([81] * 20), 3)
        self.assertEqual(self.run_loads([49] * 5, (2, 0, 0)), 2)
        self.assertEqual(self.run_loads([49] * 6, (2, 0, 0)), 1)
        self.assertEqual(self.run_loads([49] * 5 + [50] + [49] * 5, (2, 0, 0)), 2)
        self.assertEqual(self.run_loads([1] * 100, (1, 0, 0)), 0)

    def test_cpu_load_from_proc_stat(self):
        import tempfile
        with tempfile.NamedTemporaryFile('w') as stat:
            stat.write('cpu  100 0 50 800 50 0 0 0 30 0\ncpu0 1 2 3 4\n')
            stat.flush()
            self.assertEqual(session.cpu_times(stat.name), (150, 1000))
        self.assertEqual(session.cpu_load((150, 1000), (240, 1100)), 90)
        self.assertIsNone(session.cpu_load((150, 1000), (150, 1000)))

    def test_timer_stays_registered_after_errors(self):
        streams = MagicMock()
        streams.adapt.side_effect = RuntimeError('x')
        times = iter([(0, 0), (90, 100)])
        with patch.object(session, 'cpu_times', lambda: next(times)), patch.object(session, 'log', lambda text: None):
            tick = session.sampler(streams)
            self.assertEqual([tick(), tick(), tick()], [True, True, True])
        streams.adapt.assert_called_once_with(90)


class SupervisorCase(unittest.TestCase):
    def test_main_starts_a_supervised_child(self):
        started = []
        with patch.object(session.pwd, 'getpwuid', lambda uid: types.SimpleNamespace(pw_name=session.STUDENT)), \
                patch.object(session.sys, 'argv', ['agent']), patch.object(session.faulthandler, 'enable'), \
                patch.object(session, 'supervise', lambda command: started.append(command) or 0):
            self.assertEqual(session.main(), 0)
        self.assertEqual((started[0][1], started[0][-1]), ('-I', '--child'))

    def run_with(self, codes):
        started = []

        class Child:
            def __init__(self, command):
                started.append(command)

            def wait(self):
                return codes[min(len(started), len(codes)) - 1]

        with patch.object(session.signal, 'signal'), patch.object(session, 'log', lambda text: None):
            result = session.supervise(['agent'], popen=Child, clock=lambda: 0, sleep=lambda s: None)
        return result, len(started)

    def test_restarts_after_a_crash_and_stops_after_a_clean_end(self):
        self.assertEqual(self.run_with([-9, -11, 0]), (0, 3))

    def test_no_restart_without_a_graphical_session(self):
        self.assertEqual(self.run_with([1, session.NO_DISPLAY]), (0, 2))

    def test_gives_up_after_repeated_crashes(self):
        self.assertEqual(self.run_with([1]), (1, session.RESTARTS + 1))


class SelfUpdateTest(unittest.TestCase):
    """C17-014: Wird die eigene Programmdatei durch ein Update ersetzt, startet der Sitzungsagent selbst mit dem neuen Stand neu,
    aber nie mitten in einer Sperre, Vorschau oder Fernsteuerung."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = self.dir / 'schullinux-session-agent'
        self.file.write_text('alt')

    def replace(self, text):
        # Wie der Updater: neue Datei schreiben und atomar austauschen (neuer Inode).
        new = self.dir / 'neu'
        new.write_text(text)
        os.replace(new, self.file)

    def test_an_unchanged_file_is_not_a_replacement(self):
        watch = session.SelfFile(self.file)
        self.assertFalse(watch.replaced())
        self.assertFalse(watch.replaced())

    def test_a_replaced_file_with_other_content_is_detected(self):
        watch = session.SelfFile(self.file)
        self.replace('neu')
        self.assertTrue(watch.replaced())

    def test_the_same_content_written_again_is_not_a_replacement(self):
        watch = session.SelfFile(self.file)
        self.replace('alt')
        self.assertFalse(watch.replaced())

    def test_a_missing_file_is_not_a_replacement(self):
        watch = session.SelfFile(self.file)
        self.file.unlink()
        self.assertFalse(watch.replaced())

    def streams(self, running=(), lock=None, inputs=None, classroom=True):
        room = types.SimpleNamespace(lock_until=lock, input_until=inputs) if classroom else None
        return types.SimpleNamespace(running=dict.fromkeys(running, 1), classroom=room)

    def test_idle_means_no_stream_and_no_lock(self):
        self.assertTrue(session.idle(self.streams()))
        self.assertTrue(session.idle(self.streams(classroom=False)))
        self.assertFalse(session.idle(self.streams(running=['a'])))
        self.assertFalse(session.idle(self.streams(lock=5.0)))
        self.assertFalse(session.idle(self.streams(inputs=5.0)))

    def check(self, replaced, streams):
        stopped = []
        watch = types.SimpleNamespace(replaced=lambda: replaced)
        with patch.object(session, 'log', lambda text: None):
            tick = session.restart_check(watch, streams, lambda: stopped.append(True))
            return tick(), stopped

    def test_an_idle_agent_restarts_after_the_file_was_replaced(self):
        result, stopped = self.check(True, self.streams())
        self.assertEqual((result, stopped), (True, [True]))

    def test_no_restart_while_a_lock_or_a_stream_is_active(self):
        for busy in (self.streams(lock=9.0), self.streams(inputs=9.0), self.streams(running=['s'])):
            self.assertEqual(self.check(True, busy), (True, []))

    def test_no_restart_while_nothing_was_replaced(self):
        self.assertEqual(self.check(False, self.streams()), (True, []))

    def test_a_replacement_during_a_lock_is_applied_after_the_lock(self):
        flags, stopped = [True, True], []
        watch = types.SimpleNamespace(replaced=lambda: flags[0])
        locked, free = self.streams(lock=9.0), self.streams()
        with patch.object(session, 'log', lambda text: None):
            tick = session.restart_check(watch, locked, lambda: stopped.append(1))
            tick()
            flags[0] = False  # die Datei ändert sich nicht weiter; der Wunsch bleibt gemerkt
            self.assertEqual(stopped, [])
            locked.classroom.lock_until = None
            tick()
        self.assertEqual(stopped, [1])

    def test_the_restart_code_restarts_without_counting_as_a_crash_loop(self):
        self.assertEqual(SupervisorCase.run_with(None, [session.RESTART, 0]), (0, 2))

    def test_repeated_restart_codes_stop_at_the_limit(self):
        self.assertEqual(SupervisorCase.run_with(None, [session.RESTART]), (1, session.RESTARTS + 1))

    def test_the_agent_stays_free_of_privileged_calls(self):
        source = (ROOT / 'client/schullinux-session-agent').read_text()
        for word in ('sudo', 'shell=True', 'os.system', 'exec('):
            self.assertNotIn(word, source)


if __name__ == '__main__':
    unittest.main()
