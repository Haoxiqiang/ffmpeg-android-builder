"""Compare acceptance records by stable case ID, never by row order."""
import math


def _numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def compare(before: dict, after: dict) -> str:
    lines = [f"{before['run_id']} -> {after['run_id']}"]
    a, b = before['environment'], after['environment']
    changed = sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or a[k] != b[k])
    comparable = bool(a) and not changed
    if not comparable:
        lines.append('WARNING: environments differ or are missing. Metrics are not comparable.'
                     + (' Changed fields: ' + ', '.join(changed) if changed else ''))
    left, right = ({r['id']: r for r in record['results']} for record in (before, after))
    for name in sorted(left.keys() | right.keys()):
        old, new = left.get(name, {}), right.get(name, {})
        was, now = old.get('status', 'MISSING'), new.get('status', 'MISSING')
        lines.append(f'{name}  {was} -> {now}' + (' (reused)' if new.get('reused') else ''))
        if now not in ('PASS', 'MISSING') and new.get('reason'):
            lines.append('  ' + new['reason'])
        x, y = old.get('metrics', {}), new.get('metrics', {})
        for key in sorted(x.keys() | y.keys()):
            first, last = x.get(key, 'MISSING'), y.get(key, 'MISSING')
            line = f'  {key}  {first} -> {last}'
            if (key == 'media3_dropped_frames' and key in x and key in y
                    and ('media3_rendered_frames' in x) != ('media3_rendered_frames' in y)):
                line += ' (not comparable: batched notifications vs decoder counters)'
            elif (comparable and was == now == 'PASS' and _numeric(first) and _numeric(last)
                    and first != 0):
                line += f' ({(last - first) / abs(first):+.2%})'
            lines.append(line)
    return '\n'.join(lines)
