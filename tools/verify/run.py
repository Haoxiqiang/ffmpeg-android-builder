"""Run Android SDK acceptance cases from the same entry point locally and in CI."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
from statistics import median
import subprocess
import sys
import time
import uuid
import zipfile

sys.dont_write_bytecode = True
from cases import ABIS, APKS, CASES, FRESH, JNI_CONTROLS, JNI_WORKLOAD, PROFILE_CASES, ROOT, SUITES, Blocked, expand, inputs, sha
from report import write_reports
import trends
from compare import compare

STORE = Path(os.environ.get('FFMPEG_VERIFY_HOME', '~/.cache/ffmpeg-android-builder/verification')).expanduser().resolve()
LOCAL = ROOT / 'stats/verification'
DAILY_SECONDS = 540  # Reserve one minute for cleanup and report publication.
BASELINES = ROOT / 'tests/acceptance/baselines'
INVALID = (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile)


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + '\n')
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text())


def fingerprint(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def archive(run_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', run_id):
        raise ValueError('Invalid run ID')
    return STORE / 'runs' / run_id


def previous(case, key):
    try:
        ref = load(STORE / 'index' / key)
        src = archive(ref['run_id'])
        if sha(src / 'results.json') != ref['digest']:
            return None
        old = load(src / 'results.json')
        if old['run_id'] != ref['run_id'] or not isinstance(old['results'], list):
            return None
        row = next(r for r in old['results'] if r['id'] == case)
        if (row['status'] == 'PASS' and not row['reused'] and row['fingerprint'] == key
                and fingerprint(load(src / 'manifests' / (case + '.json'))) == key
                and row['log_sha256'] == sha(src / 'logs' / (case + '.log'))):
            return src, row
    except INVALID + (StopIteration,):
        pass
    return None


def completed_samples(text, final=False):
    # A live file can end inside a JSON object or before its status code.
    series = []
    pending = None
    for line in text.splitlines():
        if line.startswith('INSTRUMENTATION_STATUS: jni_sample='):
            if pending is not None:
                raise ValueError('Missing JNI status code')
            pending = line.partition('=')[2]
        elif pending is not None and line.startswith('INSTRUMENTATION_STATUS_CODE:'):
            if line != 'INSTRUMENTATION_STATUS_CODE: 1':
                raise ValueError('Invalid JNI status code')
            series.append(json.loads(pending))
            pending = None
    if final and pending is not None:
        raise ValueError('Missing JNI status code')
    return series


def validate_control(samples, control, count):
    step = 50 if control == 'device.jni-commands' else 0
    trends.validate_samples(samples, count, step)
    for i, row in enumerate(samples):
        if type(row.get('batch')) is not int or row['batch'] != i:
            raise ValueError('Wrong JNI control batch')
        if control != 'device.jni-cancel' and row['cancel_max_ms']:
            raise ValueError('Unexpected cancellation in JNI control')


def jni_evidence(text, quick=False, continuity=False, control=None):
    """Reconstruct a complete JNI run from instrumentation output alone."""
    if re.findall(r'^INSTRUMENTATION_RESULT: summary=(.*)$', text, re.M) != ['PASS']:
        raise ValueError('Missing or ambiguous JNI completion')
    samples = completed_samples(text, final=True) if control else [json.loads(line) for line in re.findall(
        r'^INSTRUMENTATION_STATUS: jni_sample=(.+)$', text, re.M)]
    if continuity:
        return samples, continuity_metrics(text, samples)
    commands = 100 if quick else 1000
    cancellations = commands // 10
    if control:
        if re.findall(r'^INSTRUMENTATION_RESULT: jni_control=(.*)$', text, re.M) != [control.split('.')[1]]:
            raise ValueError('Wrong JNI control')
        commands = 1000 if control == 'device.jni-commands' else 0
        cancellations = 100 if control == 'device.jni-cancel' else 0
        validate_control(samples, control, 21)
        metrics = {f'{name}_window_{i}': median(row[name] for row in samples[start:start + 5])
                   for name in trends.RESOURCES for i, start in enumerate((6, 11, 16), 1)}
    elif quick:
        trends.validate_samples(samples, 3)
        metrics = {'cancel_max_ms': max(row['cancel_max_ms'] for row in samples)}
    else:
        metrics = trends.summarize(samples)
    for key, expected in (('jni_commands', commands), ('jni_cancel_running', cancellations),
                          ('jni_cancel_queued', cancellations), ('jni_cancel_released', cancellations),
                          ('jni_samples', len(samples))):
        values = re.findall(rf'^INSTRUMENTATION_RESULT: {key}=(.*)$', text, re.M)
        if values != [str(expected)]:
            raise ValueError(f'Incomplete or ambiguous JNI evidence for {key}')
        metrics[key] = expected
    return samples, metrics


def continuity_metrics(text, samples):
    """Two full workloads in a single instrumentation process, never calibration inputs."""
    events = re.findall(r'^INSTRUMENTATION_STATUS: jni_(sample|phase)=(.*)$', text, re.M)
    layout = ['phase'] + ['sample'] * 21 + ['phase']
    if [kind for kind, _ in events] != layout * 2:
        raise ValueError('Incomplete JNI continuity phases')
    markers = [value for kind, value in events if kind == 'phase']
    pid = None
    last = -1
    for marker, label in zip(markers, ('1:begin', '1:end', '2:begin', '2:end')):
        match = re.fullmatch(label + r':([1-9]\d*):(\d+)', marker)
        if not match or (pid and pid != match[1]) or int(match[2]) < last:
            raise ValueError('Unexpected JNI phase, PID or timestamp')
        pid, last = match[1], int(match[2])
    counts = dict(jni_round=100, jni_commands=1000, jni_cancel_running=100,
                  jni_cancel_queued=100, jni_cancel_released=100, jni_samples=21)
    metrics = {key: 2 * value for key, value in counts.items()}
    for phase, group in enumerate((samples[:21], samples[21:]), 1):
        for key, value in counts.items():
            pattern = rf'^INSTRUMENTATION_RESULT: phase{phase}_{key}=(.*)$'
            if re.findall(pattern, text, re.M) != [str(value)]:
                raise ValueError(f'Incomplete JNI phase {phase}: {key}')
        metrics.update({f'phase{phase}_{k}': v for k, v in trends.summarize(group).items()})
    for key in trends.RESOURCES:
        metrics[key + '_tail_delta'] = (median(s[key] for s in samples[-5:])
                                        - median(s[key] for s in samples[16:21]))
    return metrics


@contextmanager
def picker_files(serial):
    if not serial or not serial.startswith('emulator-'):
        raise Blocked('Select a dedicated picker emulator')
    folder = 'ff-' + uuid.uuid4().hex[:12]
    path = '/sdcard/Download/' + folder

    def adb(*args):
        subprocess.run(['adb', '-s', serial, *args], check=True, timeout=10,
                       stdout=subprocess.DEVNULL)

    adb('shell', 'mkdir', path)
    try:
        adb('push', 'android/app/src/androidTest/assets/video.mp4', path + '/input.mp4')
        yield folder
    finally:
        adb('shell', 'rm', '-f', path + '/input.mp4', path + '/output.mp4')
        adb('shell', 'rmdir', path)


def execute(case, command, log, deadline=None):
    if case == 'device.playback-trace':
        import playback_trace
        metrics = {}
        try:
            with playback_trace.capture(os.environ['ANDROID_SERIAL'], log.parent.parent / 'metrics',
                                        deadline) as path:
                status, reason, metrics = _execute(case, command, log, deadline)
            if status != 'PASS':
                return status, reason, metrics
            metrics.update(playback_trace.summarize(playback_trace.read_events(path), command[4],
                                                    metrics['media3_rendered_frames'],
                                                    rotated=command[-1] == '720p30-rotate90',
                                                    dropped=metrics['media3_dropped_frames']))
            return 'PASS', '', metrics
        except ValueError as error:
            return 'FAIL', str(error), metrics
    if case == 'device.saf-picker':
        try:
            with picker_files(os.environ.get('ANDROID_SERIAL')) as folder:
                env = dict(os.environ, FFMPEG_PICKER_FOLDER=folder)
                return _execute(case, command, log, deadline, env)
        except subprocess.CalledProcessError as error:
            raise Blocked('Cannot prepare or clean picker files: ' + str(error)) from error
    return _execute(case, command, log, deadline)


def _execute(case, command, log, deadline, env=None):
    timeout = {'build.sdk': 7200, 'device.jni-soak': 5400,
               'device.playback-soak': 10800}.get(case, 1200)
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise subprocess.TimeoutExpired(command, 0)
    serial = os.environ.get('ANDROID_SERIAL')
    with log.open('w') as output:
        proc = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                                start_new_session=True, env=env)
        try:
            code = proc.wait(timeout=timeout)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait()
            if serial and case.startswith('device.'):
                # Killing adb alone leaves instrumentation running on the device.
                try:
                    package = 'consumer.ktx' if case == 'device.ktx' else 'com.haoxiqiang.ffmpegsample'
                    subprocess.run(['adb', '-s', serial, 'shell', 'am', 'force-stop', package],
                                   timeout=10, stdout=output, stderr=subprocess.STDOUT, check=True)
                except (OSError, subprocess.SubprocessError):
                    print('Could not stop sample on device', file=output)
            raise
    text = log.read_text(errors='replace')
    metrics = {k: float(v) for k, v in re.findall(
        r'^INSTRUMENTATION_RESULT: (\w+)=(-?\d+(?:\.\d+)?)\s*$', text, re.M)}
    if code:
        print(text[-3000:], file=sys.stderr)
        error = re.search(r'^INSTRUMENTATION_RESULT: summary=FAIL (.+)$', text, re.M)
        return 'FAIL', error[1] if error else f'exit {code}', metrics
    if case.startswith('device.'):
        if not re.search(r'^INSTRUMENTATION_RESULT: summary=PASS\s*$', text, re.M):
            return 'FAIL', 'Missing instrumentation PASS', metrics
        rss = re.search(r'^INSTRUMENTATION_RESULT: peak_rss=(\d+) kB', text, re.M)
        if rss:
            metrics['peak_rss_kb'] = int(rss[1])
        if case in ('device.saf', 'device.regression'):
            api = re.findall(r'^Testing Android API (\d+) ', text, re.M)
            if len(api) != 1:
                return 'FAIL', 'Missing or ambiguous Android API', metrics
            expected = 'PASS' if int(api[0]) >= 29 else 'UNAVAILABLE_API_29'
            for field, value in [('saf', 'PASS'), ('saf_stall', 'PASS'), ('saf_media_store', expected)]:
                if re.findall(rf'^INSTRUMENTATION_RESULT: {field}=(.*)$', text, re.M) != [value]:
                    return 'FAIL', f'Missing or invalid {field} for API {api[0]}', metrics
            metrics['saf_media_store_checked'] = int(expected == 'PASS')
            if case == 'device.regression':
                renderer = command[-1]
                supported = int(api[0]) >= 24
                required = {'media3_renderer': renderer,
                            renderer + '_pixels': 'PASS' if supported else 'UNAVAILABLE_API_24'}
                if supported:
                    required.update({renderer + '_pixel_frames': '16', renderer + '_pixel_checks': '64'})
                    if not 0 <= metrics.get(renderer + '_pixel_max_error', -1) <= 4:
                        return 'FAIL', 'Missing or invalid pixel error', metrics
                for field, value in required.items():
                    if re.findall(rf'^INSTRUMENTATION_RESULT: {field}=(.*)$', text, re.M) != [value]:
                        return 'FAIL', f'Missing or invalid {field} for API {api[0]}', metrics
        if case == 'device.playback-trace' and len(command) == 6:
            clip = command[-1]
            # FFmpeg display rotation is counterclockwise. Media3 reports clockwise degrees.
            rotation = 270 if clip == '720p30-rotate90' else 0
            names = re.findall(r'^INSTRUMENTATION_RESULT: media3_trace_clip=(.*)$', text, re.M)
            if names != [clip + '.mp4'] or metrics.get('media3_rotation') != rotation:
                return 'FAIL', 'Unexpected trace clip or rotation', metrics
        if case.startswith('device.benchmark'):
            samples = {}
            for name, values in re.findall(r'^INSTRUMENTATION_RESULT: (\w+_samples_\w+)=(.+)$', text, re.M):
                samples[name] = json.loads(values)
            suffix = '60' if case.endswith('-long') else ''
            expected = {f'{task}{suffix}_samples_{unit}' for task in ('remux', 'aac')
                        for unit in ('ns', 'cpu_ms')}
            if set(samples) != expected or any(
                    not isinstance(series, list) or len(series) != 11
                    or any(type(value) is not int or value < 0 for value in series)
                    for series in samples.values()):
                return 'FAIL', 'Incomplete benchmark samples', metrics
            save(log.parent.parent / ('metrics/' + case + '.json'), samples)
        if case in JNI_CONTROLS or case in ('device.jni-quick', 'device.jni-soak', 'device.jni-continuity'):
            quick = case == 'device.jni-quick'
            continuity = case == 'device.jni-continuity'
            try:
                samples, measured = jni_evidence(text, quick, continuity, case if case in JNI_CONTROLS else None)
                metrics.update(measured)
            except ValueError as error:
                return 'FAIL', str(error), metrics
            filename = case.split('.')[1] + '.json' if case != 'device.jni-soak' else 'jni.json'
            save(log.parent.parent / 'metrics' / filename, samples)
        limits = load(Path('tests/acceptance/thresholds.json'))[case.replace('playback-trace', 'playback-quick')]
        for bound, checks in limits.items():
            for key, limit in checks.items():
                value = metrics.get(key)
                if value is None or value < 0 or (value < limit if bound == 'min' else value > limit):
                    return 'FAIL', f'{key}={value} ({bound} {limit})', metrics
    return 'PASS', '', metrics


def perform(case, opts, data, folder, force, deadline=None):
    start = time.monotonic()
    row = dict(id=case, status='BLOCKED', reason='', reused=False, fingerprint='',
               metrics={}, log=f'logs/{case}.log', duration_s=0)
    log = folder / row['log'] if folder else None
    try:
        if deadline is not None and time.monotonic() >= deadline:
            raise Blocked('Daily time budget exhausted')
        if deadline is not None:
            opts = dict(opts, _deadline=deadline)
        snap = inputs(case, opts)
        if deadline is not None and time.monotonic() >= deadline:
            raise Blocked('Daily time budget exhausted')
        key = row['fingerprint'] = fingerprint(snap)
        if 'trace_clip' in snap:
            data['environment']['trace_clip_sha256'] = snap['trace_clip']['sha256']
        if 'device' in snap:
            target = data['environment'].setdefault('device', snap['device'])
            if target != snap['device']:
                raise Blocked('Device changed during verification')
        if case in JNI_CONTROLS:
            for apk in APKS:
                if data.setdefault('apks', {}).setdefault(apk, snap['files'][apk]) != snap['files'][apk]:
                    raise Blocked('APK changed between JNI controls')
        if opts['suite'] == 'release':
            candidate = data.setdefault('candidate', snap['candidate'])
            if candidate != snap['candidate']:
                raise Blocked('Candidate changed during verification')
            for apk in APKS:
                if data.setdefault('apks', {}).setdefault(apk, snap['files'][apk]) != snap['files'][apk]:
                    raise Blocked('APK changed during release verification')
            # Validate the designated device's calibration before installing any APK.
            if case == 'release.candidate':
                calibration = inputs('device.jni-soak', opts)
                if calibration['device'] != target:
                    raise Blocked('Device changed during calibration check')
                data['jni_identity'] = baseline_identity(calibration)
            if case == 'device.jni-soak' and baseline_identity(snap) != data['jni_identity']:
                raise Blocked('JNI workload changed during release verification')
            reviewed, digest = reviewed_baseline(data['jni_identity'])
            if data.setdefault('baseline_sha256', digest) != digest:
                raise Blocked('JNI baseline changed during release verification')
            row['baseline_sha256'] = digest
        cached = None if force or case in FRESH else previous(case, key)
        if not folder:
            row['status'] = 'REUSE' if cached else 'RUN'
            row['reason'] = cached[0].name if cached else ' '.join(snap['command'])
            return row
        save(folder / 'manifests' / (case + '.json'), snap)
        if cached:
            src, original = cached
            shutil.copyfile(src / row['log'], log)
            if case == 'device.jni-quick':
                samples, measured = jni_evidence(log.read_text(errors='replace'), quick=True)
                if any(original['metrics'].get(k) != v for k, v in measured.items()):
                    raise Blocked('Cached JNI metrics differ from log')
                save(folder / 'metrics/jni-quick.json', samples)
            row.update(status='PASS', reused=True, source_run=src.name, metrics=original['metrics'])
        else:
            # A failed or interrupted retest invalidates any earlier green result.
            save(STORE / 'index' / key, {'pending': folder.name})
            print(f'RUN {case}', flush=True)
            status, reason, metrics = execute(case, snap['command'], log, deadline)
            if 'drop_events' in metrics:
                row['drop_events'] = metrics.pop('drop_events')
                metrics['drop_updates'] = len(row['drop_events'])
            row.update(status=status, reason=reason, metrics=metrics)
            if case == 'device.playback-trace' and (folder / 'metrics/playback.perfetto-trace').is_file():
                row['trace_sha256'] = sha(folder / 'metrics/playback.perfetto-trace')
            if status == 'PASS' and case == 'device.playback-matrix':
                if metrics['media3_clips'] != len(snap['matrix']['clips']):
                    row.update(status='FAIL', reason='Incomplete playback matrix')
            if status == 'PASS' and case == 'device.jni-soak' and 'device' in snap:
                identity = baseline_identity(snap)
                if opts['suite'] != 'release':
                    reviewed, digest = reviewed_baseline(identity, required=False)
                if reviewed is not None:
                    row['baseline_sha256'] = digest
                    failed = trends.regressions(metrics, reviewed['thresholds'])
                    if failed:
                        row.update(status='FAIL', reason='Resource growth: ' + ', '.join(failed))
                else:
                    row['reason'] = 'Uncalibrated resource measurements'
            if opts['suite'] == 'release' and sha(baseline_path(data['jni_identity'])) != digest:
                raise Blocked('JNI baseline changed during release verification')
            if status == 'PASS' and case != 'build.sdk' and inputs(case, opts) != snap:
                row.update(status='FAIL', reason='Inputs changed during execution')
    except KeyboardInterrupt:
        row.update(status='INTERRUPTED', reason='Interrupted by user')
    except subprocess.TimeoutExpired:
        row.update(status='FAIL', reason='Timeout')
    except INVALID + (Blocked,) as exc:
        row.update(status='BLOCKED', reason=str(exc))
    if folder:
        if not log.exists():
            log.write_text(row['reason'] + '\n')
        row['log_sha256'] = sha(log)
    row['duration_s'] = round(time.monotonic() - start, 3)
    return row


def run(opts, planning=False, force=False):
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:10]
    folder = None if planning else archive(run_id)
    data = dict(run_id=run_id, suite=opts['suite'], results=[], complete=False,
                environment=dict(host=platform.platform(), **opts))
    if folder:
        print(f'Run {run_id}', flush=True)
        (folder / 'logs').mkdir(parents=True)
        save(folder / 'plan.json', opts)
    cases = opts['case'] or list(expand(opts['suite'], opts['profile']))
    short_cases = set(expand('daily', opts['profile'])) | PROFILE_CASES | JNI_CONTROLS | {
        'device.ktx', 'device.playback-matrix', 'device.playback-trace', 'device.surface-cpu', 'device.saf',
        'device.saf-picker', 'device.jni-continuity'
    }
    bounded = opts['suite'] == 'jni-calibration' or (bool(cases) and set(cases) <= short_cases)
    # A subset workload also needs up to 60 s of SDK checks and 240 s of Gradle assembly.
    budget = 240 if set(cases) <= PROFILE_CASES else DAILY_SECONDS
    deadline = time.monotonic() + budget if bounded and not planning else None
    prerequisite_failed = False
    for case in cases:
        if prerequisite_failed:
            row = dict(id=case, status='BLOCKED', reason='Prerequisite failed', reused=False,
                       metrics={}, log='', duration_s=0, fingerprint='')
        else:
            row = perform(case, opts, data, folder, force, deadline)
        print(row['status'], case, 'reused' if row['reused'] else row['reason'], flush=True)
        data['results'].append(row)
        if opts['suite'] == 'release' and row['status'] in ('FAIL', 'BLOCKED', 'INTERRUPTED'):
            prerequisite_failed = True
        if not folder:
            continue
        data['complete'] = len(cases) == len(data['results']) and row['status'] != 'INTERRUPTED'
        save(folder / 'environment.json', data['environment'])
        save(folder / 'results.json', data)
        write_reports(folder, data)
        # Publish each completed check before starting the next long-running case.
        digest = sha(folder / 'results.json')
        for done in data['results']:
            if done['status'] == 'PASS' and not done['reused'] and done['id'] not in FRESH:
                index = STORE / 'index' / done['fingerprint']
                owner = load(index)
                if owner.get('pending', owner.get('run_id')) == run_id:
                    save(index, dict(run_id=run_id, digest=digest))
        shutil.copytree(folder, LOCAL / run_id, dirs_exist_ok=True)
        if row['status'] == 'INTERRUPTED':
            break
        if case in ('build.sdk', 'release.candidate') and row['status'] != 'PASS':
            prerequisite_failed = True
    if planning:
        return 0
    print(LOCAL / run_id / 'report.md')
    return 0 if data['complete'] and all(r['status'] == 'PASS' for r in data['results']) else 1


def baseline_identity(snap):
    native = snap['native'][0]
    return dict(device=snap['device'], profile=native['profile'], api=native['androidApi'],
                fixtures=snap['fixtures'], workload=snap['files'][JNI_WORKLOAD],
                rules=snap['files']['tools/verify/trends.py'])


def baseline_path(identity):
    return BASELINES / (fingerprint(identity) + '.json')


def reviewed_baseline(identity, required=True):
    path = baseline_path(identity)
    if not path.is_file():
        if required:
            raise Blocked('Missing reviewed JNI resource baseline: ' + path.name)
        return None, None
    raw = path.read_bytes()
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or doc.get('schema') != 1 or doc.get('identity') != identity
            or not re.fullmatch('[0-9a-f]{64}', doc.get('input_fingerprint', ''))):
        raise Blocked('JNI baseline schema or identity mismatch')
    runs = doc.get('runs')
    if not isinstance(runs, list) or not all(isinstance(r, dict) for r in runs):
        raise Blocked('Missing JNI baseline evidence')
    ids, logs = set(), set()
    for run in runs:
        name, digest = run['id'], run['log_sha256']
        archive(name)  # Check the ID syntax without requiring calibration archives on the runner.
        if name in ids or digest in logs or not re.fullmatch('[0-9a-f]{64}', digest):
            raise Blocked('Invalid or duplicate JNI baseline evidence')
        ids.add(name)
        logs.add(digest)
    thresholds = trends.calibrate([r['metrics'] for r in runs])
    if fingerprint(thresholds) != fingerprint(doc['thresholds']):
        raise Blocked('JNI baseline thresholds differ from calibration runs')
    return doc, hashlib.sha256(raw).hexdigest()


def baseline(run_ids):
    if len(run_ids) < 3 or len(set(run_ids)) != len(run_ids):
        raise ValueError('Provide at least three distinct run IDs')
    measurements = []
    for name in run_ids:
        src = archive(name)
        record = load(src / 'results.json')
        case = 'device.jni-soak'
        snap = load(src / 'manifests' / (case + '.json'))
        rows = [r for r in record['results'] if r['id'] == case]
        if len(rows) != 1 or record.get('complete') is not True:
            raise ValueError('Incomplete or ambiguous JNI run: ' + name)
        row = rows[0]
        if (row['status'] != 'PASS' or row['reused'] is not False or name != record['run_id']
                or row['fingerprint'] != fingerprint(snap)
                or row['log_sha256'] != sha(src / 'logs' / (case + '.log'))):
            raise ValueError('Missing verified JNI result: ' + name)
        if measurements and key != row['fingerprint']:
            raise ValueError('JNI calibration requires identical inputs and device')
        key = row['fingerprint']
        if any(snap['files'].get(path) != sha(ROOT / path) for path in ('tools/verify/trends.py', JNI_WORKLOAD)):
            raise ValueError('JNI measurement rules changed: ' + name)
        if any(run['log_sha256'] == row['log_sha256'] for run in measurements):
            raise ValueError('Duplicate JNI measurement log: ' + name)
        samples, measured = jni_evidence((src / 'logs' / (case + '.log')).read_text(errors='replace'))
        if fingerprint(load(src / 'metrics/jni.json')) != fingerprint(samples):
            raise ValueError('JNI samples differ from log: ' + name)
        if any(row['metrics'].get(k) != v for k, v in measured.items()):
            raise ValueError('JNI metrics differ from log: ' + name)
        measurements.append(dict(id=name, log_sha256=row['log_sha256'], metrics=measured))
    identity = baseline_identity(snap)
    path = 'tests/acceptance/baselines/' + baseline_path(identity).name
    result = dict(schema=1, identity=identity, input_fingerprint=key, runs=measurements,
                  thresholds=trends.calibrate([r['metrics'] for r in measurements]))
    print('Review before saving to ' + path, file=sys.stderr)
    print(json.dumps(result, indent=2, sort_keys=True))


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('plan', 'run', 'resume'):
        sub = commands.add_parser(name)
        sub.add_argument('--serial')
        sub.add_argument('--force', action='store_true')
        if name == 'resume':
            sub.add_argument('--run', required=True)
            continue
        group = sub.add_mutually_exclusive_group()
        group.add_argument('--suite', choices=SUITES)
        group.add_argument('--case', action='append', choices=sorted(CASES))
        sub.add_argument('--profile', default='default', choices=['default','cloak-remux','cloak-remux-min'])
        sub.add_argument('--renderer', choices=['cpu', 'gles'], default='cpu')
        sub.add_argument('--trace-clip', choices=['720p30', '720p30-rotate90'])
        sub.add_argument('--abi')
        sub.add_argument('--api', type=int, choices=range(21, 37))
        sub.add_argument('--device-api', type=int)
        sub.add_argument('--device-abi', choices=ABIS)
    commands.add_parser('baseline').add_argument('runs', nargs='+')
    diff = commands.add_parser('compare')
    diff.add_argument('before')
    diff.add_argument('after')
    args = parser.parse_args()
    if args.action == 'baseline':
        baseline(args.runs)
        return 0
    if args.action == 'compare':
        print(compare(*(load(archive(name) / 'results.json') for name in (args.before, args.after))))
        return 0
    if args.serial:
        os.environ['ANDROID_SERIAL'] = args.serial
    if args.action == 'resume':
        opts = load(archive(args.run) / 'plan.json')
    else:
        default = args.profile == 'default'
        abis = args.abi.split(',') if args.abi else (list(ABIS if default else ABIS[2:]))
        if not set(abis).issubset(ABIS) or len(set(abis)) != len(abis):
            parser.error('Expected unique comma-separated Android ABIs')
        opts = dict(case=list(dict.fromkeys(args.case or [])), suite=args.suite or ('custom' if args.case else 'static'),
                    renderer=args.renderer, profile=args.profile, abi=abis, api=args.api or (21 if default else 26),
                    device_abi=args.device_abi, device_api=args.device_api)
        if args.trace_clip:
            if args.suite != 'trace' and 'device.playback-trace' not in opts['case']:
                parser.error('--trace-clip requires --suite trace or --case device.playback-trace')
            opts['trace_clip'] = args.trace_clip
    return run(opts, args.action == 'plan', args.force)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except INVALID as error:
        sys.exit(f'Acceptance data unavailable: {error}')
