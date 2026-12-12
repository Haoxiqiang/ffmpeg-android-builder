"""Inspect a partial run without promoting its status to PASS."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import progress
import run


class ProgressTests(unittest.TestCase):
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
