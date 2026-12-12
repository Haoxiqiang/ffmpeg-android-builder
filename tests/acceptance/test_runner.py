"""Exercise the real CLI, archive, reports and cache with disposable case inputs."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import run as runner


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        root = Path(tmp.name)
        self.versions = {}
        self.outcome = root / 'exit_code'
        self.outcome.write_text('0')
        self.store = root / 'archive'
        self.local = root / 'stats/verification'
        mocks = patch.multiple(runner, STORE=self.store, LOCAL=self.local, inputs=self.snapshot)
        mocks.start()
        self.addCleanup(mocks.stop)

    def snapshot(self, case, opts):
        if self.versions.get(case) == 'missing':
            raise runner.Blocked('Missing fixture')
        command = [sys.executable, '-c',
                   'import sys; print("ok"); sys.exit(int(open(sys.argv[1]).read()))',
                   str(self.outcome)]
        return dict(case=case, version=self.versions.get(case, 1), command=command)

    def invoke(self, *args, exit_code=0):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['run.py', *args]), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(runner.main(), exit_code, output.getvalue())
        folder, = self.local.glob('*')
        data = runner.load(folder / 'results.json')
        self.assertEqual(data, runner.load(runner.archive(data['run_id']) / 'results.json'))
        self.assertTrue((folder / 'report.md').is_file())
        self.assertTrue((folder / 'junit.xml').is_file())
        shutil.rmtree(self.local.parent)  # Simulate --clean-all between invocations.
        return data

    def test_resume_after_clean_and_selective_invalidation(self):
        a = self.invoke('run', '--suite', 'static')
        b = self.invoke('resume', '--run', a['run_id'])
        self.assertTrue(all(r['source_run'] == a['run_id'] for r in b['results']))
        self.versions['static.shell'] = 2
        c = self.invoke('run', '--suite', 'static')
        self.assertEqual({r['id']: r['reused'] for r in c['results']},
                         {'static.elf': True, 'static.shell': False})

    def test_plan_only_reports_cache_hits(self):
        self.invoke('run', '--case', 'static.elf')
        before = set(self.store.rglob('*'))
        output = io.StringIO()
        with patch.object(sys, 'argv', ['run.py', 'plan', '--suite', 'static']), redirect_stdout(output):
            self.assertEqual(runner.main(), 0)
        self.assertIn('REUSE static.elf', output.getvalue())
        self.assertIn('RUN static.shell', output.getvalue())
        self.assertFalse(self.local.exists())
        self.assertEqual(before, set(self.store.rglob('*')))

    def test_tampered_evidence(self):
        for file in ('logs/static.elf.log', 'manifests/static.elf.json', 'results.json'):
            with self.subTest(file=file):
                first = self.invoke('run', '--case', 'static.elf', '--force')
                (runner.archive(first['run_id']) / file).write_text('damaged')
                second = self.invoke('run', '--case', 'static.elf')
                self.assertFalse(second['results'][0]['reused'])

    def test_forced_failure_invalidates_prior_success(self):
        args = ('run', '--case', 'static.shell')
        self.invoke(*args)
        self.outcome.write_text('1')
        failed = self.invoke(*args, '--force', exit_code=1)
        self.assertEqual(failed['results'][0]['status'], 'FAIL')
        self.outcome.write_text('0')
        self.assertFalse(self.invoke(*args)['results'][0]['reused'])

    def test_missing_build_prerequisite(self):
        self.versions['build.sdk'] = 'missing'
        with patch.object(runner, 'execute') as execute:
            failed = self.invoke('run', '--suite', 'smoke', exit_code=1)
            execute.assert_not_called()
        self.assertEqual([r['status'] for r in failed['results']], ['BLOCKED', 'BLOCKED'])

    def daily_pass(self, case, command, log, deadline):
        if case != 'device.jni-quick':
            return 'PASS', '', {}
        samples = [dict(commands=i, cancel_max_ms=0, **dict.fromkeys(runner.trends.RESOURCES, 1))
                   for i in (0, 50, 100)]
        fields = dict(jni_commands=100, jni_cancel_running=10, jni_cancel_queued=10,
                      jni_cancel_released=10, jni_samples=3, summary='PASS')
        log.write_text(''.join('INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(s) + '\n'
                               for s in samples)
                       + ''.join(f'INSTRUMENTATION_RESULT: {k}={v}\n' for k, v in fields.items()))
        return 'PASS', '', runner.jni_evidence(log.read_text(), quick=True)[1]

    def test_daily_shares_deadline_and_reuses_only_identical_checks(self):
        with patch.object(runner, 'execute', side_effect=self.daily_pass) as execute:
            first = self.invoke('run', '--suite', 'daily')
            self.assertEqual([r['id'] for r in first['results']],
                             ['device.regression', 'device.playback-quick', 'device.jni-quick'])
            deadlines = {call.args[3] for call in execute.call_args_list}
            self.assertEqual(len(deadlines), 1)
            self.assertLessEqual(deadlines.pop() - runner.time.monotonic(), 600)
            again = self.invoke('run', '--suite', 'daily')
            self.assertTrue(all(r['reused'] for r in again['results']))
            self.assertEqual(execute.call_count, 3)
            samples = runner.load(runner.archive(again['run_id']) / 'metrics/jni-quick.json')
            self.assertEqual([s['commands'] for s in samples], [0, 50, 100])

    def test_short_cases_share_budget_even_when_selected_directly(self):
        for case in ('device.jni-quick', 'device.playback-matrix', 'device.ktx', 'device.surface-cpu', 'device.saf', 'device.saf-picker',
                     'device.regression', 'device.playback-quick', 'device.playback-trace', 'device.playback-soak'):
            with self.subTest(case=case), patch.object(runner, 'execute', return_value=(
                    'FAIL', 'fixture', {})) as execute:
                self.invoke('run', '--case', case, exit_code=1)
                self.assertEqual(execute.call_args.args[3] is None, case == 'device.playback-soak')

    def test_picker_cleanup_is_scoped_even_when_interrupted(self):
        with patch.object(subprocess, 'run') as adb:
            with self.assertRaises(runner.Blocked):
                with runner.picker_files('physical'):
                    self.fail('Unexpected physical picker')
            adb.assert_not_called()
            with self.assertRaises(KeyboardInterrupt):
                with runner.picker_files('emulator-5580') as name:
                    self.assertRegex(name, r'^ff-[0-9a-f]{12}$')
                    raise KeyboardInterrupt()
            path = '/sdcard/Download/' + name
            prefix = ['adb', '-s', 'emulator-5580']
            self.assertEqual([call.args[0] for call in adb.call_args_list], [
                prefix + ['shell', 'mkdir', path],
                prefix + ['push', 'android/app/src/androidTest/assets/video.mp4', path + '/input.mp4'],
                prefix + ['shell', 'rm', '-f', path + '/input.mp4', path + '/output.mp4'],
                prefix + ['shell', 'rmdir', path],
            ])

    def test_picker_does_not_clean_a_directory_it_cannot_create(self):
        with patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'adb')) as adb:
            with self.assertRaises(subprocess.CalledProcessError):
                with runner.picker_files('emulator-5580'):
                    self.fail('Directory creation failed')
            self.assertEqual(adb.call_count, 1)

    def test_timeout_cleanup_is_scoped_to_selected_target(self):
        command = [sys.executable, '-c', 'import time; time.sleep(30)']
        for case, package in [('device.ktx', 'consumer.ktx'),
                              ('device.jni-quick', 'com.haoxiqiang.ffmpegsample')]:
            with self.subTest(case=case), patch.dict(os.environ, ANDROID_SERIAL='emulator-5554'), \
                    patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(
                        1, 'adb')) as cleanup:
                with self.assertRaises(subprocess.TimeoutExpired):
                    runner.execute(case, command, Path('timeout.log'), runner.time.monotonic() + .1)
                self.assertEqual(cleanup.call_args.args[0],
                                 ['adb', '-s', 'emulator-5554', 'shell', 'am', 'force-stop', package])
                self.assertIn('Could not stop', Path('timeout.log').read_text())

    def test_daily_resume_after_disconnection(self):
        with patch.object(runner, 'execute', side_effect=self.daily_pass):
            self.versions['device.playback-quick'] = 'missing'
            partial = self.invoke('run', '--suite', 'daily', exit_code=1)
            self.assertEqual(partial['results'][1]['status'], 'BLOCKED')
            self.versions.clear()
            final = self.invoke('resume', '--run', partial['run_id'])
            self.assertEqual([r['reused'] for r in final['results']], [True, False, True])

    def test_daily_exhaustion_does_not_start_more_work(self):
        with patch.object(runner, 'DAILY_SECONDS', 0), patch.object(runner, 'execute') as execute:
            report = self.invoke('run', '--suite', 'daily', exit_code=1)
            execute.assert_not_called()
            self.assertTrue(all(r['status'] == 'BLOCKED' for r in report['results']))

    def test_calibration_is_one_fresh_bounded_jni_run(self):
        args = ('run', '--suite', 'jni-calibration')
        with patch.object(runner, 'execute', return_value=('PASS', '', {})) as execute:
            for _ in range(2):
                start = runner.time.monotonic()
                report = self.invoke(*args)
                row, = report['results']
                self.assertEqual(row['id'], 'device.jni-soak')
                self.assertFalse(row['reused'])
                self.assertAlmostEqual(execute.call_args.args[3] - start, 540, delta=5)
            self.assertEqual(execute.call_count, 2)
        with patch.object(runner, 'DAILY_SECONDS', 0), patch.object(runner, 'execute') as execute:
            report = self.invoke(*args, exit_code=1)
            execute.assert_not_called()
            self.assertEqual(report['results'][0]['status'], 'BLOCKED')

    def test_jni_controls_share_one_deadline_and_require_identical_apks(self):
        for suite in ('daily', 'release', 'jni-calibration'):
            self.assertTrue(runner.JNI_CONTROLS.isdisjoint(runner.expand(suite, 'default')))
        def snapshot(case, opts):
            return dict(self.snapshot(case, opts), files=dict.fromkeys(runner.APKS, 'same'))
        with patch.object(runner, 'inputs', snapshot), patch.object(
                runner, 'execute', return_value=('PASS', '', {})) as execute:
            for attempt in range(2):
                start = runner.time.monotonic()
                report = self.invoke('run', '--suite', 'jni-controls')
                self.assertEqual({r['id'] for r in report['results']}, runner.JNI_CONTROLS)
                self.assertFalse(any(r['reused'] for r in report['results']))
                deadline, = {call.args[3] for call in execute.call_args_list[-3:]}
                self.assertAlmostEqual(deadline - start, 540, delta=5)
            self.assertEqual(execute.call_count, 6)
        def changed(case, opts):
            return dict(self.snapshot(case, opts), files=dict.fromkeys(runner.APKS, case))
        with patch.object(runner, 'inputs', changed), patch.object(
                runner, 'execute', return_value=('PASS', '', {})):
            report = self.invoke('run', '--suite', 'jni-controls', exit_code=1)
            self.assertIn('APK changed', report['results'][1]['reason'])

    def test_continuity_is_a_separate_fresh_diagnostic(self):
        self.assertNotIn('device.jni-continuity', runner.expand('release', 'default'))
        self.assertNotIn('device.jni-continuity', runner.expand('daily', 'default'))
        with patch.object(runner, 'execute', return_value=('PASS', '', {})) as execute:
            for selector in (('--suite', 'jni-continuity'), ('--case', 'device.jni-continuity')):
                start = runner.time.monotonic()
                report = self.invoke('run', *selector)
                row, = report['results']
                self.assertEqual(row['id'], 'device.jni-continuity')
                self.assertFalse(row['reused'])
                self.assertAlmostEqual(execute.call_args.args[3] - start, 540, delta=5)
            self.assertEqual(execute.call_count, 2)

    def test_benchmark_and_soak_always_execute(self):
        args = ('run', '--case', 'device.benchmark', '--case', 'device.jni-soak',
                '--case', 'device.playback-soak', '--case', 'device.playback-trace')
        with patch.object(runner, 'execute', return_value=('PASS', '', {})) as execute:
            self.invoke(*args)
            repeat = self.invoke(*args)
            self.assertEqual(execute.call_count, 8)
            self.assertFalse(any(r['reused'] for r in repeat['results']))

    def test_resume_interrupted_run(self):
        with patch.object(runner, 'execute', side_effect=[('PASS', '', {}), KeyboardInterrupt()]):
            partial = self.invoke('run', '--suite', 'static', exit_code=1)
        self.assertFalse(partial['complete'])
        self.assertEqual(partial['results'][1]['status'], 'INTERRUPTED')
        final = self.invoke('resume', '--run', partial['run_id'])
        self.assertTrue(final['complete'])
        self.assertEqual([r['reused'] for r in final['results']], [True, False])

    def test_timeout_and_missing_device_summary_fail(self):
        with patch.object(runner, 'execute', side_effect=subprocess.TimeoutExpired('dummy', 2)):
            failed = self.invoke('run', '--case', 'static.shell', exit_code=1)
            self.assertEqual(failed['results'][0]['status'], 'FAIL')
        failed = self.invoke('run', '--case', 'device.regression', exit_code=1)
        self.assertEqual(failed['results'][0]['status'], 'FAIL')


if __name__ == '__main__':
    unittest.main()
