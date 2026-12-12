"""Capture Android Perfetto app slices and summarize the steady playback interval."""
from bisect import bisect_right
from collections import defaultdict
from contextlib import contextmanager
import math
import subprocess
import time

APP = 'com.haoxiqiang.ffmpegsample'
STAGES = {'cpu': ('convertRGBA', 'postRGBA'), 'gles': ('copyI420', 'presentGLES')}
COMMON = ('send', 'receive', 'decodeAAC')
WINDOW = 'playbackWindow'


@contextmanager
def capture(serial, folder, deadline):
    if deadline is not None and deadline - time.monotonic() < 65:
        raise ValueError('Not enough time for a 60 s Perfetto recording')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'playback.perfetto-trace'
    command = ['adb', '-s', serial, 'shell', '-T', 'perfetto', '-t', '60s',
               '-b', '16mb', '-a', APP, '-o', '-']
    with path.open('wb') as output, (folder / 'perfetto.log').open('wb') as errors:
        process = subprocess.Popen(command, stdout=output, stderr=errors)
        try:
            yield path
            if process.wait(timeout=65):
                raise ValueError('Perfetto recording failed, see metrics/perfetto.log')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def read_events(path):
    from google.protobuf.message import DecodeError
    from perfetto.protos.perfetto.trace.perfetto_trace_pb2 import Trace

    try:
        trace = Trace.FromString(path.read_bytes())
    except DecodeError as error:
        raise ValueError('Invalid Perfetto recording') from error
    pids, sequences, events = set(), set(), []
    complete = False
    for packet in trace.packet:
        # The first packet on each writer sequence can carry a discontinuity flag.
        seq = packet.trusted_packet_sequence_id
        if packet.previous_packet_dropped and seq in sequences:
            raise ValueError('Perfetto packet loss')
        sequences.add(seq)
        if packet.HasField('trace_stats'):
            stats = packet.trace_stats
            if (stats.chunks_discarded or stats.invalid_packets or stats.flushes_failed
                    or stats.patches_discarded
                    or any(b.chunks_overwritten or b.chunks_discarded or b.trace_writer_packet_loss
                           for b in stats.buffer_stats)):
                raise ValueError('Perfetto trace buffer loss')
            complete = bool(stats.buffer_stats and stats.flushes_succeeded)
        if packet.ftrace_events.lost_events or packet.ftrace_events.error or any(
                c.overrun or c.commit_overrun or c.dropped_events for c in packet.ftrace_stats.cpu_stats):
            raise ValueError('Kernel trace events lost')
        for process in packet.process_tree.processes:
            if process.cmdline and process.cmdline[0] == APP:
                pids.add(process.pid)
        for event in packet.ftrace_events.event:
            if event.HasField('print'):
                events.append((event.timestamp, event.pid, event.print.buf.rstrip()))
    if not complete or not pids:
        raise ValueError('Missing trace statistics or sample process')
    return slices(events, pids)


def slices(events, pids):
    # Ftrace bundles are per CPU. A thread can migrate between a begin and end.
    stacks, spans = defaultdict(list), []
    work = defaultdict(list)
    presentations = []
    for ts, tid, line in sorted(events, key=lambda event: event[0]):
        tag, _, rest = line.partition('|')
        pid, _, name = rest.partition('|')
        if tag == 'B' and pid.isdigit():
            stacks[tid].append((int(pid), name, ts))
        elif tag == 'E' and stacks[tid]:
            owner, label, start = stacks[tid].pop()
            if owner in pids and label.startswith('ffmpeg.'):
                spans.append((owner, label[7:], start, ts))
                if label in ('ffmpeg.postRGBA', 'ffmpeg.presentGLES') or label.startswith('ffmpeg.drop:'):
                    presentations.append((owner, tid, start, ts))
            elif owner in pids and label == 'doSomeWork':
                work[owner, tid].append((owner, label, start, ts))
    # A pending buffer wait can be terminated by app teardown after the window.
    if any(pid in pids and name == 'ffmpeg.' + WINDOW for stack in stacks.values()
           for pid, name, _ in stack):
        raise ValueError('Incomplete FFmpeg trace slice')
    # The same process can host multiple ExoPlayers. Avoid mixing their work loops.
    windows = [s for s in spans if s[1] == WINDOW]
    if len(windows) == 1:
        owner, _, begin, end = windows[0]
        tids = {tid for pid, tid, start, stop in presentations
                if pid == owner and begin <= start <= stop <= end}
        if len(tids) == 1:
            spans.extend(work[owner, next(iter(tids))])
    return spans


