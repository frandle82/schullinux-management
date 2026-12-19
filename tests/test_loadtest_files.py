#!/usr/bin/env python3
"""Selbsttests des Lastwerkzeugs tools/loadtest_files.py (reine Hilfsfunktionen und Attrappe; kein Server, kein Netz, schnell)."""
import sys, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import loadtest_files as lf


class FakeControl:
    def __init__(self, cancel_after=None):
        self.started, self.finished, self.lock, self.cancel_after = [], [], threading.Lock(), cancel_after

    def cancelled(self):
        with self.lock:
            return self.cancel_after is not None and len(self.finished) >= self.cancel_after

    def start_item(self, seq):
        with self.lock:
            self.started.append(seq)

    def finish_item(self, seq, state, bytes_done=0, size=None, sha256=None, verification="", **kw):
        with self.lock:
            self.finished.append((seq, state, bytes_done, verification))


class Helpers(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        values = list(range(1, 101))
        self.assertEqual(lf.percentile(values, 50), 50)
        self.assertEqual(lf.percentile(values, 95), 95)
        self.assertEqual(lf.percentile([3, 1, 2], 100), 3)
        self.assertEqual(lf.percentile([7], 95), 7)
        self.assertIsNone(lf.percentile([], 50))

    def test_batches_respect_server_limit(self):
        parts = lf.batches(list(range(1, 201)))
        self.assertEqual([len(p) for p in parts], [100, 100])
        self.assertEqual(lf.batches([1, 2, 3]), [[1, 2, 3]])

    def test_content_range(self):
        self.assertEqual(lf.content_range(0, 8 * lf.MIB, 24 * lf.MIB), f"bytes 0-{8 * lf.MIB - 1}/{24 * lf.MIB}")
        self.assertEqual(lf.content_range(5, 1, 6), "bytes 5-5/6")

    def test_sim_seconds(self):
        self.assertAlmostEqual(lf.sim_seconds(50 * lf.MIB, 50, 0.25), 1.25)
        self.assertEqual(lf.sim_seconds(10 * lf.MIB, 0, 0.5), 0.5)

    def test_summarize_cpu_mean_and_peak(self):
        samples = [(0, 0.0, 50, 10, 20, 0.0), (1, 0.5, 52, 12, 25, 0.1), (2, 2.5, 60, 11, 30, 0.4), (3, 3.0, 55, 11, 28, 0.2)]
        out = lf.summarize(samples, 0, 3)
        self.assertEqual(out["CPU_Mittel_Prozent"], 100.0)
        self.assertEqual(out["CPU_Spitze_Prozent"], 200.0)
        self.assertEqual((out["RSS_Spitze_MB"], out["Threads_Spitze"], out["Dateideskriptoren_Spitze"], out["WAL_Spitze_MB"]), (60, 12, 30, 0.4))
        self.assertEqual(lf.summarize(samples, 10, 20), {"Proben": 0})

    def test_delivery_stats(self):
        rounds = [{"per_device": [0.1, 0.2, 0.3, 0.4], "last": 0.4, "http": [0.01], "missing": 0}, {"per_device": [0.5], "last": 0.5, "http": [0.02], "missing": 2}]
        out = lf.delivery_stats(rounds)
        self.assertEqual((out["Runden"], out["nicht_zugestellt"], out["Zustellung_je_Gerät_s_max"]), (2, 2, 0.5))
        self.assertEqual(out["Zustellung_letztes_Gerät_s_p95"], 0.5)

    def test_raise_nofile_never_lowers(self):
        soft, _ = lf.raise_nofile(64)
        self.assertGreaterEqual(soft, 64)


class Dummy(unittest.TestCase):
    def test_distribute_dummy_reports_simulated_ok_for_all_items(self):
        sleeps = []
        distribute, _ = lf.make_executors(50, 0.25, 2, sleep=sleeps.append)
        ctl = FakeControl()
        items = [{"seq": i, "size": 10 * lf.MIB} for i in range(1, 9)]
        distribute({}, items, ctl)
        self.assertEqual(sorted(s for s, *_ in ctl.finished), list(range(1, 9)))
        self.assertTrue(all(state == "ok" and bytes_done == 10 * lf.MIB and check == "SIMULIERT" for _, state, bytes_done, check in ctl.finished))
        self.assertTrue(all(abs(x - 0.45) < 1e-9 for x in sleeps))

    def test_collect_dummy_uses_configured_bytes(self):
        _, collect = lf.make_executors(100, 0, 3, sleep=lambda x: None)
        ctl = FakeControl()
        collect({}, [{"seq": 1}, {"seq": 2}], ctl)
        self.assertEqual({b for _, _, b, _ in ctl.finished}, {3 * lf.MIB})

    def test_cancellation_leaves_items_pending(self):
        distribute, _ = lf.make_executors(50, 0, 2, workers=1, sleep=lambda x: None)
        ctl = FakeControl(cancel_after=2)
        distribute({}, [{"seq": i, "size": lf.MIB} for i in range(1, 7)], ctl)
        self.assertEqual(len(ctl.finished), 2)
        self.assertEqual(len(ctl.started), 2)


if __name__ == "__main__":
    unittest.main()
