"""Inspect live or archived playback and JNI measurements without reconnecting to the device."""
import argparse
import json
from statistics import median
import sys

sys.dont_write_bytecode = True
from run import APKS, JNI_CONTROLS, archive, completed_samples, fingerprint, jni_evidence, load, sha, validate_control
import trends


def samples(stream):
    """Only publish complete Android instrumentation status bundles."""
    current = {}
    for line in stream:
        key, sep, value = line.rstrip().partition('=')
        if sep and key.startswith('INSTRUMENTATION_STATUS: media3_'):
            current[key.split('media3_', 1)[1]] = int(value) if value.isdecimal() else value
        elif line.strip() == 'INSTRUMENTATION_STATUS_CODE: 1':
            if current:
                yield current
            current = {}


def jni_progress(folder, case, row):
    control = case if case in JNI_CONTROLS else None
    quick = case == 'device.jni-quick'
    continuity = case == 'device.jni-continuity'
    target = 2000 if continuity else 100 if quick else 1000
    path = folder / 'logs' / (case + '.log')
    if row and row.get('log_sha256') != sha(path):
        raise ValueError('JNI log checksum mismatch')
    text = path.read_text(errors='replace')
    series = completed_samples(text)
    if len(series) > target // 50 + (2 if continuity else 1):
        raise ValueError('Too many JNI samples')
    for offset in range(0, len(series), 21):
        group = series[offset:offset + 21]
        if control:
            validate_control(group, control, len(group))
        else:
            trends.validate_samples(group, len(group))
    if row and row['status'] == 'PASS':
        verified, measured = jni_evidence(text, quick=quick, continuity=continuity, control=control)
        filename = case.split('.')[1] + '.json' if case != 'device.jni-soak' else 'jni.json'
        saved = load(folder / 'metrics' / filename)
        if (verified != series or fingerprint(series) != fingerprint(saved)
                or any(row['metrics'].get(k) != v for k, v in measured.items())):
            raise ValueError('JNI measurements differ from log')
    windows = []
    # Keep both boundary samples, but count the second phase's commands cumulatively.
    if continuity:
        series = [dict(s, phase=1 + i // 21, commands=s['commands'] + (i // 21) * 1000)
                  for i, s in enumerate(series)]
    # Skip only the initial warmup and the repeated boundary sample at index 21.
    for start in (*range(6, 21, 5), *range(22, len(series), 5)):
        group = series[start:start + 5]
        if len(group) == 5:
            windows.append(dict(through_commands=group[-1]['commands'],
                                **{k: median(s[k] for s in group) for k in trends.RESOURCES}))
    result = dict(samples=series, latest=series[-1] if series else {},
                  target_commands=target, window_medians=windows)
    if control:
        result.update(target_batches=20, target_commands=1000 if case == 'device.jni-commands' else 0)
        for index, window in enumerate(windows):
            window['through_batch'] = 10 + index * 5
        if len(windows) == 3:
            # Keep signed changes. One collection can dominate the net change
            # even when most individual batches allocate at a steady rate.
            heap = [sample['native_heap_bytes'] for sample in series[5:]]
            result['median_heap_delta_bytes_per_batch'] = median(b - a for a, b in zip(heap, heap[1:]))
            result['heap_window_delta_bytes'] = windows[-1]['native_heap_bytes'] - windows[0]['native_heap_bytes']
    if continuity and len(series) >= 22:
        result['boundary_delta'] = {k: series[21][k] - series[20][k] for k in trends.RESOURCES}
    return result


def inspect(folder, reanalyze=False, jni=False):
    plan = load(folder / 'plan.json')
    result = folder / 'results.json'
    rows = load(result)['results'] if result.is_file() else []
    report = dict(run_id=folder.name, profile=plan['profile'], renderer=plan.get('renderer', 'cpu'),
                  results={row['id']: row['status'] for row in rows})
    cases = ('device.jni-continuity', 'device.jni-soak', 'device.jni-quick')
    if reanalyze:
        cases = ('device.playback-trace',)
    elif not jni:
        cases = ('device.playback-soak', 'device.playback-quick', 'device.playback-trace') + cases
    for case in cases:
        log = folder / 'logs' / (case + '.log')
        if not log.is_file():
            continue
        row = next((row for row in rows if row['id'] == case), None)
        if case.startswith('device.jni-'):
            report.pop('renderer')
            report.update(case=case, status=row['status'] if row else 'UNFINISHED',
                          **jni_progress(folder, case, row))
            if row:
                report.update(reason=row.get('reason'), metrics=row.get('metrics'))
            break
        if row and row.get('log_sha256') and sha(log) != row['log_sha256']:
            raise ValueError('Playback log checksum mismatch')
        if row and row.get('trace_sha256') and sha(folder / 'metrics/playback.perfetto-trace') != row['trace_sha256']:
            raise ValueError('Playback trace checksum mismatch')
        with log.open(errors='replace') as stream:
            series = list(samples(stream))
        report.update(case=case, status=row['status'] if row else 'UNFINISHED',
                      latest=series[-1] if series else {}, samples=series)
        if row:
            report.update(reason=row.get('reason'), metrics=row.get('metrics'))
        if reanalyze:
            import playback_trace
            if not row or not row.get('trace_sha256') or not row.get('log_sha256'):
                raise ValueError('Reanalysis requires a recorded trace and log with checksums')
            raw = folder / 'metrics/playback.perfetto-trace'
            metrics = row['metrics']
            report['reanalysis'] = playback_trace.summarize(
                playback_trace.read_events(raw), report['renderer'], metrics['media3_rendered_frames'],
                rotated=plan.get('trace_clip') == '720p30-rotate90', dropped=metrics['media3_dropped_frames'])
        break
    if not reanalyze:
        identity = None
        for case in sorted(JNI_CONTROLS):
            row = next((r for r in rows if r['id'] == case), None)
            if not row and not (folder / 'logs' / (case + '.log')).is_file():
                continue
            if row and row['status'] == 'PASS':
                snap = load(folder / 'manifests' / (case + '.json'))
                if snap['case'] != case or fingerprint(snap) != row['fingerprint']:
                    raise ValueError('JNI control manifest mismatch')
                current = (snap['device'], [snap['files'][apk] for apk in APKS])
                if identity is not None and identity != current:
                    raise ValueError('JNI controls used different devices or APKs')
                identity = current
            report.setdefault('controls', {})[case] = jni_progress(folder, case, row)
    if reanalyze and 'reanalysis' not in report:
        raise ValueError('Missing playback trace log')
    if jni and 'case' not in report and 'controls' not in report:
        raise ValueError('Missing JNI log')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    parser.add_argument('--series', action='store_true', help='include every progress update')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--reanalyze', action='store_true', help='recompute trace metrics without writing the archive')
    mode.add_argument('--jni', action='store_true', help='select JNI measurements in a combined run')
    args = parser.parse_args()
    try:
        report = inspect(archive(args.run_id), reanalyze=args.reanalyze, jni=args.jni)
        if not args.series:
            report.pop('samples', None)
            for control in report.get('controls', {}).values():
                control.pop('samples', None)
        print(json.dumps(report, indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, ImportError) as error:
        sys.exit(f'Cannot read progress: {error}')
