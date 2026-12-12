"""Use synthetic builds and APKs to check device prerequisites without an SDK."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import cases


def write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


class ProbeTests(unittest.TestCase):
    def test_remaining_budget_bounds_adb_queries(self):
        with patch.object(cases.time, 'monotonic', return_value=100), \
                patch.object(cases.subprocess, 'check_output', return_value='fixture') as query:
            self.assertEqual(cases.probe('adb', 'devices', deadline=102.5), 'fixture')
            self.assertEqual(query.call_args.kwargs['timeout'], 2.5)
            with self.assertRaises(cases.Blocked):
                cases.probe('adb', 'devices', deadline=100)
            self.assertEqual(query.call_count, 1)


class DeviceCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        for mock in (patch.dict(os.environ), patch.object(cases, 'probe', self.probe)):
            mock.start()
            self.addCleanup(mock.stop)
        os.environ.pop('ANDROID_SERIAL', None)
        os.environ.pop('FFMPEG_RELEASE_SERIAL', None)
        self.abi = 'arm64-v8a'
        self.qemu = '0'
        self.cpu = '0-3'
        self.gpu = 'GLES: host'
        self.vulkan = '[ro.hardware.vulkan]: [ranchu]'
        self.getconf = True
        self.devices = ['emulator-5554']
        self.opts = dict(suite='regression', abi=['x86_64', 'arm64-v8a'], api=21,
                         profile='default', device_api=35, device_abi=None)
        for abi in self.opts['abi']:
            root = Path('output/android') / abi
            so = write(root / 'libffmpeg.so', abi.encode())
            manifest = dict(abi=abi, profile='default', androidApi=21, ndkVersion='29',
                            sha256=cases.sha(so), cacheKey='fixture', jniKey='jni')
            write(root / 'manifest.json', json.dumps(manifest).encode())
        for name in ['run.py', 'cases.py', 'device.sh']:
            write('tools/verify/' + name, b'script')
        self.assets = ['android/app/src/main/assets/video.mp4',
                       'android/app/src/androidTest/assets/audio.m4a']
        fixtures = {path: cases.sha(write(path, path.encode())) for path in self.assets}
        write('tests/acceptance/fixtures.json', json.dumps(fixtures).encode())
        thresholds = 'tests/acceptance/thresholds.json'
        write(thresholds, (cases.ROOT / thresholds).read_bytes())
        self.package()

    def package(self, edited_core=None, edited_asset=None, edited_code=None):
        for index, path in enumerate(cases.APKS):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with ZipFile(path, 'w') as apk:
                apk.writestr('classes.dex', b'edited' if edited_code == index else b'dex')
                asset = self.assets[index]
                apk.writestr('assets/' + Path(asset).name,
                             b'edited' if edited_asset == index else asset.encode())
                if index == 0:
                    for abi in self.opts['abi']:
                        apk.writestr(f'lib/{abi}/libffmpeg.so',
                                     b'edited' if edited_core == abi else abi.encode())
                        apk.writestr(f'lib/{abi}/libffmpeg_media3.so', b'bridge')

    def probe(self, *args, deadline=None):
        if args == ('adb', 'devices'):
            return 'List of devices attached\n' + ''.join(d + '\tdevice\n' for d in self.devices)
        if args == ('adb', 'shell', 'getprop'):
            return '\n'.join(['[ro.build.version.sdk]: [35]', '[ro.product.model]: [fixture]',
                              '[ro.build.fingerprint]: [system-build]',
                              self.vulkan, f'[ro.product.cpu.abi]: [{self.abi}]', f'[ro.kernel.qemu]: [{self.qemu}]'])
        if args == ('adb', 'shell', 'getconf', 'PAGE_SIZE'):
            if not self.getconf:
                raise cases.Blocked('No getconf')
            return '16384'
        if args == ('adb', 'shell', 'cat', '/proc/self/smaps'):
            return 'KernelPageSize:        4 kB'
        if args == ('adb', 'shell', 'cat', '/sys/devices/system/cpu/possible'):
            return self.cpu
        if args == ('adb', 'shell', 'dumpsys', 'SurfaceFlinger'):
            return self.gpu
        if args[:4] == ('adb', 'shell', 'pm', 'path'):
            return 'package:/system/' + args[4] + '.apk'
        if args[:3] == ('adb', 'shell', 'sha256sum'):
            return self.picker_hash + '  ' + args[3]
        self.fail(f'unexpected probe {args}')

    def snapshot(self, **changes):
        return cases.inputs('device.regression', dict(self.opts, **changes))

    def test_trace_clip_identity(self):
        name = '720p30-rotate90'
        opts = dict(self.opts, trace_clip=name)
        clip = dict(id=name, file=name + '.mp4', duration_ms=4000, rotation=90,
                    sha256=cases.hashlib.sha256(b'clip').hexdigest())
        write('tools/verify/playback_trace.py', b'trace')

        def snapshot(content=b'clip', **edits):
            self.package()
            with ZipFile(cases.APKS[1], 'a') as apk:
                apk.writestr('assets/manifest.json', json.dumps(dict(schema=1, clips=[dict(clip, **edits)])))
                apk.writestr('assets/' + clip['file'], content)
            return cases.inputs('device.playback-trace', opts)

        with self.assertRaisesRegex(cases.Blocked, 'clip mismatch'):
            snapshot(b'edited')
        with self.assertRaisesRegex(cases.Blocked, 'incorrect trace clip'):
            snapshot(rotation=0)
        with patch.dict(sys.modules, {'perfetto.protos.perfetto.trace.perfetto_trace_pb2': unittest.mock.Mock()}), \
                patch('importlib.metadata.version', return_value='test'):
            snap = snapshot()
        self.assertEqual(snap['trace_clip'], clip)
        self.assertEqual(snap['command'][-3:], ['playback-quick', 'cpu', name])
        self.assertIn('device.playback-trace', cases.FRESH)

    def test_private_workload_requires_matching_profile_flags(self):
        import profile_analysis
        write('tools/verify/profile_analysis.py', b'analysis')
        write('config/profiles.sh', (cases.ROOT / 'config/profiles.sh').read_bytes())
        path = Path('output/android') / self.abi / 'manifest.json'
        manifest = json.loads(path.read_text())
        plan = profile_analysis.plans(cases.ROOT)['player']
        manifest.update(profile=profile_analysis.MIN, profileFlags=plan['base'] + plan['flags'])
        path.write_text(json.dumps(manifest))
        opts = dict(self.opts, profile=profile_analysis.MIN, renderer='gles')
        snap = cases.inputs('device.profile-player', opts)
        self.assertEqual(snap['command'][-2:], ['profile-player', 'gles'])
        with self.assertRaises(cases.Blocked):
            cases.inputs('device.profile-remux-only', opts)

    def test_renderer_changes_playback_identity(self):
        self.assertEqual(self.snapshot(), self.snapshot(renderer='cpu'))
        for case in ('device.regression', 'device.playback-quick', 'device.playback-soak'):
            cpu = cases.inputs(case, self.opts)
            gl = cases.inputs(case, dict(self.opts, renderer='gles'))
            self.assertEqual(cpu['command'][-2:], [case.split('.')[1], 'cpu'])
            self.assertEqual(gl['command'][-2:], [case.split('.')[1], 'gles'])
            self.assertNotEqual(cpu, gl)

    def test_emulator_configuration(self):
        initial = self.snapshot()
        self.cpu = '0-1'
        self.assertNotEqual(initial, self.snapshot())
        self.cpu = '0-3'
        self.vulkan = ''
        self.assertNotEqual(initial, self.snapshot())
        self.vulkan = '[ro.hardware.vulkan]: [ranchu]'
        self.gpu = 'GLES: swiftshader'
        self.assertNotEqual(initial, self.snapshot())
        self.gpu = 'unavailable'
        with self.assertRaises(cases.Blocked):
            self.snapshot()

    def test_ktx_uses_independent_apk_and_fixture(self):
        apk = Path('tests/ktx-consumer/build/outputs/apk/debug/ktx-consumer-debug.apk')
        apk.parent.mkdir(parents=True)
        write('tests/ktx-consumer/device.sh', b'device')
        fixture = 'android/app/src/androidTest/assets/video.mp4'
        digest = cases.sha(write(fixture, b'video'))
        write('tests/acceptance/fixtures.json', json.dumps({fixture: digest}).encode())
        for core, clip in [(b'old', b'video'), (self.abi.encode(), b'edited'), (self.abi.encode(), b'video')]:
            with ZipFile(apk, 'w') as out:
                out.writestr(f'lib/{self.abi}/libffmpeg.so', core)
                out.writestr('assets/video.mp4', clip)
            if core == b'old' or clip == b'edited':
                with self.assertRaises(cases.Blocked):
                    cases.inputs('device.ktx', self.opts)
            else:
                snap = cases.inputs('device.ktx', self.opts)
                self.assertIn(str(apk), snap['files'])
                self.assertNotIn(cases.APKS[0], snap['files'])

    def test_deadline_is_not_part_of_device_identity(self):
        self.assertEqual(self.snapshot(), self.snapshot(_deadline=123.4))

    def test_page_size_fallback(self):
        self.getconf = False
        self.assertEqual(self.snapshot()['device']['page_size'], '4096')

    def test_selected_abi_only(self):
        self.package(edited_core='x86_64')
        snap = self.snapshot()
        self.assertEqual([item['abi'] for item in snap['native']], ['arm64-v8a'])
        self.abi = 'x86_64'
        with self.assertRaises(cases.Blocked):
            self.snapshot()
        self.package()
        self.assertEqual(self.snapshot()['native'][0]['abi'], 'x86_64')
        Path('output/android/x86_64/libffmpeg.so').write_bytes(b'changed')
        with self.assertRaises(cases.Blocked):
            self.snapshot()

    def test_build_and_device_selection(self):
        for invalid in [dict(profile='cloak-remux'), dict(api=26), dict(abi=['x86_64']),
                        dict(device_api=26), dict(device_abi='x86')]:
            with self.subTest(invalid=invalid), self.assertRaises(cases.Blocked):
                self.snapshot(**invalid)

    def test_both_apks_affect_fingerprint(self):
        initial = self.snapshot()
        for i, path in enumerate(cases.APKS):
            self.package(edited_code=i)
            self.assertNotEqual(initial['files'][path], self.snapshot()['files'][path])

    def test_source_and_packaged_assets_must_match(self):
        for index, path in enumerate(self.assets):
            self.package(edited_asset=index)
            with self.assertRaises(cases.Blocked):
                self.snapshot()
            self.package()
            write(path, b'changed')
            with self.assertRaises(cases.Blocked):
                self.snapshot()
            write(path, path.encode())

    def test_picker_tracks_documents_ui_and_requires_emulator(self):
        self.picker_hash = 'a' * 64
        first = cases.inputs('device.saf-picker', self.opts)
        self.assertEqual(first['command'][-1], 'saf-picker')
        self.picker_hash = 'b' * 64
        self.assertNotEqual(first, cases.inputs('device.saf-picker', self.opts))
        os.environ['ANDROID_SERIAL'] = 'phone'
        with self.assertRaises(cases.Blocked):
            cases.inputs('device.saf-picker', self.opts)

    def test_no_implicit_physical_or_ambiguous_target(self):
        for devices in ([], ['physical'], ['emulator-5554', 'physical']):
            self.devices = devices
            with self.subTest(devices=devices), self.assertRaises(cases.Blocked):
                self.snapshot()

    def test_release_requires_designated_physical_arm64(self):
        for serial, designated, abi, qemu in [
                ('emulator-5554', 'emulator-5554', 'arm64-v8a', '0'),
                ('physical', 'physical', 'arm64-v8a', '1'),
                ('physical', 'other', 'arm64-v8a', '0'),
                ('physical', 'physical', 'x86_64', '0')]:
            os.environ.update(ANDROID_SERIAL=serial, FFMPEG_RELEASE_SERIAL=designated)
            self.abi, self.qemu = abi, qemu
            with self.subTest(serial=serial, abi=abi, qemu=qemu), self.assertRaises(cases.Blocked):
                self.snapshot(suite='release')
        self.abi = 'arm64-v8a'
        os.environ['FFMPEG_RELEASE_DIR'] = 'candidate'
        write('candidate/SHA256SUMS', b'candidate')
        info = self.snapshot(suite='release')['device']
        self.assertFalse(info['emulator'])
        self.assertEqual(info['abi'], 'arm64-v8a')
        self.assertNotEqual(info['id'], 'physical')


if __name__ == '__main__':
    unittest.main()
