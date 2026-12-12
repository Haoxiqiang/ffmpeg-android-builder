"""Inspect a live or archived playback log without reconnecting to the device."""
import argparse
import json
import sys

sys.dont_write_bytecode = True
from run import archive, load, sha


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


def inspect(folder):
    plan = load(folder / 'plan.json')
    result = folder / 'results.json'
    rows = load(result)['results'] if result.is_file() else []
    report = dict(run_id=folder.name, profile=plan['profile'], renderer=plan.get('renderer', 'cpu'),
                  results={row['id']: row['status'] for row in rows})
    for case in ('device.playback-soak', 'device.playback-quick', 'device.playback-trace'):
        log = folder / 'logs' / (case + '.log')
        if not log.is_file():
            continue
        row = next((row for row in rows if row['id'] == case), None)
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
        break
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    parser.add_argument('--series', action='store_true', help='include every progress update')
    args = parser.parse_args()
    try:
        report = inspect(archive(args.run_id))
        if not args.series:
            report.pop('samples', None)
        print(json.dumps(report, indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f'Cannot read progress: {error}')
