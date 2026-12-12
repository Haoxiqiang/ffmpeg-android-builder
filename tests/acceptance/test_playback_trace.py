"""Check trace accounting without an Android device or optional Perfetto dependency."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import playback_trace as trace


class PlaybackTraceTests(unittest.TestCase):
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
