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
                        fixtures={}, files={'tools/verify/trends.py': run.sha(run.ROOT / 'tools/verify/trends.py')})
        run.save(src / 'manifests/device.jni-soak.json', snapshot)
        log = src / 'logs/device.jni-soak.log'
        log.parent.mkdir(exist_ok=True)
        samples = [dict(commands=i * 50, cancel_max_ms=600 if i else 0,
                        **dict.fromkeys(run.trends.RESOURCES, 100 + growth * max(0, (i - 6) // 5)))
                   for i in range(21)]
        run.save(src / 'metrics/jni.json', samples)
        counts = dict(jni_commands=1000, jni_cancel_running=100, jni_cancel_queued=100,
                      jni_cancel_released=100, jni_samples=21)
        log.write_text(''.join('INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(s) + '\n'
                               for s in samples)
                       + ''.join(f'INSTRUMENTATION_RESULT: {k}={v}\n' for k, v in counts.items())
                       + 'INSTRUMENTATION_RESULT: summary=PASS\n')
        metrics = dict(counts, **run.trends.summarize(samples))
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

    def test_recompute_growth_from_raw_log(self):
        src = run.archive('2')
        path = src / 'results.json'
        data = run.load(path)
        data['results'][0]['metrics']['fds_growth'] = 999
        run.save(path, data)
        with self.assertRaisesRegex(ValueError, 'metrics differ'):
            run.baseline(['0', '1', '2'])
        self.record('2', 2)
        path = src / 'metrics/jni.json'
        samples = run.load(path)
        samples[0]['threads'] += 1
        run.save(path, samples)
        with self.assertRaisesRegex(ValueError, 'samples differ'):
            run.baseline(['0', '1', '2'])

    def test_reject_ambiguous_or_partial_runs(self):
        log = (run.archive('2') / 'logs/device.jni-soak.log').read_text()
        for text in (log.replace('jni_cancel_running=100', 'jni_cancel_running=99'),
                     log + 'INSTRUMENTATION_RESULT: jni_samples=21\n',
                     log.replace('summary=PASS', 'summary=FAIL')):
            with self.assertRaises(ValueError):
                run.jni_evidence(text)

    def test_repeated_or_insufficient_measurements(self):
        for names in (['0', '1'], ['0', '1', '0']):
            with self.assertRaises(ValueError):
                run.baseline(names)
