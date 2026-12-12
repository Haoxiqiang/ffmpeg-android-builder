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
        mock = patch.multiple(run, STORE=Path(work.name), BASELINES=Path(work.name) / 'baselines')
        mock.start()
        self.addCleanup(mock.stop)
        for index in range(3):
            self.record(str(index), index)

    def record(self, name, growth, device='A', status='PASS', reused=False):
        src = run.archive(name)
        snapshot = dict(device={'id': device}, native=[dict(profile='default', androidApi=21)],
                        fixtures={}, files={p: run.sha(run.ROOT / p) for p in ('tools/verify/trends.py', run.JNI_WORKLOAD)})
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
        run.save(src / 'results.json', dict(run_id=name, complete=True, results=[row]))

    def calibration(self):
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(io.StringIO()):
            run.baseline(['0', '1', '2'])
        return json.loads(text.getvalue())

    def test_review(self):
        result = self.calibration()
        self.assertEqual(result['thresholds'], dict.fromkeys(run.trends.GROWTH, 2))
        self.assertEqual(result['identity']['device']['id'], 'A')
        identity = result['identity']
        path = run.baseline_path(identity)
        self.assertEqual(run.reviewed_baseline(identity, required=False), (None, None))
        with self.assertRaisesRegex(run.Blocked, 'Missing reviewed'):
            run.reviewed_baseline(identity)
        run.save(path, result)
        self.assertEqual(run.reviewed_baseline(identity), (result, run.sha(path)))

    def test_corrupt_review(self):
        doc = self.calibration()
        identity = doc['identity']
        runs = doc['runs']
        for edits in (dict(thresholds=dict(doc['thresholds'], fds_growth=500)),
                      dict(identity=dict(identity, workload='other')), dict(schema=2),
                      dict(runs=runs[:2]), dict(runs=runs + [runs[0]]),
                      dict(runs=runs + [dict(runs[0], id='copied')])):
            run.save(run.baseline_path(identity), dict(doc, **edits))
            with self.subTest(edits=edits), self.assertRaises((ValueError, run.Blocked)):
                run.reviewed_baseline(identity)

    def test_incomplete_or_duplicated_evidence(self):
        path = run.archive('2') / 'results.json'
        doc = run.load(path)
        for edits in (dict(complete=False), dict(results=doc['results'] * 2)):
            run.save(path, dict(doc, **edits))
            with self.assertRaisesRegex(ValueError, 'Incomplete or ambiguous'):
                self.calibration()
        self.record('2', 1)
        with self.assertRaisesRegex(ValueError, 'Duplicate JNI'):
            self.calibration()

    def test_workload_changes_invalidate_old_runs(self):
        src = run.archive('0')
        path = src / 'manifests/device.jni-soak.json'
        snap = run.load(path)
        snap['files'][run.JNI_WORKLOAD] = 'old'
        run.save(path, snap)
        record = run.load(src / 'results.json')
        record['results'][0]['fingerprint'] = run.fingerprint(snap)
        run.save(src / 'results.json', record)
        with self.assertRaisesRegex(ValueError, 'rules changed'):
            self.calibration()

    def release(self, execute):
        def inputs(case, opts):
            snap = run.load(run.archive('0') / 'manifests/device.jni-soak.json')
            snap['files'].update(dict.fromkeys(run.APKS, 'apk'))
            return dict(snap, case=case, candidate='release', command=[case])

        local = run.STORE / 'local'
        with patch.multiple(run, inputs=inputs, execute=execute, LOCAL=local), \
                contextlib.redirect_stdout(io.StringIO()):
            code = run.run(dict(case=[], suite='release', profile='default'), force=True)
        folder, = local.iterdir()
        return code, run.load(folder / 'results.json')

    def test_release_blocks_before_first_device_action(self):
        def unexpected(*args):
            self.fail('Missing baseline must block candidate before execution')

        code, result = self.release(unexpected)
        self.assertEqual(code, 1)
        self.assertIn('Missing reviewed', result['results'][0]['reason'])
        self.assertTrue(all(row['status'] == 'BLOCKED' for row in result['results']))

    def test_release_detects_replaced_baseline(self):
        doc = self.calibration()
        path = run.baseline_path(doc['identity'])
        run.save(path, doc)
        digest = run.sha(path)

        def execute(case, *args):
            self.assertEqual(case, 'release.candidate')
            run.save(path, dict(doc, runs=doc['runs'][::-1]))
            return 'PASS', '', {}

        code, result = self.release(execute)
        self.assertEqual(code, 1)
        self.assertEqual(result['baseline_sha256'], digest)
        self.assertIn('baseline changed', result['results'][0]['reason'])

    def test_release_stops_before_playback_soak_on_growth(self):
        doc = self.calibration()
        run.save(run.baseline_path(doc['identity']), doc)
        invoked = []

        def execute(case, *args):
            invoked.append(case)
            return 'PASS', '', dict(doc['runs'][0]['metrics'], fds_growth=3)

        code, result = self.release(execute)
        self.assertEqual(code, 1)
        self.assertEqual(invoked[-1], 'device.jni-soak')
        self.assertEqual(result['results'][len(invoked)-1]['reason'], 'Resource growth: fds_growth')

    def test_release_matches_review(self):
        doc = self.calibration()
        path = run.baseline_path(doc['identity'])
        run.save(path, doc)
        code, result = self.release(lambda *args: ('PASS', '', dict(doc['runs'][0]['metrics'])))
        self.assertEqual(code, 0)
        self.assertTrue(all(r['baseline_sha256'] == run.sha(path) for r in result['results']))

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
