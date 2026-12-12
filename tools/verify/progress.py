"""Inspect live or archived playback and JNI measurements without reconnecting to the device."""
import argparse
import json
from statistics import median
import sys

sys.dont_write_bytecode = True
from run import archive, fingerprint, jni_evidence, load, sha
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
    quick = case == 'device.jni-quick'
    path = folder / 'logs' / (case + '.log')
    if row and row.get('log_sha256') != sha(path):
        raise ValueError('JNI log checksum mismatch')
    text = path.read_text(errors='replace')
    # A live file can end inside a JSON object or before its status code.
    series = []
    pending = None
    for line in text.splitlines():
        if line.startswith('INSTRUMENTATION_STATUS: jni_sample='):
            if pending is not None:
                raise ValueError('Missing JNI status code')
            pending = line.partition('=')[2]
        elif line == 'INSTRUMENTATION_STATUS_CODE: 1' and pending is not None:
            series.append(json.loads(pending))
            pending = None
    trends.validate_samples(series, len(series))
    if len(series) > (3 if quick else 21):
        raise ValueError('Too many JNI samples')
    if row and row['status'] == 'PASS':
        verified, measured = jni_evidence(text, quick=quick)
        saved = load(folder / 'metrics' / ('jni-quick.json' if quick else 'jni.json'))
        if (verified != series or fingerprint(series) != fingerprint(saved)
                or any(row['metrics'].get(k) != v for k, v in measured.items())):
            raise ValueError('JNI measurements differ from log')
    windows = []
    for start in (6, 11, 16):
        group = series[start:start + 5]
        if len(group) == 5:
            windows.append(dict(through_commands=group[-1]['commands'],
                                **{k: median(s[k] for s in group) for k in trends.RESOURCES}))
    return dict(samples=series, latest=series[-1] if series else {},
                target_commands=100 if quick else 1000, window_medians=windows)


def inspect(folder, reanalyze=False, jni=False):
    plan = load(folder / 'plan.json')
    result = folder / 'results.json'
    rows = load(result)['results'] if result.is_file() else []
    report = dict(run_id=folder.name, profile=plan['profile'], renderer=plan.get('renderer', 'cpu'),
                  results={row['id']: row['status'] for row in rows})
    cases = ('device.jni-soak', 'device.jni-quick')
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
    if reanalyze and 'reanalysis' not in report:
        raise ValueError('Missing playback trace log')
    if jni and 'case' not in report:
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
        print(json.dumps(report, indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, ImportError) as error:
        sys.exit(f'Cannot read progress: {error}')
