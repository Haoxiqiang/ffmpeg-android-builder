"""Inspect a partial run without promoting its status to PASS."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import progress
import run


class ProgressTests(unittest.TestCase):
    def test_live_jni_only_reports_complete_samples_and_windows(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            run.save(folder / 'plan.json', dict(profile='default'))
            log = folder / 'logs/device.jni-soak.log'
            log.parent.mkdir()
            (log.parent / 'device.playback-quick.log').write_text('playback')
            with self.assertRaisesRegex(ValueError, 'Missing JNI'):
                progress.inspect(folder, jni=True)
            lines = []
            for i in range(21):
                sample = dict(commands=i * 50, cancel_max_ms=i, **dict.fromkeys(run.trends.RESOURCES, 100 + i))
                lines.append('INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(sample)
                             + '\nINSTRUMENTATION_STATUS_CODE: 1\n')
            log.write_text(''.join(lines[:16]) + lines[16][:44])
            self.assertEqual(progress.inspect(folder)['case'], 'device.playback-quick')
            result = progress.inspect(folder, jni=True)
            self.assertEqual(result['status'], 'UNFINISHED')
            self.assertEqual(result['latest']['commands'], 750)
            self.assertEqual([w['fds'] for w in result['window_medians']], [108, 113])
            log.write_text(lines[0] + lines[2])
            with self.assertRaisesRegex(ValueError, 'sample at command'):
                progress.inspect(folder, jni=True)

    def test_jni_quick_rechecks_saved_evidence(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            run.save(folder / 'plan.json', dict(profile='default'))
            log = folder / 'logs/device.jni-quick.log'
            log.parent.mkdir()
            series = [dict(commands=i * 50, cancel_max_ms=i, **dict.fromkeys(run.trends.RESOURCES, 10))
                      for i in range(3)]
            counts = dict(jni_commands=100, jni_cancel_running=10, jni_cancel_queued=10,
                          jni_cancel_released=10, jni_samples=3)
            log.write_text(''.join('INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(s)
                                   + '\nINSTRUMENTATION_STATUS_CODE: 1\n' for s in series)
                           + ''.join(f'INSTRUMENTATION_RESULT: {k}={v}\n' for k, v in counts.items())
                           + 'INSTRUMENTATION_RESULT: summary=PASS\n')
            row = dict(id='device.jni-quick', status='PASS', log_sha256=run.sha(log),
                       metrics=dict(counts, cancel_max_ms=2))
            run.save(folder / 'results.json', dict(results=[row]))
            saved = folder / 'metrics/jni-quick.json'
            run.save(saved, series)
            self.assertEqual(progress.inspect(folder)['window_medians'], [])
            run.save(saved, series[:-1])
            with self.assertRaisesRegex(ValueError, 'differ from log'):
                progress.inspect(folder)
            log.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                progress.inspect(folder)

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
