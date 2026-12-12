#!/usr/bin/env python3
"""Generate a local SDR playback matrix with host FFmpeg and verify it with ffprobe."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

OUTPUT = Path(__file__).resolve().parents[2] / 'stats/playback-fixtures'
SECONDS = 4


def matrix():
    for height, width, kbps in [(480, 854, 800), (720, 1280, 2500), (1080, 1920, 5000)]:
        for fps in (24, 30, 60):
            clip = dict(id=f'{height}p{fps}', width=width, height=height, fps=fps,
                       target_kbps=kbps, gop=fps, vfr=False, rotation=0, color_range='tv')
            if clip['id'] == '720p30':
                standard = clip
            yield clip
    for label, change in [
            ('vfr', dict(vfr=True)), ('rotate90', dict(rotation=90)),
            ('full', dict(color_range='pc')), ('long-gop', dict(gop=120)),
            ('low', dict(target_kbps=500))]:
        yield {**standard, 'id': '720p30-' + label, **change}


def encode(clip, path):
    # Alternate 30 and 15 fps segments, retaining the original timestamps.
    filters = [r'select=not(mod(trunc(t)\,2)*mod(n\,2))'] if clip['vfr'] else []
    filters.append('scale=in_color_matrix=bt601:out_color_matrix=bt709:in_range=tv:out_range='
                   + clip['color_range'])
    filters.append('setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709')
    tool = ['ffmpeg', '-nostdin', '-v', 'error', '-y']
    mux = ['-fflags', '+bitexact', '-movflags', '+faststart']
    raw = path.with_suffix('.source.mp4') if clip['rotation'] else path
    subprocess.run(tool + [
        '-f', 'lavfi', '-i', f"testsrc2=size={clip['width']}x{clip['height']}:rate={clip['fps']}:d={SECONDS}",
        '-f', 'lavfi', '-i', f'sine=frequency=880:sample_rate=48000:d={SECONDS}',
        '-vf', ','.join(filters), '-fps_mode', 'vfr', '-c:v', 'libx264', '-preset', 'veryfast',
        '-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709',
        '-color_trc', 'bt709', '-color_range', clip['color_range'], '-threads:v', '1',
        '-b:v', f"{clip['target_kbps']}k", '-g', str(clip['gop']), '-sc_threshold', '0',
        '-bf', '2', '-x264-params', 'b-adapt=0:open-gop=0', '-c:a', 'aac',
        '-profile:a', 'aac_low', '-ac', '2', '-b:a', '128k', '-flags:a', '+bitexact',
        *mux, str(raw)], check=True)
    if clip['rotation']:
        subprocess.run(tool + ['-display_rotation', str(clip['rotation']), '-i', str(raw),
                               '-c', 'copy', *mux, str(path)], check=True)


def inspect(clip, path):
    data = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-of', 'json', '-show_entries',
        'stream:stream_side_data=rotation:format=duration:packet=stream_index,pts,flags', str(path)]))
    video, audio = data['streams']
    packets = sorted((int(p['pts']), p['flags']) for p in data['packets']
                     if p['stream_index'] == video['index'])
    deltas = {b[0] - a[0] for a, b in zip(packets, packets[1:])}
    keys = [i for i, (_, flags) in enumerate(packets) if 'K' in flags]
    rotation = next((s['rotation'] for s in video.get('side_data_list', []) if 'rotation' in s), 0)
    duration = round(float(data['format']['duration']) * 1000)
    frames = SECONDS * clip['fps'] * 3 // 4 if clip['vfr'] else SECONDS * clip['fps']
    if not (video['codec_name'] == 'h264' and video['has_b_frames'] > 0
            and video['pix_fmt'] in ('yuv420p', 'yuvj420p') and video['color_transfer'] == 'bt709'
            and all(video[k] == clip[k] for k in ('width', 'height', 'color_range'))
            and audio['codec_name'] == 'aac' and audio['profile'] == 'LC'
            and audio['sample_rate'] == '48000' and audio['channels'] == 2
            and abs(duration - SECONDS * 1000) <= 50 and rotation == clip['rotation']
            and len(packets) == frames and keys == list(range(0, frames, clip['gop']))
            and Fraction(video['r_frame_rate']) == clip['fps']
            and len(deltas) == (2 if clip['vfr'] else 1)):
        raise ValueError(f'Unexpected stream, cadence or keyframes in {path.name}')
    return dict(clip, file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                duration_ms=duration, frames=frames, bit_rate=int(video['bit_rate']),
                avg_frame_rate=video['avg_frame_rate'], keyframes=keys, pix_fmt=video['pix_fmt'])


def main():
    cases = {c['id']: c for c in matrix()}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'generate'])
    parser.add_argument('--case', choices=cases, action='append', help='Generate only these cases')
    args = parser.parse_args()
    clips = [c for name, c in cases.items() if not args.case or name in args.case]
    manifest = dict(schema=1, clips=clips)
    if args.action == 'plan':
        print(json.dumps(manifest, indent=2))
        return
    for tool in ('ffmpeg', 'ffprobe'):
        manifest[tool] = subprocess.check_output([tool, '-version'], text=True).splitlines()[0]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp:
        for i, clip in enumerate(clips):
            path = Path(tmp) / (clip['id'] + '.mp4')
            encode(clip, path)
            clips[i] = inspect(clip, path)
            print(path.name, clips[i]['sha256'], flush=True)
        report = Path(tmp) / 'manifest.json'
        report.write_text(json.dumps(manifest, indent=2) + '\n')
        for clip in clips:
            (Path(tmp) / clip['file']).replace(OUTPUT / clip['file'])
        report.replace(OUTPUT / report.name)


if __name__ == '__main__':
    main()
