"""Acceptance case definitions and the inputs each case actually consumes."""
import hashlib
import json
import os
from pathlib import Path
from candidate import libraries
from consumer import publication_files
import platform
import re
import subprocess
import time
import zipfile

ROOT = Path(__file__).resolve().parents[2]
JNI_WORKLOAD = 'android/app/src/androidTest/java/com/haoxiqiang/ffmpegsample/JniSoak.java'
SUITES = json.loads((ROOT / 'tests/acceptance/suites.json').read_text())
ABIS = ('x86', 'x86_64', 'armeabi-v7a', 'arm64-v8a')
APKS = ('android/app/build/outputs/apk/debug/app-debug.apk',
        'android/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk')
CASES = {item for suite in SUITES.values() for item in suite if not item.startswith('@')}
PROFILE_CASES = {'device.profile-remux-only', 'device.profile-audio-transcode', 'device.profile-player'}
CASES.update(PROFILE_CASES)
JNI_CONTROLS = set(SUITES['jni-controls'])
FRESH = JNI_CONTROLS | {'build.sdk', 'release.candidate', 'device.benchmark', 'device.benchmark-long', 'device.playback-trace', 'device.jni-soak', 'device.jni-continuity', 'device.playback-soak'}


class Blocked(Exception):
    """Prerequisite missing, never a successful test."""


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def expand(suite, profile):
    for item in SUITES[suite]:
        if item.startswith('@'):
            yield from expand(item[1:], profile)
        elif item not in ('package.min', 'package.headers') or profile == 'cloak-remux-min':
            yield item


def probe(*cmd, deadline=None):
    timeout = 15
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise Blocked('Daily time budget exhausted')
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT,
                                       timeout=timeout).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise Blocked(f'Cannot query {cmd[0]}') from exc


def device(options):
    def adb(*args):
        return probe('adb', *args, deadline=options.get('_deadline'))

    serial = os.environ.get('ANDROID_SERIAL')
    if not serial:
        online = [line.split()[0] for line in adb('devices').splitlines()
                  if line.endswith('\tdevice')]
        if len(online) != 1 or not online[0].startswith('emulator-'):
            raise Blocked('Select a device with --serial or connect one emulator')
        serial = online[0]
        os.environ['ANDROID_SERIAL'] = serial
    props = {}
    for line in adb('shell', 'getprop').splitlines():
        if ']: [' in line:
            key, value = line[1:-1].split(']: [', 1)
            props[key] = value
    info = {k: props.get('ro.' + v) for k, v in (
        ('api', 'build.version.sdk'), ('abi', 'product.cpu.abi'),
        ('model', 'product.model'), ('build', 'build.fingerprint'))}
    try:
        info['page_size'] = adb('shell', 'getconf', 'PAGE_SIZE')
    except Blocked:
        info['page_size'] = ''
    if not info['page_size'].isdigit():
        smaps = adb('shell', 'cat', '/proc/self/smaps')
        match = re.search(r'KernelPageSize:\s+(\d+) kB', smaps)
        if match:
            info['page_size'] = str(int(match[1]) * 1024)
    if not info['page_size'].isdigit() or not all(info.values()) or not info['api'].isdigit():
        raise Blocked('Incomplete device identity')
    info['id'] = hashlib.sha256(serial.encode()).hexdigest()
    info['emulator'] = serial.startswith('emulator-') or props.get('ro.kernel.qemu') == '1' or props.get('ro.boot.qemu') == '1'
    if info['emulator']:
        # The same AVD and adb serial can boot with different GPU and CPU settings.
        cpu = adb('shell', 'cat', '/sys/devices/system/cpu/possible')
        compositor = adb('shell', 'dumpsys', 'SurfaceFlinger')
        gpu = re.search(r'^\s*GLES:\s*(\S[^\r\n]*)', compositor, re.M)
        if not re.fullmatch(r'[0-9,-]+', cpu) or not gpu:
            raise Blocked('Incomplete emulator CPU/GPU identity')
        info.update(cpu=cpu, gpu=gpu[1].strip(), egl=props.get('ro.hardware.egl'),
                    vulkan=props.get('ro.hardware.vulkan'))
    if options['suite'] == 'release' and (info['emulator'] or info['abi'] != 'arm64-v8a'
                                          or serial != os.getenv('FFMPEG_RELEASE_SERIAL')):
        raise Blocked('Release requires the designated physical ARM64 device')
    if (info['abi'] not in options['abi'] or int(info['api']) < options['api']
            or options['device_api'] not in (None, int(info['api']))
            or options['device_abi'] not in (None, info['abi'])):
        raise Blocked(f"Unexpected Android target {info['api']} {info['abi']}")
    return info


