"""Check trace accounting without an Android device or optional Perfetto dependency."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import playback_trace as trace


class PlaybackTraceTests(unittest.TestCase):
    def test_work_thread_selected_inside_measurement_window(self):
        events = [(1, 2, 'B|10|ffmpeg.postRGBA'), (2, 2, 'E'),
                  (3, 1, 'B|10|ffmpeg.playbackWindow'), (4, 2, 'B|10|doSomeWork'),
                  (5, 3, 'B|10|doSomeWork'), (6, 3, 'B|10|ffmpeg.postRGBA'),
                  (7, 3, 'E'), (8, 3, 'E'), (9, 2, 'E'), (10, 1, 'E')]
        def work(items):
            return [s for s in trace.slices(items, {10}) if s[1] == 'doSomeWork']
        self.assertEqual(work(events), [(10, 'doSomeWork', 5, 8)])
        mixed = events + [(5, 2, 'B|10|ffmpeg.presentGLES'), (6, 2, 'E')]
        self.assertEqual(work(mixed), [])

    def test_work_gaps_with_and_without_intervening_calls(self):
        spans = self.spans() + [(10, 'doSomeWork', 100, 21000100),
                                (10, 'doSomeWork', 24000100, 27000100),
                                (10, 'doSomeWork', 37000100, 40000100),
                                (10, 'drop:0:1', 20000101, 20000102),
                                (10, 'drop:0:1', 38000100, 38000101),
                                (10, 'drop:0:1', 41000100, 41000101)]
        result = trace.summarize(spans, 'cpu', 20, dropped=3)
        self.assertEqual(result['workGap_count'], 2)
        self.assertEqual(result['workGap_max_ms'], 10)
        same, later, missing = result['drop_events']
        self.assertEqual(same['work_gap_total_ms'], 0)
        self.assertEqual(later['work_gap_max_ms'], 10)
        self.assertEqual(later['work_gap_total_ms'], 13)
        self.assertNotIn('work_gap_max_ms', missing)
        with self.assertRaisesRegex(ValueError, 'Overlapping playback'):
            trace.summarize(spans + [(10, 'doSomeWork', 200, 300)], 'cpu', 20)

    def test_drop_updates_use_last_completed_presentation(self):
        sections = [('drop:0:1', 1, 2), ('postRGBA', 3, 10), ('lockWindow', 4, 9),
                    ('drop:2:3', 11, 12), ('drop:0:1', 14, 15),
                    ('postRGBA', 16, 18), ('drop:0:1', 19, 20), ('waitForBuffer', 5, 14)]
        rows = trace.drop_events([(name, a * 10**6, b * 10**6) for name, a, b in sections],
                                 'postRGBA', 10**6, 8)
        self.assertEqual(len(rows), 4)
        self.assertIsNone(rows[0]['post_ms'])
        self.assertIsNone(rows[0]['gap_ms'])
        self.assertEqual(rows[1], dict(at_ms=10, inputs=2, decoder=3, post_ms=7, lock_ms=5,
                                      gap_ms=1, output_wait_ms=6))
        self.assertIsNone(rows[2]['output_wait_ms'])
        self.assertEqual(rows[2]['gap_ms'], 4)
        self.assertIsNone(rows[3]['lock_ms'])

    def test_drop_markers_match_media3_and_window(self):
        spans = self.spans('gles') + [(11, 'drop:1:2', 101, 102), (10, 'drop:0:1', 99, 101)]
        self.assertEqual(trace.summarize(spans, 'gles', 20, dropped=0)['drop_events'], [])
        with self.assertRaisesRegex(ValueError, 'disagree'):
            trace.summarize(spans, 'gles', 20, dropped=1)
        for marker in ('drop:-1:0', 'drop:1', 'drop:0:1:2'):
            with self.assertRaisesRegex(ValueError, 'Invalid drop'):
                trace.summarize(spans + [(10, marker, 200, 201)], 'gles', 20, dropped=0)
        rows = trace.summarize(spans + [(10, 'drop:0:2', 21000100, 21000101)],
                               'gles', 20, dropped=2)['drop_events']
        self.assertEqual(rows[0]['post_ms'], 20)
        self.assertIsNone(rows[0]['lock_ms'])

    def spans(self, renderer='cpu'):
        spans = [(10, trace.WINDOW, 100, 30_000_000_100)]
        window = ('lockWindow', 'copyRGBA', 'unlockAndPost') if renderer == 'cpu' else ()
        for name in (*trace.COMMON, *trace.STAGES[renderer], *window):
            spans.extend((10, name, 100, 100 + i * 1000000) for i in range(1, 21))
        return spans

    def test_window_sections_match_clip_and_renderer(self):
        rotated = [(pid, 'rotateRGBA' if name == 'copyRGBA' else name, start, end)
                   for pid, name, start, end in self.spans()]
        self.assertEqual(trace.summarize(rotated, 'cpu', 20, rotated=True)['rotateRGBA_count'], 20)
        with self.assertRaises(ValueError):
            trace.summarize(rotated, 'cpu', 20)
        with self.assertRaises(ValueError):
            trace.summarize(self.spans(), 'cpu', 20, rotated=True)
        with self.assertRaises(ValueError):
            trace.summarize(rotated[:-3], 'cpu', 20, rotated=True)
        with self.assertRaises(ValueError):
            trace.summarize(self.spans('gles') + rotated[-1:], 'gles', 20)

    def test_nearest_rank_and_window(self):
        for renderer in ('cpu', 'gles'):
            spans = self.spans(renderer)
            spans.extend([(11, 'send', 100, 200), (10, 'send', 99, 101),
                          (10, 'send', 102, 30_000_000_101)])
            result = trace.summarize(spans, renderer, 20)
            self.assertEqual(result['send_count'], 20)
            self.assertEqual(result['send_p50_ms'], 10)
            self.assertEqual(result['send_p95_ms'], 19)
            self.assertEqual(result['waitForBuffer_count'], 0)
            self.assertIsNone(result['waitForBuffer_p95_ms'])

    def test_per_thread_nesting_and_teardown(self):
        events = [(1, 7, 'B|10|ffmpeg.send'), (2, 8, 'B|10|ffmpeg.receive'),
                  (3, 7, 'B|10|nested'), (4, 7, 'E|10'), (5, 7, 'E|10'),
                  (6, 8, 'E'), (7, 7, 'B|10|ffmpeg.waitForBuffer')]
        self.assertEqual(trace.slices(reversed(events), {10}),
                         [(10, 'send', 1, 5), (10, 'receive', 2, 6)])
        with self.assertRaises(ValueError):
            trace.slices(events + [(8, 1, 'B|10|ffmpeg.playbackWindow')], {10})

    def test_reject_invalid_recordings(self):
        valid = self.spans()
        for spans in [valid[1:], valid + [valid[0]], [(10, trace.WINDOW, 0, 1)] + valid[1:],
                      valid + [(10, 'copyI420', 100, 200)],
                      [s for s in valid if s[1] != 'decodeAAC']]:
            with self.assertRaises(ValueError):
                trace.summarize(spans, 'cpu', 20)
        with self.assertRaises(ValueError):
            trace.summarize(valid, 'cpu', 30)
