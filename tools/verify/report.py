"""Render the acceptance record without changing the recorded verdicts."""
from collections import Counter
import html
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def _clean(value):
    # Log-derived reasons can include terminal escapes and XML-illegal characters.
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '\ufffd', str(value))


def _cell(value):
    return html.escape(_clean(value)).replace('|', '&#124;').replace('\r', '').replace('\n', '<br>')


def _timing(value):
    return '—' if value is None else f'{value:.4f}'


def write_reports(directory: Path, data: dict):
    rows = data['results']
    counts = Counter(row['status'] for row in rows)
    errors = counts['BLOCKED'] + counts['INTERRUPTED']
    elapsed = sum(row['duration_s'] for row in rows)
    suite = ET.Element('testsuite', name=_clean(data['suite']), tests=str(len(rows)),
                       failures=str(counts['FAIL']), errors=str(errors),
                       skipped=str(counts['SKIP']), time=f'{elapsed:.3f}')
    lines = [
        f"# {_cell(data['suite'])} / {_cell(data['run_id'])}", '',
        ' · '.join(f'{key} {counts[key]}' for key in
                   ('PASS', 'FAIL', 'BLOCKED', 'INTERRUPTED', 'SKIP')), '',
        '| Case | Result | Reused | Seconds | Reason | Metrics | Log |',
        '|---|---|---|---:|---|---|---|',
    ]
    for row in rows:
        status = row['status']
        reason = row.get('reason') or ''
        reused = 'yes' if row['reused'] else 'no'
        seconds = f"{row['duration_s']:.3f}"
        values = row['metrics']
        if row['id'] == 'device.playback-trace':
            values = {k: v for k, v in values.items() if k.startswith('media3_') or k == 'peak_rss_kb'}
        metrics = json.dumps(values, sort_keys=True, ensure_ascii=False) if values else ''
        log = row.get('log') or ''
        cells = [row['id'], status, reused, seconds, reason, metrics, log]
        lines.append('| ' + ' | '.join(map(_cell, cells)) + ' |')
        case = ET.SubElement(suite, 'testcase', name=_clean(row['id']),
                             classname=suite.get('name'), time=seconds)
        if status != 'PASS':
            tag = {'FAIL': 'failure', 'SKIP': 'skipped', 'BLOCKED': 'error',
                   'INTERRUPTED': 'error'}[status]
            ET.SubElement(case, tag, type=status, message=_clean(reason or status))
        ET.SubElement(case, 'system-out').text = _clean(
            f"reused={reused}\nfingerprint={row['fingerprint']}\nlog={log}\nmetrics={metrics}")
    for row in rows:
        if row['id'] != 'device.playback-trace' or row['status'] != 'PASS':
            continue
        values = row['metrics']
        if 'window_ms' not in values:
            continue
        lines.extend(['', '## Playback trace', '',
                      f"Window {values['window_ms']:.1f} ms · [Perfetto](metrics/playback.perfetto-trace)", '',
                      '| Section | Calls | P50 (ms) | P95 (ms) |', '|---|---:|---:|---:|'])
        for key in sorted(k for k in values if k.endswith('_p50_ms')):
            name = key[:-7]
            lines.append(f"| {_cell(name)} | {values[name + '_count']} | {_timing(values[key])} | "
                         f"{_timing(values[name + '_p95_ms'])} |")
        if values.get('workGap_max_ms') is not None:
            lines.extend(['', f"Longest gap between playback work calls: {values['workGap_max_ms']:.4f} ms."])
        if 'drop_events' in row:
            events = row['drop_events']
            lines.extend(['', f"Drop counter updates: {len(events)}. "
                          "Times are relative to the playback window."])
            if events:
                lines.extend(['', '| Time (ms) | Input drops | Decoder drops | Previous post (ms) | '
                              'Lock within post (ms) | Gap after post (ms) | Output wait so far (ms) | '
                              'Longest work gap (ms) | Total work gaps (ms) |',
                              '|---:|---:|---:|---:|---:|---:|---:|---:|---:|'])
                for event in events:
                    lines.append(f"| {_timing(event['at_ms'])} | {event['inputs']} | {event['decoder']} | "
                                 f"{_timing(event['post_ms'])} | {_timing(event['lock_ms'])} | "
                                 f"{_timing(event['gap_ms'])} | {_timing(event.get('output_wait_ms'))} | "
                                 f"{_timing(event.get('work_gap_max_ms'))} | "
                                 f"{_timing(event.get('work_gap_total_ms'))} |")
    lines.extend(['', '## Environment', ''])
    for key, value in sorted(data['environment'].items()):
        lines.append(f'- {_cell(key)} = {_cell(json.dumps(value, sort_keys=True, ensure_ascii=False))}')
    (directory / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    ET.ElementTree(suite).write(directory / 'junit.xml', encoding='utf-8', xml_declaration=True)