def drop_events(sections, presentation, begin, expected, work=()):
    """Match counter updates with the last completed presentation, without implying causality."""
    rows = []
    previous = lock = pending_lock = None
    # The decoder worker waits independently of the render thread.
    waits = sorted((start, stop) for name, start, stop in sections if name == 'waitForBuffer')
    starts = [start for start, _ in waits]
    work_starts = [start for start, _ in work]
    total = 0
    for name, start, stop in sorted(sections, key=lambda s: s[2]):
        if name == 'lockWindow':
            pending_lock = (start, stop)
        elif name == presentation:
            previous = (start, stop)
            lock = None
            if pending_lock and start <= pending_lock[0] <= pending_lock[1] <= stop:
                lock = (pending_lock[1] - pending_lock[0]) / 1e6
            pending_lock = None
        elif name.startswith('drop:'):
            fields = name.split(':')[1:]
            if len(fields) != 2 or not all(v.isdecimal() for v in fields):
                raise ValueError('Invalid drop marker')
            inputs, decoded = map(int, fields)
            total += inputs + decoded
            if previous and previous[1] > start:
                raise ValueError('Overlapping presentation and drop')
            index = bisect_right(starts, start) - 1
            waiting = index >= 0 and start < waits[index][1]
            rows.append(dict(at_ms=(start - begin) / 1e6, inputs=inputs, decoder=decoded,
                             output_wait_ms=(start - starts[index]) / 1e6 if waiting else None,
                             gap_ms=(start - previous[1]) / 1e6 if previous else None,
                             post_ms=(previous[1] - previous[0]) / 1e6 if previous else None,
                             lock_ms=lock))
            if previous and work:
                first = bisect_right(work_starts, previous[0]) - 1
                last = bisect_right(work_starts, start) - 1
                # Require both calls to be nested in complete work slices.
                if (0 <= first <= last and previous[1] <= work[first][1] and stop <= work[last][1]):
                    gaps = [work[i][0] - work[i - 1][1] for i in range(first + 1, last + 1)]
                    rows[-1]['work_gap_max_ms'] = max(gaps, default=0) / 1e6
                    rows[-1]['work_gap_total_ms'] = sum(gaps) / 1e6
    if total != expected:
        raise ValueError(f'Trace drops ({total}) disagree with Media3 ({expected})')
    return rows


def summarize(spans, renderer, rendered, rotated=False, dropped=None):
    windows = [s for s in spans if s[1] == WINDOW]
    if len(windows) != 1 or windows[0][3] - windows[0][2] < 30_000_000_000:
        raise ValueError('Expected one complete 30 s playback window')
    pid, _, begin, end = windows[0]
    stages = STAGES[renderer]
    other = STAGES['gles' if renderer == 'cpu' else 'cpu']
    copy = 'rotateRGBA' if rotated else 'copyRGBA'
    window_stages = ('lockWindow', copy, 'unlockAndPost') if renderer == 'cpu' else ()
    samples = {name: [] for name in (*COMMON, *stages, *window_stages, 'waitForBuffer')}
    sections, work = [], []
    for owner, name, start, stop in spans:
        if owner != pid or not begin <= start <= stop <= end:
            continue
        if name in ('lockWindow', 'copyRGBA', 'rotateRGBA', 'unlockAndPost') and name not in window_stages:
            raise ValueError('Unexpected window copy path')
        if name in other:
            raise ValueError('Mixed renderer paths')
        if name in samples:
            samples[name].append(stop - start)
        if name == 'doSomeWork':
            work.append((start, stop))
        elif name in (stages[1], 'lockWindow', 'waitForBuffer') or name.startswith('drop:'):
            sections.append((name, start, stop))
    if any(not samples[name] for name in (*COMMON, *stages)):
        raise ValueError('Missing decoder or renderer samples')
    # Media3 reads counters just inside the window, one frame can straddle either edge.
    if rendered <= 0 or abs(len(samples[stages[1]]) - rendered) > 2:
        raise ValueError('Trace presentation count disagrees with Media3')
    if any(len(samples[name]) < rendered - 2 for name in (*COMMON, stages[0])):
        raise ValueError('Too few decoder or conversion samples for the 30 fps fixture')
    for name in window_stages:
        if not samples[name] or abs(len(samples[name]) - rendered) > 2:
            raise ValueError('Window stage count disagrees with Media3: ' + name)
    metrics = {'window_ms': (end - begin) / 1e6}
    if work:
        work.sort()
        gaps = [right[0] - left[1] for left, right in zip(work, work[1:])]
        if any(gap < 0 for gap in gaps):
            raise ValueError('Overlapping playback work slices')
        samples['doSomeWork'] = [stop - start for start, stop in work]
        samples['workGap'] = gaps
        metrics['workGap_max_ms'] = max(gaps) / 1e6 if gaps else None
    if dropped is not None:
        metrics['drop_events'] = drop_events(sections, stages[1], begin, dropped, work)
    for name, values in samples.items():
        ordered = sorted(values)
        metrics[name + '_count'] = len(ordered)
        for pct in (50, 95):
            key = f'{name}_p{pct}_ms'
            metrics[key] = ordered[math.ceil(len(ordered) * pct / 100) - 1] / 1e6 if ordered else None
    return metrics
