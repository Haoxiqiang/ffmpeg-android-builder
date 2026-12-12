"""Build a disposable debug app for one measured FFmpeg subset and run its workload."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
from cases import ROOT, ABIS, sha
from profile_analysis import MIN, OVERRIDES, plans, verify_headers


def validate(directory, name, report):
    abi, api = report['abi'], report['api']
    if not report['complete'] or abi not in ABIS or type(api) is not int or not 26 <= api <= 36:
        raise ValueError('Incomplete profile analysis or invalid target')
    plan = plans(ROOT)[name]
    folder = directory / name
    meta = json.loads((folder / 'manifest.json').read_text())
    row = report['variants'][name]
    if (report['plans'][name] != plan or meta['abi'] != abi or meta['androidApi'] != api or meta['profile'] != MIN
            or meta['profileFlags'] != plan['base'] + plan['flags'] or meta['externalLibraries']
            or meta['sizeBytes'] != row['size_bytes'] or meta['sizeBytes'] != (folder / 'libffmpeg.so').stat().st_size
            or meta['sha256'] != row['sha256'] or meta['sha256'] != sha(folder / 'libffmpeg.so')
            or verify_headers(folder, plan['components']) != row['components']):
        raise ValueError(f'Mismatched {name} configuration or binary')
    return meta


def run(args):
    directory = args.report.resolve()
    report = json.loads((directory / 'summary.json').read_text())
    meta = validate(directory, args.variant, report)
    base = validate(directory, MIN, report)
    abi, api = meta['abi'], meta['androidApi']
    # The disposable builds retain config headers but discard installed public headers.
    # Use an installation matching the exact control binary from the same experiment.
    sdk = args.sdk_root.resolve()
    reference = sdk / 'output/android' / abi / 'libffmpeg.so'
    if (sha(reference) != base['sha256'] or any(meta[k] != base[k] for k in
            ('sourceSha256', 'ffmpegVersion', 'ndkVersion', 'revision'))):
        raise ValueError('Expected the matching minimum-profile SDK for bridge headers')
    subprocess.run([sys.executable, ROOT / 'tests/native-consumer/check.py', '--root', sdk, abi],
                   check=True, timeout=60)
    # A random path can change the native bridge build ID and invalidate the APK.
    # Exclusive creation prevents concurrent jobs from sharing or deleting a stage.
    work = directory / ('.device-' + args.variant)
    work.mkdir(mode=0o700)
    try:
        ignore = shutil.ignore_patterns('build', '.gradle', '.cxx', '__pycache__', '.git')
        for path in ('android', 'java', 'tools', 'config', 'tests/acceptance'):
            shutil.copytree(ROOT / path, work / path, ignore=ignore)
        dest = work / 'output/android' / abi
        dest.mkdir(parents=True)
        for filename in ('libffmpeg.so', 'manifest.json'):
            shutil.copy2(directory / args.variant / filename, dest / filename)
        if sha(dest / 'libffmpeg.so') != meta['sha256'] or json.loads((dest / 'manifest.json').read_text()) != meta:
            raise ValueError('Profile changed during staging')
        shutil.copytree(sdk / 'build/ffmpeg-static' / abi / 'include',
                        work / 'output/static/include' / abi)
        subprocess.run(['./android/gradlew', '-p', 'android', '--max-workers=2',
                        '-PffmpegPrebuilt=true', '-PffmpegProfile=' + MIN, '-PffmpegAbis=' + abi,
                        f'-PffmpegAndroidApi={api}', ':app:assembleDebug', ':app:assembleDebugAndroidTest'],
                       cwd=work, check=True, timeout=240)
        cmd = [sys.executable, 'tools/verify/run.py', 'run', '--serial', args.serial,
               '--case', 'device.profile-' + args.variant, '--profile', MIN, '--abi', abi,
               '--api', str(api), '--renderer', args.renderer]
        if args.force:
            cmd.append('--force')
        try:
            subprocess.run(cmd, cwd=work, check=True)
        finally:
            for result in (work / 'stats/verification').glob('*'):
                target = ROOT / 'stats/verification' / result.name
                shutil.copytree(result, target)
                print(target / 'report.md')
    finally:
        shutil.rmtree(work)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path, help='directory containing summary.json')
    parser.add_argument('variant', choices=sorted(set(OVERRIDES) - {MIN}))
    parser.add_argument('--sdk-root', type=Path, default=ROOT)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--renderer', choices=['cpu', 'gles'], default='cpu')
    parser.add_argument('--force', action='store_true')
    try:
        run(parser.parse_args())
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'Profile workload failed: {exc}')
