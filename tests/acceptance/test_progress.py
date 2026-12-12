"""Inspect a partial run without promoting its status to PASS."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import progress
import run


class ProgressTests(unittest.TestCase):
    def test_reanalyze_is_read_only_and_selects_trace(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            run.save(folder / 'plan.json', dict(profile='default', renderer='cpu', trace_clip='720p30-rotate90'))
            log = folder / 'logs/device.playback-trace.log'
            log.parent.mkdir()
            log.write_text('trace')
            (log.parent / 'device.playback-quick.log').write_text('quick')
            raw = folder / 'metrics/playback.perfetto-trace'
            raw.parent.mkdir()
            raw.write_bytes(b'raw')
            row = dict(id='device.playback-trace', status='FAIL', log_sha256=run.sha(log),
                       metrics=dict(media3_rendered_frames=904, media3_dropped_frames=1))
            result = folder / 'results.json'
            run.save(result, dict(results=[row]))
            with self.assertRaisesRegex(ValueError, 'checksums'):
                progress.inspect(folder, reanalyze=True)
            row['trace_sha256'] = run.sha(raw)
            run.save(result, dict(results=[row]))
            digest = run.sha(result)
            with patch('playback_trace.read_events', return_value=[]), \
                    patch('playback_trace.summarize', return_value={'workGap_count': 20}) as analyze:
                report = progress.inspect(folder, reanalyze=True)
                analyze.assert_called_once_with([], 'cpu', 904, rotated=True, dropped=1)
                self.assertEqual(report['status'], 'FAIL')
                self.assertEqual(report['reanalysis']['workGap_count'], 20)
                self.assertEqual(run.sha(result), digest)
                raw.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'trace checksum'):
                    progress.inspect(folder, reanalyze=True)

    def test_interrupted_and_completed_log(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            run.save(folder / 'plan.json', dict(profile='default', renderer='gles'))
            case = 'device.playback-soak'
            log = folder / 'logs' / (case + '.log')
            log.parent.mkdir()
            log.write_text('INSTRUMENTATION_STATUS: media3_playback_ms=30001\n'
                           'INSTRUMENTATION_STATUS_CODE: 1\n'
                           'INSTRUMENTATION_STATUS: media3_playback_ms=60001\n')
            report = progress.inspect(folder)
            self.assertEqual(report['status'], 'UNFINISHED')
            self.assertEqual(report['latest'], dict(playback_ms=30001))
            run.save(folder / 'results.json', dict(results=[
                dict(id=case, status='FAIL', log_sha256=run.sha(log))]))
            self.assertEqual(progress.inspect(folder)['status'], 'FAIL')
            log.write_text('INSTRUMENTATION_RESULT: summary=PASS\n')
            with self.assertRaises(ValueError):
                progress.inspect(folder)

    def test_trace_checksum(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            run.save(folder / 'plan.json', dict(profile='default', renderer='cpu'))
            log = folder / 'logs/device.playback-trace.log'
            log.parent.mkdir()
            log.write_text('ok')
            raw = folder / 'metrics/playback.perfetto-trace'
            raw.parent.mkdir()
            raw.write_bytes(b'trace')
            run.save(folder / 'results.json', dict(results=[
                dict(id='device.playback-trace', status='PASS', log_sha256=run.sha(log),
                     trace_sha256=run.sha(raw))]))
            self.assertEqual(progress.inspect(folder)['status'], 'PASS')
            raw.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'trace checksum'):
                progress.inspect(folder)
