#!/usr/bin/env python3
"""Sitzungs-Agent: Grenzen, Vorrang, Qualitätsstufen. GStreamer ist eine Attrappe."""
import sys, types, unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
session = SourceFileLoader('slmc_session_unit', str(ROOT / 'client/schullinux-session-agent')).load_module()

OFFER = ('v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 H264/90000\r\n'
         'a=fmtp:96 packetization-mode=1;profile-level-id=42e01f\r\n')


class Element:
    def __init__(self, pipeline):
        self.pipeline, self.properties = pipeline, {}

    def set_property(self, name, value):
        assert not self.pipeline.stopped, 'Zugriff auf eine beendete Pipeline'
        self.properties[name] = value

    def get_property(self, name):
        if name == 'local-description':
            return types.SimpleNamespace(sdp=types.SimpleNamespace(as_text=lambda: 'v=0 antwort'))
        return self.properties.get(name, 'complete' if name == 'ice-gathering-state' else 'new')

    def connect(self, *args):
        pass

    def emit(self, *args):
        pass


class Pipeline:
    def __init__(self, description):
        self.description, self.stopped, self.elements = description, False, {}

    def get_by_name(self, name):
        return self.elements.setdefault(name, Element(self))

    def set_state(self, state):
        self.stopped = state == 'null'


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
        self.assertEqual(session.handle({'op': 'sync', 'sessions': ['v']}, self.streams),
                         {'ok': True, 'streams': ['v'], 'preview': True})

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


if __name__ == '__main__':
    unittest.main()
