"""Build isolated arm64 variants and run alternating rounds on a physical device."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
from time import monotonic
import uuid

sys.dont_write_bytecode = True
import cases
from run import load, save

ABI = 'arm64-v8a'
NATIVE = Path('output/android') / ABI
FLAGS = {
    'baseline': ['--asm=off'],
    'asm': ['--asm=on'],
    'compact': ['--asm=off', '--compact-jni'],
    'lto': ['--asm=off', '--thin-lto'],
    'compact-lto': ['--asm=off', '--compact-jni', '--thin-lto'],
    'asm-compact-lto': ['--asm=on', '--compact-jni', '--thin-lto'],
}


def protocol(profile, api, rounds):
    names = list(FLAGS)
    builds = {name: ['./build.sh', '--profile=' + profile, '-abis=' + ABI,
                     f'-android={api}', *flags] for name, flags in FLAGS.items()}
    gradle = ['./android/gradlew', '--no-daemon', '-p', 'android', '-PffmpegPrebuilt=true',
              '-PffmpegProfile=' + profile, '-PffmpegAbis=' + ABI, f'-PffmpegAndroidApi={api}',
              ':app:assembleDebug', ':app:assembleDebugAndroidTest']
    benchmark = [sys.executable, 'tools/verify/run.py', 'run', '--suite', 'benchmark',
                 '--profile', profile, '--api', str(api), '--abi', ABI, '--serial', '<serial>']
    order = []
    for n in range(rounds):
        shift = n * 2 % len(names)
        rotated = names[shift:] + names[:shift]
        order.append(rotated[::-1] if n % 2 else rotated)
    return dict(builds=builds, gradle=gradle, benchmark=benchmark, order=order)


def physical(profile, api):
    info = cases.device(dict(suite='benchmark', abi=[ABI], api=api, profile=profile,
                             device_api=None, device_abi=ABI))
    if info['emulator'] or info['abi'] != ABI:
        raise cases.Blocked('Select a physical ARM64 device')
    return info


def conditions():
    try:
        energy = cases.probe('adb', 'shell', 'cat', '/sys/class/power_supply/battery/energy_now')
    except cases.Blocked:
        energy = ''
    result = {'battery_energy_uwh': int(energy) if energy.isdigit() else 'unsupported'}
    for service, fields in [('battery', {'level': 'level', 'temperature_deci_c': 'temperature',
                                         'status': 'status', 'scale': 'scale'}),
                            ('thermalservice', {'thermal_status': 'Thermal Status'})]:
        try:
            raw = cases.probe('adb', 'shell', 'dumpsys', service)
        except cases.Blocked:
            raw = ''
        for key, label in fields.items():
            match = re.search(r'^\s*' + label + r':\s*(-?\d+)\s*$', raw, re.M)
            result[key] = int(match[1]) if match else 'unsupported'
    return result


def invoke(directory, command, log):
    start = monotonic()
    print(log, flush=True)
    with log.open('w') as stream:
        subprocess.run(command, cwd=directory, stdout=stream, stderr=subprocess.STDOUT,
                       check=True, timeout=7200)
    return round(monotonic() - start, 3)


def build_tree(root, work):
    ignore = shutil.ignore_patterns('.gradle', '.cxx', '.git', '__pycache__', 'build')
    for name in ('android', 'cmake', 'config', 'java', 'scripts', 'tools', 'tests/acceptance'):
        shutil.copytree(root / name, work / name, ignore=ignore)
    shutil.copy2(root / 'build.sh', work)
    for source in (root / 'sources/ffmpeg').glob('ffmpeg-[0-9]*'):
        if source.is_dir():
            shutil.copytree(source, work / 'sources/ffmpeg' / source.name, symlinks=True)


def snapshot(work, stage, name, profile, api):
    manifest = load(work / NATIVE / 'manifest.json')
    flags = FLAGS[name]
    actual = (manifest['profile'], manifest['androidApi'], manifest['abi'], manifest['assembly'],
              manifest['compactJni'], manifest['thinLto'])
    expected = (profile, api, ABI, flags[0].split('=')[1], '--compact-jni' in flags,
                '--thin-lto' in flags)
    if actual != expected:
        raise ValueError(f'{name} manifest mismatch {actual}')
    shutil.copytree(work / 'tools/verify', stage / 'tools/verify')
    shutil.copytree(work / 'tests/acceptance', stage / 'tests/acceptance')
    fixtures = load(stage / 'tests/acceptance/fixtures.json')
    for path in (*fixtures, *cases.APKS, NATIVE / 'manifest.json', NATIVE / 'libffmpeg.so'):
        (stage / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(work / path, stage / path)
    so = stage / NATIVE / 'libffmpeg.so'
    if cases.sha(so) != manifest['sha256'] or so.stat().st_size != manifest['sizeBytes']:
        raise ValueError('Broken SO snapshot')
    return dict(sizeBytes=manifest['sizeBytes'], sha256=manifest['sha256'],
                timings=manifest['timings'], cache=manifest['cache'], rounds=[])


def measure(stage, command, number, device):
    records = stage / 'stats/verification'
    old = set(records.glob('*/results.json'))
    before = conditions()
    seconds = invoke(stage, command, stage / f'round-{number}.log')
    after = conditions()
    path, = set(records.glob('*/results.json')) - old
    data = load(path)
    expected = list(cases.expand('benchmark', 'default'))
    if (not data['complete'] or data['environment']['device'] != device
            or [r['id'] for r in data['results']] != expected
            or any(r['status'] != 'PASS' or r['reused'] for r in data['results'])):
        raise ValueError('Incomplete, reused or mismatched benchmark')
    return dict(round=number, run_id=data['run_id'], seconds=seconds, before=before, after=after,
                metrics={r['id']: r['metrics'] for r in data['results']})


def summarize(rounds):
    result = {}
    for case, metrics in rounds[0]['metrics'].items():
        result[case] = {k: median(r['metrics'][case][k] for r in rounds)
                        for k in metrics if all(k in r['metrics'][case] for r in rounds)}
    return result


def run(args, plan):
    os.environ['ANDROID_SERIAL'] = args.serial
    device = physical(args.profile, args.api)
    dest = cases.ROOT / 'stats/variants' / uuid.uuid4().hex
    dest.mkdir(parents=True)
    summary = dict(device=device, protocol=plan, variants={}, complete=False)
    path = dest / 'summary.json'
    save(path, summary)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        build_tree(cases.ROOT, work)
        for name, command in plan['builds'].items():
            stage = dest / name
            stage.mkdir()
            build = invoke(work, command, stage / 'native.log')
            packaging = invoke(work, plan['gradle'], stage / 'gradle.log')
            variant = snapshot(work, stage, name, args.profile, args.api)
            variant.update(build_s=build, packaging_s=packaging)
            summary['variants'][name] = variant
            save(path, summary)
    for number, order in enumerate(plan['order'], 1):
        for name in order:
            if physical(args.profile, args.api) != device:
                raise cases.Blocked('Device changed between measurements')
            sample = measure(dest / name, [*plan['benchmark'][:-1], args.serial], number, device)
            variant = summary['variants'][name]
            variant['rounds'].append(sample)
            variant['medians'] = summarize(variant['rounds'])
            save(path, summary)
    summary['complete'] = True
    save(path, summary)
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'run'])
    parser.add_argument('--serial')
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--profile', choices=['default', 'cloak-remux', 'cloak-remux-min'],
                        default='cloak-remux-min')
    parser.add_argument('--api', type=int, default=26)
    args = parser.parse_args()
    if args.rounds < 3 or not 21 <= args.api <= 36 or (args.profile != 'default' and args.api < 26):
        parser.error('Need at least three rounds and a supported Android API')
    plan = protocol(args.profile, args.api, args.rounds)
    if args.action == 'plan':
        print(json.dumps(plan, indent=2))
    elif not args.serial:
        parser.error('run requires --serial')
    else:
        run(args, plan)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, cases.Blocked) as error:
        sys.exit(f'Variant benchmark stopped: {error}')
