"""Measure Android core link strategies without replacing the installed SDK."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

sys.dont_write_bytecode = True
from cases import ABIS, ROOT, sha
from link_map import summarize


def symbols(tools, binary, mode):
    output = subprocess.check_output([tools / 'llvm-nm', '-D', '--format=just-symbols',
                                      '--' + mode + '-only', binary], text=True)
    return {line.split('@')[0] for line in output.splitlines() if line}


def check_elf(tools, binary, abi, log, bridge=False):
    env = dict(os.environ, BASE_DIR=str(ROOT), LLVM_READELF=str(tools / 'llvm-readelf'),
               ANDROID_NDK_HOME=str(tools.parents[4]))
    subprocess.run([ROOT / 'tools/verify/elf.sh', binary, abi, *(['--media3'] if bridge else [])],
                   env=env, stdout=log, stderr=subprocess.STDOUT, check=True)


def analyze(abi, dest, log):
    native = ROOT / 'output/android' / abi
    core = native / 'libffmpeg.so'
    bridge = ROOT / 'android/ffmpeg-media3/build/bridge' / abi / 'libffmpeg_media3.so'
    info = json.loads((native / 'manifest.json').read_text())
    ndk = Path(info['ndk'])
    tools, = (ndk / 'toolchains/llvm/prebuilt').glob('*/bin')
    family = ROOT / 'build/ffmpeg-static'
    install = family / abi
    external = ROOT / 'build/external' / abi
    if (info['abi'] != abi or info['sha256'] != sha(core)
            or (install / '.inputs').read_text().strip() != info['cacheKey']):
        raise ValueError('Native output and FFmpeg install must match the ABI manifest')
    for directory in (install, external):
        subprocess.run(['shasum', '-a', '256', '-c', directory / '.checksums'],
                       cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    check_elf(tools, core, abi, log)
    check_elf(tools, bridge, abi, log, bridge=True)
    exported = symbols(tools, core, 'defined')
    imports = symbols(tools, bridge, 'undefined')
    roots = imports & exported
    missing = {name for name in imports - roots if name.startswith(('av', 'swr_', 'sws_'))}
    if missing or not roots:
        raise ValueError(f'Bridge and core symbols do not match: {sorted(missing)}')
    roots_file = dest / 'roots.txt'
    roots_file.write_text(''.join(name + '\n' for name in sorted(roots)))
    required = roots | {s for s in exported if s.startswith('Java_')} | {
        'JNI_OnLoad', 'ffmpeg_android_wrapper_version'}
    result = dict(abi=abi, profile=info['profile'], api=info['androidApi'], ndk=info['ndkVersion'],
                  core_sha256=info['sha256'], bridge_sha256=sha(bridge), required=sorted(required),
                  variants={})
    for name in ('whole', 'compact', 'selective', 'selective-compact'):
        link_map = dest / (name + '.map')
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            command = ['cmake', '-G', 'Ninja', '-S', ROOT / 'cmake/ffmpeg-shared', '-B', tmp,
                       f'-DCMAKE_TOOLCHAIN_FILE={ndk}/build/cmake/android.toolchain.cmake',
                       f'-DANDROID_ABI={abi}', f'-DANDROID_PLATFORM=android-{info["androidApi"]}',
                       f'-DFFMPEG_STATIC_ROOT={install}', f'-DFFMPEG_BUILD_DIR={family}/build/{abi}',
                       f'-DFFMPEG_SOURCE_DIR={info["sourceDir"]}', f'-DFFMPEG_EXTERNAL_ROOT={external}',
                       f'-DFFMPEG_LINK_MAP={link_map}', f'-DFFMPEG_ASM_MODE={info["assembly"]}',
                       f'-DFFMPEG_THIN_LTO={info["thinLto"]}', f'-DFFMPEG_COMPACT_JNI={"compact" in name}']
            if name.startswith('selective'):
                command.append(f'-DFFMPEG_ANALYSIS_ROOTS={roots_file}')
            binary = Path(tmp) / 'libffmpeg.so'
            for args in (command, ['cmake', '--build', tmp, '--parallel', '2'],
                         [tools / 'llvm-strip', '--strip-unneeded', binary]):
                subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True)
            check_elf(tools, binary, abi, log)
            defined = symbols(tools, binary, 'defined')
            if required - defined:
                raise ValueError(f'{name}: missing required symbols {sorted(required - defined)}')
            if name == 'whole':
                baseline = defined
            result['variants'][name] = dict(size_bytes=binary.stat().st_size, exports=len(defined),
                                            lost_symbols=sorted(baseline - defined), **summarize(link_map))
            print(name, binary.stat().st_size, 'bytes,', len(baseline - defined), 'lost symbols', flush=True)
    if sha(core) != info['sha256'] or sha(bridge) != result['bridge_sha256']:
        raise ValueError('SDK changed during link analysis')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--abi', default='arm64-v8a', choices=ABIS)
    args = parser.parse_args()
    directory = ROOT / 'stats/link-analysis' / uuid.uuid4().hex
    directory.mkdir(parents=True)
    print(directory, flush=True)
    try:
        with (directory / 'build.log').open('w') as log:
            result = analyze(args.abi, directory, log)
        (directory / 'summary.json').write_text(json.dumps(result, indent=2) + '\n')
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Link analysis failed: {error} (see {directory}/build.log)')
