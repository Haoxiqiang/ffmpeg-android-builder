"""Only calibrate resource gates with independent, matching measurements."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import run


class BaselineTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        mock = patch.object(run, 'STORE', Path(work.name))
        mock.start()
        self.addCleanup(mock.stop)
        for index in range(3):
            self.record(str(index), index)

    def record(self, name, growth, device='A', status='PASS', reused=False):
        src = run.archive(name)
        snapshot = dict(device={'id': device}, native=[dict(profile='default', androidApi=21)],
                        fixtures={}, files={'tools/verify/trends.py': 'hash'})
        run.save(src / 'manifests/device.jni-soak.json', snapshot)
        log = src / 'logs/device.jni-soak.log'
        log.parent.mkdir(exist_ok=True)
        log.write_text('log')
        metrics = {key: growth for key in run.trends.GROWTH}
        metrics['cancel_max_ms'] = 600
        row = dict(id='device.jni-soak', status=status, reused=reused, metrics=metrics,
                   fingerprint=run.fingerprint(snapshot), log_sha256=run.sha(log))
        run.save(src / 'results.json', dict(run_id=name, results=[row]))

    def test_review(self):
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(io.StringIO()):
            run.baseline(['0', '1', '2'])
        result = json.loads(text.getvalue())
        self.assertEqual(result['thresholds'], dict.fromkeys(run.trends.GROWTH, 2))
        self.assertEqual(result['identity']['device']['id'], 'A')

    def test_mismatched_or_unverified_measurements(self):
        for args in [dict(device='B'), dict(reused=True), dict(status='FAIL')]:
            self.record('2', 100, **args)
            with self.subTest(args=args), self.assertRaises(ValueError):
                run.baseline(['0', '1', '2'])

    def test_repeated_or_insufficient_measurements(self):
        for names in (['0', '1'], ['0', '1', '0']):
            with self.assertRaises(ValueError):
                run.baseline(names)
