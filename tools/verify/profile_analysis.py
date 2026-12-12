"""Compare native feature sets in disposable builds. No SDK profile is changed."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
MIN = 'cloak-remux-min'
# Overrides may only remove features already requested by the minimum profile.
OVERRIDES = {
    MIN: {},
    'remux-only': dict(decoder='', encoder='', filter=''),
    'audio-transcode': dict(demuxer='aac,ac3,eac3,matroska,mov,mp3', parser='aac,ac3,mpegaudio,opus',
                            decoder='aac,ac3,eac3,mp3,opus', bsf='aac_adtstoasc'),
    'player': dict(demuxer='mov', muxer='', parser='aac,h264', decoder='aac,h264',
                   bsf='', encoder='', filter=''),
}
KINDS = ('protocol', 'demuxer', 'muxer', 'parser', 'decoder', 'bsf', 'encoder', 'filter')


def plans(root):
    values = subprocess.check_output(
        ['bash', '-eu', '-c', 'source config/profiles.sh; printf "%s\\n" '
         '"$CLOAK_REMUX_BASE_CONFIGURATION_FLAGS" "$CLOAK_REMUX_MIN_CONFIGURATION_FLAGS"'],
        cwd=root, text=True).splitlines()
    base, minimum = (line.split() for line in values)
    settings = dict(flag[9:].split('=') for flag in minimum if flag.startswith('--enable-') and '=' in flag)
    common = [flag for flag in minimum if '=' not in flag]
    if set(settings) != set(KINDS) or not {'--disable-everything', '--disable-network'} <= set(common):
        raise ValueError('Review minimum profile before comparing configurations')
    result = {}
    for name, changes in OVERRIDES.items():
        for kind, value in changes.items():
            if value and not set(value.split(',')) <= set(settings[kind].split(',')):
                raise ValueError(f'{name} requests extra {kind} features')
        selected = {**settings, **changes}
        flags = common + [f'--enable-{k}={v}' for k, v in selected.items() if v]
        result[name] = dict(base=base, flags=flags, components=selected)
    if result[MIN]['flags'] != minimum:
        raise ValueError('Minimum flags changed order or contain duplicates')
    return result


def verify_headers(tree, selected):
    config = dict(re.findall(r'^#define CONFIG_(\w+) ([01])$', (tree / 'config.h').read_text(), re.M))
    for key, value in dict(NETWORK='0', VULKAN='0', GPL='0', FFMPEG='1', SWRESAMPLE='1', SWSCALE='1').items():
        if config.get(key) != value:
            raise ValueError(f'Expected CONFIG_{key}={value}')
    enabled = set(re.findall(r'^#define CONFIG_(\w+) 1$', (tree / 'config_components.h').read_text(), re.M))
    actual = {s for s in enabled if s.endswith(tuple('_' + k.upper() for k in KINDS))}
    expected = {f'{v}_{k}'.upper() for k, values in selected.items() for v in values.split(',') if v}
    # FFmpeg CLI and MOV muxer pull in these dependencies in FFmpeg 9.1.
    expected.update(f'{f}_FILTER' for f in 'AFORMAT ALPHAMERGE ANULL ATRIM CROP FORMAT HFLIP NULL ROTATE TRANSPOSE TRIM VFLIP'.split())
    if 'MOV_MUXER' in expected:
        expected.add('VP9_SUPERFRAME_BSF')
    if actual != expected:
        raise ValueError(f'Missing {sorted(expected - actual)}, unexpected {sorted(actual - expected)}')
    return sorted(actual)


def cached_source(root):
    version = re.search(r'^FFMPEG_VERSION=(\d+(?:\.\d+)+)$', (root / 'config/versions.sh').read_text(), re.M)
    if not version:
        raise ValueError('Expected a pinned FFmpeg release')
    source = root / 'sources/ffmpeg' / ('ffmpeg-' + version[1])
    hashes = (root / 'config/archive-sha256.txt').read_text()
    digest = (source / '.archive-sha256').read_text().strip()
    if (not re.fullmatch('[a-f0-9]{64}', digest)
            or [digest, source.name + '.tar.bz2'] not in [line.split() for line in hashes.splitlines()]
            or not (source / 'configure').is_file() or not (source / 'fftools/ffmpeg.c').is_file()):
        raise ValueError('Prepare the pinned FFmpeg source cache with build.sh first')
    return source


def stage(root, work, source, plan):
    # Never hardlink the source tree: build.sh can run distclean in it.
    work.mkdir()
    for folder in ('cmake', 'scripts', 'config'):
        shutil.copytree(root / folder, work / folder)
    shutil.copy2(root / 'build.sh', work)
    (work / 'tools/verify').mkdir(parents=True)
    shutil.copy2(root / 'tools/verify/elf.sh', work / 'tools/verify')
    shutil.copytree(source, work / 'sources/ffmpeg' / source.name)
    with (work / 'config/profiles.sh').open('a') as stream:
        stream.write('\nCLOAK_REMUX_MIN_CONFIGURATION_FLAGS=' + shlex.quote(' ' + ' '.join(plan['flags'])) + '\n')


def measure(work, folder, plan, abi, api):
    command = ['./build.sh', '--profile=' + MIN, '-abis=' + abi, f'-android={api}', '--jobs=2']
    with (folder / 'build.log').open('w') as log:
        subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=7200)
    native = work / 'output/android' / abi
    manifest = json.loads((native / 'manifest.json').read_text())
    binary = native / 'libffmpeg.so'
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    if (manifest['abi'] != abi or manifest['androidApi'] != api or manifest['profile'] != MIN
            or manifest['profileFlags'] != plan['base'] + plan['flags'] or manifest['externalLibraries']
            or digest != manifest['sha256'] or binary.stat().st_size != manifest['sizeBytes']):
        raise ValueError('Native configuration or checksum mismatch')
    tree = work / 'build/ffmpeg-static/build' / abi
    for path in (tree / 'config.h', tree / 'config_components.h', native / 'manifest.json', binary):
        shutil.copy2(path, folder)
    return dict(size_bytes=manifest['sizeBytes'], sha256=digest, timings=manifest['timings'],
                components=verify_headers(folder, plan['components']))


def run(abi, api, configs):
    source = cached_source(ROOT)
    dest = ROOT / 'stats/profile-analysis' / uuid.uuid4().hex
    dest.mkdir(parents=True)
    print(dest, flush=True)
    report = dict(abi=abi, api=api, plans=configs, complete=False, variants={})
    summary = dest / 'summary.json'
    for name, plan in configs.items():
        folder = dest / name
        folder.mkdir()
        summary.write_text(json.dumps(report, indent=2) + '\n')
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            work = Path(tmp) / 'src'
            stage(ROOT, work, source, plan)
            row = measure(work, folder, plan, abi, api)
        report['variants'][name] = row
        baseline = report['variants'][MIN]
        row['saved_bytes'] = baseline['size_bytes'] - row['size_bytes']
        row['removed'] = sorted(set(baseline['components']) - set(row['components']))
        print(name, row['size_bytes'], 'bytes', flush=True)
    report['complete'] = True
    summary.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run'))
    parser.add_argument('--abi', choices=('arm64-v8a', 'armeabi-v7a', 'x86_64'), default='arm64-v8a')
    parser.add_argument('--api', type=int, choices=range(26, 37), default=26)
    args = parser.parse_args()
    try:
        configs = plans(ROOT)
        if args.action == 'plan':
            print(json.dumps(dict(abi=args.abi, api=args.api, variants=configs), indent=2))
        else:
            run(args.abi, args.api, configs)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Profile analysis failed: {error}')
