"""Replay device output through the host-side gate, without an emulator."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import run
import progress


class InstrumentationTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(run.ROOT)
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)
        (self.directory / 'logs').mkdir()

    def replay(self, case, fields, status='', renderer='cpu'):
        result = dict(summary='PASS', **fields)
        lines = ''.join(f'INSTRUMENTATION_RESULT: {key}={value}\n' for key, value in result.items())
        log = self.directory / 'logs' / (case + '.log')
        command = [sys.executable, '-c', f'print({status + lines!r})']
        if case == 'regression':
            command += ['regression', renderer]
        return run.execute('device.' + case, command, log)

    def test_jni_controls_verify_each_workload_and_replay_together(self):
        rows = []
        for name in ('jni-commands', 'jni-cancel', 'jni-sampling'):
            step = 50 if name == 'jni-commands' else 0
            pairs = 100 if name == 'jni-cancel' else 0
            fields = dict(jni_control=name, jni_commands=20 * step, jni_cancel_running=pairs,
                          jni_cancel_queued=pairs, jni_cancel_released=pairs, jni_samples=21)
            samples = [dict(batch=i, commands=i * step, cancel_max_ms=i if pairs else 0,
                            **dict.fromkeys(run.trends.RESOURCES, 100 + i)) for i in range(21)]
            if name == 'jni-sampling':
                for sample in samples[12:]:
                    sample['native_heap_bytes'] -= 40
            text = ''.join('INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(sample)
                           + '\nINSTRUMENTATION_STATUS_CODE: 1\n' for sample in samples)
            verdict, reason, metrics = self.replay(name, fields, text)
            self.assertEqual(verdict, 'PASS', reason)
            self.assertEqual(metrics['native_heap_bytes_window_3'], 78 if name == 'jni-sampling' else 118)
            case = 'device.' + name
            log = self.directory / 'logs' / (case + '.log')
            (log.parent / (name + '.log')).rename(log)
            snap = dict(case=case, device='same', files=dict.fromkeys(run.APKS, 'digest'))
            run.save(self.directory / 'manifests' / (case + '.json'), snap)
            rows.append(dict(id=case, status=verdict, metrics=metrics, log_sha256=run.sha(log),
                             fingerprint=run.fingerprint(snap)))
            for invalid in (text.rsplit('INSTRUMENTATION_STATUS_CODE:', 1)[0],
                            text.replace('STATUS_CODE: 1', 'STATUS_CODE: 2', 1),
                            text.replace('"batch": 3', '"batch": 2'),
                            text.replace('"commands": 0', '"commands": 1', 1),
                            text.replace('"cancel_max_ms": 0', '"cancel_max_ms": 2', 1)):
                with self.assertRaises(ValueError):
                    run.jni_evidence(invalid + log.read_text()[len(text):], control=case)
            for key in ('jni_control', 'jni_cancel_released', 'jni_commands'):
                with self.assertRaises(ValueError):
                    run.jni_evidence(log.read_text() + f'INSTRUMENTATION_RESULT: {key}=0\n', control=case)
        run.save(self.directory / 'plan.json', dict(profile='default'))
        run.save(self.directory / 'results.json', dict(results=rows))
        (self.directory / 'logs/device.jni-quick.log').touch()
        controls = progress.inspect(self.directory, jni=True)['controls']
        self.assertEqual(set(controls), run.JNI_CONTROLS)
        self.assertEqual(controls['device.jni-cancel']['target_commands'], 0)
        self.assertEqual(controls['device.jni-sampling']['window_medians'][2]['through_batch'], 20)
        self.assertEqual(controls['device.jni-sampling']['median_heap_delta_bytes_per_batch'], 1)
        self.assertEqual(controls['device.jni-sampling']['heap_window_delta_bytes'], -30)
        self.assertEqual(controls['device.jni-commands']['heap_window_delta_bytes'], 10)
        manifest = self.directory / 'manifests/device.jni-sampling.json'
        run.save(manifest, dict(snap, device='different'))
        with self.assertRaisesRegex(ValueError, 'manifest mismatch'):
            progress.inspect(self.directory, jni=True)
        run.save(manifest, snap)
        run.save(self.directory / 'metrics/jni-cancel.json', [])
        with self.assertRaisesRegex(ValueError, 'differ'):
            progress.inspect(self.directory, jni=True)

    def test_jni_continuity_requires_two_complete_phases_in_one_process(self):
        fields = {}
        status = []
        for phase in (1, 2):
            status.append(f'jni_phase={phase}:begin:123:{phase * 100}')
            for i in range(21):
                sample = dict(commands=i * 50, cancel_max_ms=i,
                              **dict.fromkeys(run.trends.RESOURCES, 100 - phase + i))
                status.append('jni_sample=' + json.dumps(sample))
            status.append(f'jni_phase={phase}:end:123:{phase * 100 + 90}')
            counts = dict(jni_commands=1000, jni_round=100, jni_cancel_running=100,
                          jni_cancel_queued=100, jni_cancel_released=100, jni_samples=21)
            fields.update({f'phase{phase}_{key}': value for key, value in counts.items()})
        text = ''.join(f'INSTRUMENTATION_STATUS: {s}\nINSTRUMENTATION_STATUS_CODE: 1\n' for s in status)
        verdict, reason, metrics = self.replay('jni-continuity', fields, text)
        self.assertEqual(verdict, 'PASS', reason)
        self.assertEqual(metrics['jni_commands'], 2000)
        self.assertEqual(metrics['phase2_native_heap_bytes_growth'], 5)
        self.assertEqual(metrics['native_heap_bytes_tail_delta'], -1)
        samples = run.load(self.directory / 'metrics/jni-continuity.json')
        self.assertEqual(len(samples), 42)
        self.assertEqual([s['commands'] for s in samples[20:22]], [1000, 0])

        case = 'device.jni-continuity'
        path = self.directory / 'logs' / (case + '.log')
        log = (self.directory / 'logs/jni-continuity.log').read_text()
        path.write_text(log)
        row = dict(id=case, log_sha256=run.sha(path), status='PASS', metrics=metrics)
        report = progress.jni_progress(self.directory, case, row)
        self.assertEqual(report['latest']['commands'], 2000)
        self.assertEqual(report['boundary_delta']['native_heap_bytes'], -21)
        self.assertEqual([s['through_commands'] for s in report['window_medians']],
                         [500, 750, 1000, 1250, 1500, 1750, 2000])
        self.assertEqual(report['window_medians'][3]['fds'], 101)
        for bad in (log.replace('2:begin:123', '2:begin:124'),
                    log.replace('2:begin:123:200', '2:begin:123:180'),
                    log.replace('1:end:', '2:end:'),
                    log.replace('phase2_jni_cancel_released=100', 'phase2_jni_cancel_released=99'),
                    log.replace('jni_sample=', 'missing=', 1),
                    log + 'INSTRUMENTATION_RESULT: phase1_jni_samples=21\n'):
            with self.assertRaises(ValueError):
                run.jni_evidence(bad, continuity=True)
        with self.assertRaises(ValueError):
            run.jni_evidence(log)

    def test_saf_api_gate(self):
        fields = dict(saf_checks=13, saf='PASS', saf_stall='PASS', saf_media_store='UNAVAILABLE_API_29')
        for api in (21, 26, 28, 29, 37):
            header = f'Testing Android API {api} (arm64-v8a)\n'
            for value in ('PASS', 'UNAVAILABLE_API_29'):
                fields['saf_media_store'] = value
                verdict, _, metrics = self.replay('saf', fields, header)
                if (api >= 29) == (value == 'PASS'):
                    self.assertEqual(verdict, 'PASS')
                    self.assertEqual(metrics['saf_media_store_checked'], int(api >= 29))
                else:
                    self.assertEqual(verdict, 'FAIL')
        fields['saf_media_store'] = 'PASS'
        for key in fields:
            partial = {k: v for k, v in fields.items() if k != key}
            self.assertEqual(self.replay('saf', partial, header)[0], 'FAIL')
        self.assertEqual(self.replay('saf', fields)[0], 'FAIL')

    def test_trace_requires_selected_file_and_clockwise_rotation(self):
        fields = dict(media3_rendered_frames=900, media3_dropped_frames=0, media3_keyframe_skips=0,
                      media3_player_cycles=2, media3_seek_count=4, media3_lifecycle_cycles=2,
                      media3_surface_cycles=2, media3_playback_ms=30000, media3_clock_p95_ms=30,
                      media3_trace_clip='720p30-rotate90.mp4', media3_rotation=270, summary='PASS')

        def check(**changes):
            lines = ''.join(f'INSTRUMENTATION_RESULT: {k}={v}\n' for k, v in dict(fields, **changes).items())
            command = [sys.executable, '-c', f'print({lines!r})', 'playback-quick', 'cpu', '720p30-rotate90']
            return run._execute('device.playback-trace', command, self.directory / 'logs/trace', None)[0]

        self.assertEqual(check(), 'PASS')
        self.assertEqual(check(media3_rotation=90), 'FAIL')
        self.assertEqual(check(media3_trace_clip='720p30.mp4'), 'FAIL')

    def test_pixel_gate(self):
        fields = dict(media3_final_pts_ms=19960, media3_clock_p95_ms=25, media3_renderer='gles',
                      media3_retained_bytes=0, media3_returned_bytes=2764800,
                      saf_checks=13, saf='PASS', saf_stall='PASS', saf_media_store='UNAVAILABLE_API_29')
        def check(api, **extra):
            header = f'Testing Android API {api} (arm64-v8a)\n'
            return self.replay('regression', dict(fields, **extra), header, 'gles')[0]

        self.assertEqual(check(23, gles_pixels='UNAVAILABLE_API_24'), 'PASS')
        self.assertEqual(check(24, gles_pixels='UNAVAILABLE_API_24'), 'FAIL')
        fields.update(gles_pixels='PASS', gles_pixel_frames=16, gles_pixel_checks=64)
        self.assertEqual(check(24), 'FAIL')
        fields['gles_pixel_max_error'] = 4
        self.assertEqual(check(24), 'PASS')
        self.assertEqual(check(24, media3_renderer='cpu'), 'FAIL')
        self.assertEqual(check(24, gles_pixel_max_error=5), 'FAIL')
        self.assertEqual(check(24, gles_pixel_checks=63), 'FAIL')

    def test_drift_and_eos(self):
        header = 'Testing Android API 37 (arm64-v8a)\n'
        metrics = dict(media3_final_pts_ms=19960, media3_clock_p95_ms=100,
                       media3_retained_bytes=0, media3_returned_bytes=7372928,
                       media3_renderer='cpu', cpu_pixels='PASS', cpu_pixel_max_error=0,
                       cpu_pixel_frames=16, cpu_pixel_checks=64,
                       saf='PASS', saf_stall='PASS', saf_media_store='PASS')
        self.assertEqual(self.replay('regression', metrics, header)[0], 'FAIL')
        metrics['saf_checks'] = 13
        self.assertEqual(self.replay('regression', metrics, header)[0], 'PASS')
        for key in ('media3_retained_bytes', 'media3_returned_bytes'):
            partial = {k: v for k, v in metrics.items() if k != key}
            self.assertEqual(self.replay('regression', partial, header)[0], 'FAIL')
        self.assertEqual(self.replay('regression', dict(metrics, media3_retained_bytes=1), header)[0], 'FAIL')
        self.assertEqual(self.replay('regression', dict(metrics, media3_returned_bytes=0), header)[0], 'FAIL')
        metrics['media3_clock_p95_ms'] = 101
        self.assertEqual(self.replay('regression', metrics, header)[0], 'FAIL')
        self.assertEqual(self.replay('regression', dict(metrics, media3_clock_p95_ms=25, media3_final_pts_ms=19959), header)[0], 'FAIL')

    def test_surface_control_requires_all_windows(self):
        fields = dict(surface_frames=120, surface_fence_growth=0,
                      **{f'surface_fences_{i}': 7 for i in (0, 40, 80, 120)})
        self.assertEqual(self.replay('surface-cpu', fields)[0], 'PASS')
        fields['surface_fence_growth'] = 40
        self.assertEqual(self.replay('surface-cpu', fields)[0], 'FAIL')
        fields['surface_fence_growth'] = 0
        del fields['surface_fences_40']
        self.assertEqual(self.replay('surface-cpu', fields)[0], 'FAIL')

    def test_quick_cannot_satisfy_soak(self):
        fields = dict(media3_clock_p95_ms=28, media3_player_cycles=2, media3_seek_count=4,
                      media3_lifecycle_cycles=2, media3_surface_cycles=2, media3_playback_ms=30000)
        self.assertEqual(self.replay('playback-quick', fields)[0], 'FAIL')
        fields.update(media3_rendered_frames=895, media3_dropped_frames=7, media3_keyframe_skips=0)
        verdict, _, metrics = self.replay('playback-quick', fields)
        self.assertEqual(verdict, 'PASS')
        self.assertEqual(metrics['media3_dropped_frames'], 7)
        self.assertEqual(self.replay('playback-soak', fields)[0], 'FAIL')
        for key, value in [('media3_rendered_frames', 0), ('media3_dropped_frames', -1),
                           ('media3_keyframe_skips', -1)]:
            self.assertEqual(self.replay('playback-quick', {**fields, key: value})[0], 'FAIL')

    def test_short_jni_is_not_soak(self):
        fields = dict(jni_commands=100, jni_cancel_running=10, jni_cancel_queued=10,
                      jni_cancel_released=10, jni_samples=3)
        status = self.jni_samples(100)
        self.assertEqual(self.replay('jni-quick', fields, status)[0], 'PASS')
        self.assertEqual(len(run.load(self.directory / 'metrics/jni-quick.json')), 3)
        self.assertEqual(self.replay('jni-soak', fields, status)[0], 'FAIL')
        for invalid in ('', status.replace('"commands": 50', '"commands": 0'),
                        status.replace('"fds": 101', '"fds": 0')):
            self.assertEqual(self.replay('jni-quick', fields, invalid)[0], 'FAIL')
        fields['jni_cancel_released'] = 9
        self.assertEqual(self.replay('jni-quick', fields, status)[0], 'FAIL')
        fields['jni_cancel_released'] = 10
        fields['jni_cancel_queued'] = 9
        self.assertEqual(self.replay('jni-quick', fields, status)[0], 'FAIL')

    def jni_samples(self, commands):
        status = ''
        for cmd in range(0, commands + 1, 50):
            sample = dict(commands=cmd, rss_kb=10000, fds=101, native_heap_bytes=20000,
                          threads=20, cancel_max_ms=100 if cmd else 0)
            status += 'INSTRUMENTATION_STATUS: jni_sample=' + json.dumps(sample) + '\n'
        return status

    def test_jni_requires_all_samples(self):
        fields = dict(jni_commands=1000, jni_samples=21, jni_cancel_running=100, jni_cancel_queued=100,
                      jni_cancel_released=100)
        status = self.jni_samples(1000)
        self.assertEqual(self.replay('jni-soak', fields)[0], 'FAIL')
        verdict, _, metrics = self.replay('jni-soak', fields, status)
        self.assertEqual(verdict, 'PASS')
        self.assertEqual(metrics['fds_growth'], 0)
        self.assertEqual(len(run.load(self.directory / 'metrics/jni.json')), 21)

    def test_benchmark_requires_raw_samples(self):
        fields = dict(remux_median_ms=3.2, aac_median_ms=10.1)
        self.assertEqual(self.replay('benchmark', fields)[0], 'FAIL')
        for task in ('remux', 'aac'):
            for suffix in ('cpu_ms', 'ns'):
                fields[f'{task}_samples_{suffix}'] = list(range(11))
        self.assertEqual(self.replay('benchmark', fields)[0], 'PASS')
