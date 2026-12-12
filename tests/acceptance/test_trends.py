import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
from trends import calibrate, regressions, summarize


def samples():
    return [dict(commands=50 * index, native_heap_bytes=10000, rss_kb=50,
                 fds=8, threads=4, cancel_max_ms=index) for index in range(21)]


class TrendTests(unittest.TestCase):
    def test_windows(self):
        rows = samples()
        for index, row in enumerate(rows):
            if index < 6:
                row['fds'] = 100
            else:
                window = (index - 6) // 5
                row['fds'] += (0, 4, 6)[window]
                row['threads'] += (0, 2, 2)[window]
                row['rss_kb'] += (4, 2, 1)[window]
        rows[18]['native_heap_bytes'] *= 10
        rows[3]['cancel_max_ms'] = 800
        self.assertEqual(summarize(rows), dict(native_heap_bytes_growth=0, rss_kb_growth=0,
                                               fds_growth=2, threads_growth=0, cancel_max_ms=800))

    def test_bad_evidence(self):
        rows = samples()
        for bad in [None, rows[:-1], rows + rows[:1], rows[::-1], [rows[0]] * 21]:
            with self.assertRaises(ValueError):
                summarize(bad)
        for key, bad in [('commands', 0.0), ('threads', True), ('rss_kb', 0), ('fds', '1'),
                         ('native_heap_bytes', -1), ('cancel_max_ms', 1)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize([dict(rows[0], **{key: bad})] + rows[1:])
        del rows[7]['rss_kb']
        with self.assertRaises(ValueError):
            summarize(rows)

    def test_strict_growth_above_baseline(self):
        flat = summarize(samples())
        noisy = dict(flat, fds_growth=1)
        limits = calibrate([flat, noisy, dict(flat, threads_growth=2)])
        self.assertEqual(regressions(dict(noisy, cancel_max_ms=5000), limits), [])
        self.assertEqual(regressions(dict(noisy, threads_growth=3, rss_kb_growth=1), limits),
                         ['rss_kb_growth', 'threads_growth'])
        with self.assertRaises(ValueError):
            calibrate([flat, noisy])
        with self.assertRaises(ValueError):
            calibrate([flat, noisy, {}])
        with self.assertRaises(ValueError):
            regressions(flat, {})
        with self.assertRaises(ValueError):
            regressions(flat, dict(limits, fds_growth=True))
