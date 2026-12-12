"""Judge sustained JNI resource growth against reviewed, device-specific runs."""
from statistics import median

RESOURCES = ('native_heap_bytes', 'rss_kb', 'fds', 'threads')
GROWTH = tuple(name + '_growth' for name in RESOURCES)


def _validate(record, keys, minimum=0):
    for key in keys:
        value = record.get(key) if isinstance(record, dict) else None
        # Instrumentation writes integer counts. Reject booleans and floats as well as nulls.
        if type(value) is not int or value < minimum:
            raise ValueError(f'Expected integer {key} >= {minimum}, got {value!r}')


def validate_samples(samples, count, command_step=50):
    if not isinstance(samples, list) or len(samples) != count:
        raise ValueError(f'Expected {count} JNI samples')
    for index, sample in enumerate(samples):
        _validate(sample, ('commands', 'cancel_max_ms'))
        _validate(sample, RESOURCES, minimum=1)
        if sample['commands'] != index * command_step:
            raise ValueError(f'Expected JNI sample at command {index * command_step}')
        if index == 0 and sample['cancel_max_ms'] != 0:
            raise ValueError('Unexpected cancel timing before first command')


def summarize(samples):
    """Return the smallest sustained increase between three 250-command windows."""
    validate_samples(samples, 21)
    result = {'cancel_max_ms': max(row['cancel_max_ms'] for row in samples)}
    # Discard initial state and warmup (commands 1–250). A one-off jump or spike
    # must not look like continuous growth in both consecutive window deltas.
    for name in RESOURCES:
        first, middle, last = (median(row[name] for row in samples[start:start + 5])
                               for start in (6, 11, 16))
        result[name + '_growth'] = max(0, min(middle - first, last - middle))
    return result


def calibrate(runs):
    """Use the worst sustained delta from at least three clean runs as the noise floor."""
    if not isinstance(runs, list) or len(runs) < 3:
        raise ValueError('Expected at least three clean JNI runs')
    for summary in runs:
        _validate(summary, GROWTH + ('cancel_max_ms',))
    return {key: max(run[key] for run in runs) for key in GROWTH}


def regressions(summary, thresholds):
    """Cancellation latency is diagnostic and does not affect the resource gate."""
    _validate(summary, GROWTH + ('cancel_max_ms',))
    _validate(thresholds, GROWTH)
    return [key for key in GROWTH if summary[key] > thresholds[key]]