def native(abi, opts):
    folder = Path('output/android') / abi
    manifest = json.loads((folder / 'manifest.json').read_text())
    if (manifest['abi'], manifest['profile'], manifest['androidApi']) != (abi, opts['profile'], opts['api']):
        raise Blocked(f'Wrong build for {abi}')
    if manifest['sha256'] != sha(folder / 'libffmpeg.so'):
        raise Blocked(f'SO checksum mismatch for {abi}')
    details = {k: manifest[k] for k in ('abi', 'profile', 'androidApi', 'ndkVersion',
                                        'sha256', 'cacheKey', 'jniKey')}
    for name in ('assembly', 'thinLto', 'compactJni', 'sizeBytes', 'sourceSha256', 'revision'):
        if name in manifest:
            details[name] = manifest[name]
    return details


def inputs(case, opts):
    """Return the command and stable dependency snapshot. Run from repo root."""
    abis = opts['abi']
    profile, api = opts['profile'], opts['api']
    files = ['tools/verify/run.py', 'tools/verify/cases.py']
    data = {'case': case, 'host': platform.platform(), 'python': platform.python_version()}

    def tree(name):
        paths = [str(p) for p in Path(name).rglob('*') if p.is_file()
                 and not {'build', '.gradle', '__pycache__', '.cxx'}.intersection(p.relative_to(name).parts)
                 and p.name != 'local.properties']
        if not paths:
            raise Blocked(f'Empty or missing input {name}')
        files.extend(paths)

    if case.startswith('package.') and case != 'package.headers':
        data['native'] = [native(a, opts) for a in abis]
    if case.startswith('static.'):
        data['bash'] = probe('bash', '--version').splitlines()[0]
        files.append('tools/verify/elf.sh')
        if case == 'static.elf':
            cmd = ['./tests/elf/run.sh']
        else:
            cmd = ['./tests/shell/build.sh']
            files.extend(['build.sh', 'tests/shell/download.sh', *map(str, Path('.').glob('ffmpeg-*.sh'))])
            for folder in ('scripts', 'config'):
                tree(folder)
    elif case == 'build.sdk':
        cmd = ['./android/gradlew', '-p', 'android', '-PffmpegProfile=' + profile,
               '-PffmpegAbis=' + ','.join(abis), f'-PffmpegAndroidApi={api}',
               ':ffmpeg-media3:publishReleasePublicationToLocalReleaseRepository',
               ':app:assembleDebug', ':app:assembleDebugAndroidTest']
    elif case == 'package.api':
        cmd = ['python3', 'tests/api/check.py']
        data['javap'] = probe('javap', '-version')
        core = 'android/ffmpeg/build/outputs/aar/ffmpeg-release.aar'
        bridge = 'android/ffmpeg-media3/build/outputs/aar/ffmpeg-media3-release.aar'
        files.extend(['tests/api/public.txt', 'tools/verify/candidate.py', core, bridge])
        expected = {d['abi'] + '/libffmpeg.so': d['sha256'] for d in data['native']}
        if libraries(core, 'jni/', expected) != expected:
            raise Blocked('Core AAR differs from native outputs')
        libraries(bridge, 'jni/', [a + '/libffmpeg_media3.so' for a in abis])
        for abi in abis:
            split = f'android/ffmpeg/build/outputs/aar/abi/ffmpeg-release-{abi}.aar'
            files.append(split)
            key = abi + '/libffmpeg.so'
            if libraries(split, 'jni/', [key])[key] != expected[key]:
                raise Blocked(f'Split AAR differs from {abi} native output')
    elif case == 'package.native':
        cmd = ['python3', 'tests/native-consumer/check.py', *abis]
        files.extend(['tests/native-consumer/consumer.c', 'tools/verify/elf.sh',
                      'java/com/haoxiqiang/ffmpeg/FFmpeg.java'])
        for abi in abis:
            install = f'build/ffmpeg-static/{abi}'
            tree(install + '/include')
            files.extend([install + '/.inputs', install + '/.checksums'])
            manifest = f'output/android/{abi}/manifest.json'
            files.append(manifest)
            ndk = Path(json.loads(Path(manifest).read_text())['ndk'])
            files.append(str(ndk / 'source.properties'))
            tools, = (ndk / 'toolchains/llvm/prebuilt').glob('*/bin')
            files.extend(str(tools / tool) for tool in ('clang', 'llvm-nm', 'llvm-readelf'))
    elif case == 'package.consumer':
        cmd = ['./android/gradlew', '--no-daemon', '-p', 'tests/media3-consumer',
               f'-Papi={api}', '-Pabis=' + ','.join(abis), 'verifyPlaybackApk']
        data['java'] = probe('java', '-version')
        for folder in ('tests/media3-consumer', 'android/gradle'):
            tree(folder)
        files.extend(['tools/release/version.gradle', 'tools/verify/consumer.py', *publication_files()])
    elif case == 'package.min':
        cmd = ['bash', 'tests/shell/min-profile.sh', *abis]
        files += [f'build/ffmpeg-static/build/{a}/{h}' for a in abis
                  for h in ('config.h', 'config_components.h')]
    elif case == 'package.headers':
        abi = 'arm64-v8a' if 'arm64-v8a' in abis else abis[0]
        cmd = ['bash', 'tests/shell/media3-headers.sh', abi]
        data['native'] = [native(abi, opts)]
        data['java'] = probe('java', '-version')
        tree(f'build/ffmpeg-static/{abi}/include')
        files.append(f'build/ffmpeg-static/{abi}/.inputs')
        for folder in ('android', 'config', 'tools'):
            tree(folder)
    elif case == 'release.candidate':
        cmd = ['python3', 'tools/verify/candidate.py']
        if opts['abi'] != list(ABIS) or opts['profile'] != 'default' or opts['api'] != 21:
            raise Blocked('Release requires default, four ABIs and API 21')
        data['device'] = device(opts)
        data['native'] = [native(a, opts) for a in abis]
        files.extend(APKS)
        directory = Path(os.environ['FFMPEG_RELEASE_DIR'])
        files.append(str(directory / 'SHA256SUMS'))
        data['candidate'] = sha(directory / 'SHA256SUMS')
    elif case == 'device.ktx':
        info = data['device'] = device(opts)
        abi = info['abi']
        data['native'] = [native(abi, opts)]
        path = 'tests/ktx-consumer/build/outputs/apk/debug/ktx-consumer-debug.apk'
        fixture = 'android/app/src/androidTest/assets/video.mp4'
        expected = json.loads(Path('tests/acceptance/fixtures.json').read_text())[fixture]
        with zipfile.ZipFile(path) as apk:
            if hashlib.sha256(apk.read(f'lib/{abi}/libffmpeg.so')).hexdigest() != data['native'][0]['sha256']:
                raise Blocked('Kotlin APK contains a different core library')
            if sha(fixture) != expected or hashlib.sha256(apk.read('assets/video.mp4')).hexdigest() != expected:
                raise Blocked('Kotlin APK fixture mismatch')
        files.extend([path, fixture])
        data['thresholds'] = json.loads(Path('tests/acceptance/thresholds.json').read_text())[case]
        cmd = ['./tests/ktx-consumer/device.sh']
    elif case.startswith('device.'):
        limits = case.replace('playback-trace', 'playback-quick')
        data['thresholds'] = json.loads(Path('tests/acceptance/thresholds.json').read_text())[limits]
        info = data['device'] = device(opts)
        abi = info['abi']
        data['native'] = [native(abi, opts)]
        if case == 'device.saf-picker':
            if not info['emulator'] or int(info['api']) < 26:
                raise Blocked('Document picker requires an API 26+ emulator')
            data['picker'] = {}
            for package in ('com.android.documentsui', 'com.android.externalstorage'):
                deadline = opts.get('_deadline')
                path = probe('adb', 'shell', 'pm', 'path', package, deadline=deadline)
                if not re.fullmatch(r'package:/[a-zA-Z0-9_./+-]+\.apk', path):
                    raise Blocked('Expected one system APK for ' + package)
                digest = probe('adb', 'shell', 'sha256sum', path[8:], deadline=deadline)
                if not re.match(r'^[0-9a-f]{64}\s', digest):
                    raise Blocked('Missing APK digest for ' + package)
                data['picker'][package] = digest[:64]
        if opts['suite'] == 'release':
            data['candidate'] = sha(Path(os.environ['FFMPEG_RELEASE_DIR']) / 'SHA256SUMS')
        if case in PROFILE_CASES:
            from profile_analysis import plans, MIN
            variant = case[len('device.profile-'):]
            plan = plans(ROOT)[variant]
            path = f'output/android/{abi}/manifest.json'
            manifest = json.loads(Path(path).read_text())
            if profile != MIN or manifest['profileFlags'] != plan['base'] + plan['flags']:
                raise Blocked(f'Expected isolated {variant} library')
            files.extend([path, 'tools/verify/profile_analysis.py', 'config/profiles.sh'])
        if case in JNI_CONTROLS or case in ('device.jni-quick', 'device.jni-soak', 'device.jni-continuity'):
            files.extend(['tools/verify/trends.py', JNI_WORKLOAD])
        with zipfile.ZipFile(APKS[0]) as apk:
            if hashlib.sha256(apk.read(f'lib/{abi}/libffmpeg.so')).hexdigest() != data['native'][0]['sha256']:
                raise Blocked('APK contains a different core library')
            apk.getinfo(f'lib/{abi}/libffmpeg_media3.so')
        fixtures = json.loads(Path('tests/acceptance/fixtures.json').read_text())
        for path, expected in fixtures.items():
            with zipfile.ZipFile(APKS[int('/androidTest/' in path)]) as apk:
                entry = ('res/raw/' if '/res/raw/' in path else 'assets/') + Path(path).name
                if sha(path) != expected or hashlib.sha256(apk.read(entry)).hexdigest() != expected:
                    raise Blocked(f'Fixture mismatch: {path}')
        trace_clip = opts.get('trace_clip') if case == 'device.playback-trace' else None
        if case == 'device.playback-matrix' or trace_clip:
            with zipfile.ZipFile(APKS[1]) as apk:
                manifest = json.loads(apk.read('assets/manifest.json'))
                if manifest['schema'] != 1 or not manifest['clips']:
                    raise Blocked('Empty playback matrix')
                ids = set()
                for clip in manifest['clips']:
                    name = clip['id']
                    if name in ids or clip['file'] != name + '.mp4' or clip['duration_ms'] < 3900:
                        raise Blocked(f'Invalid playback clip {name}')
                    ids.add(name)
                    if hashlib.sha256(apk.read('assets/' + clip['file'])).hexdigest() != clip['sha256']:
                        raise Blocked(f'Playback clip mismatch: {name}')
                if trace_clip:
                    selected = next((c for c in manifest['clips'] if c['id'] == trace_clip), None)
                    if not selected or selected.get('rotation') != (90 if trace_clip.endswith('-rotate90') else 0):
                        raise Blocked('Missing or incorrect trace clip: ' + trace_clip)
                    data['trace_clip'] = selected
                else:
                    data['matrix'] = manifest
        data['fixtures'] = fixtures
        files.extend(APKS)
        cmd = ['./tools/verify/device.sh', info['api'], abi]
        if case == 'device.playback-trace':
            if int(info['api']) < 29:
                raise Blocked('Perfetto playback capture requires API 29+')
            try:
                from importlib.metadata import version
                from perfetto.protos.perfetto.trace.perfetto_trace_pb2 import Trace
                data['perfetto'] = version('perfetto')
            except ImportError as error:
                raise Blocked('Install perfetto==0.59.1 in the verification environment') from error
            files.append('tools/verify/playback_trace.py')
            cmd.append('playback-quick')
        elif case == 'device.benchmark':
            files.append('tools/verify/benchmark.sh')
            cmd.append('benchmark')
        elif case != 'device.regression':
            cmd.append(case.split('.')[1])
        if case.startswith('device.playback-') or case in ('device.regression', 'device.profile-player'):
            if case == 'device.regression':
                cmd.append('regression')
            cmd.append(opts.get('renderer', 'cpu'))
            if trace_clip:
                cmd.append(trace_clip)
    else:
        raise Blocked(f'Unknown case {case}')
    files.extend(x for x in cmd if x.endswith(('.sh', '.py', 'gradlew')))
    data['files'] = {p: sha(p) for p in sorted(set(files))}
    data['command'] = cmd
    return data
