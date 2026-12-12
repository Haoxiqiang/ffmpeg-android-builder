"""Verify that the installed sample's APK carries the native SDK being released."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[2]
ABIS = ('x86', 'x86_64', 'armeabi-v7a', 'arm64-v8a')
CORE = 'ffmpeg-android'
MEDIA = 'ffmpeg-media3'
GROUP = 'com/haoxiqiang/ffmpeg'


def digest(stream):
    hasher = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        hasher.update(chunk)
    return hasher.hexdigest()


def file_hash(path):
    with path.open('rb') as stream:
        return digest(stream)


def exact(names, expected, label):
    actual = set(names)
    if len(names) != len(actual):
        raise ValueError(f'Duplicate entry in {label}')
    if actual != expected:
        raise ValueError(f'{label}: missing {sorted(expected - actual)}, extra {sorted(actual - expected)}')


def files(directory):
    names = []
    for path in directory.rglob('*'):
        if path.is_symlink():
            raise ValueError(f'Unexpected symlink {path}')
        if not path.is_dir():
            names.append(path.relative_to(directory).as_posix())
    return names


def publications(version):
    names = set()
    for module in (CORE, MEDIA):
        stem = f'{GROUP}/{module}/{version}/{module}-{version}'
        names.update(stem + suffix for suffix in ('.aar', '.module', '.pom', '-sources.jar'))
        if module == CORE:
            names.update(f'{stem}-{abi}.aar' for abi in ABIS)
    return names


def check_release(directory, expected):
    exact(files(directory), expected | {'SHA256SUMS'}, directory)
    entries = []
    for line in (directory / 'SHA256SUMS').read_text().splitlines():
        match = re.fullmatch(r'([a-f0-9]{64})  (.+)', line)
        if not match or match[2] not in expected:
            raise ValueError(f'Invalid checksum entry {line!r}')
        if file_hash(directory / match[2]) != match[1]:
            raise ValueError(f'Checksum mismatch for {match[2]}')
        entries.append(match[2])
    exact(entries, expected, 'SHA256SUMS')


def libraries(path, prefix, expected):
    hashes = {}
    with ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.endswith('.so')]
        exact(names, {prefix + name for name in expected}, path)
        for name in expected:
            with archive.open(prefix + name) as stream:
                hashes[name] = digest(stream)
    return hashes


def verify(directory, repo, root=ROOT):
    version = directory.name
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?', version):
        raise ValueError('Expected release directory named after the SDK version')
    maven = publications(version)
    archive_name = f'maven-{version}.zip'
    aars = {Path(name).name for name in maven if name.endswith('.aar')}
    check_release(directory, aars | {archive_name, f'notices-{version}.zip', 'dependencies.json'})
    inventory = json.loads((directory / 'dependencies.json').read_text())
    if not isinstance(inventory, dict) or inventory.get('sdkVersion') != version:
        raise ValueError('Invalid SDK version in dependencies.json')
    exact(inventory['abis'], set(ABIS), 'dependencies.json')
    exact(files(repo), maven, repo)
    with ZipFile(directory / archive_name) as archive:
        exact(archive.namelist(), maven, archive_name)
        for name in sorted(maven):
            with archive.open(name) as stream:
                expected = digest(stream)
            if file_hash(repo / name) != expected:
                raise ValueError(f'Unpacked Maven mismatch for {name}')
            if name.endswith('.aar') and file_hash(directory / Path(name).name) != expected:
                raise ValueError(f'Standalone AAR mismatch for {name}')

    native = {f'{abi}/libffmpeg.so': file_hash(root / 'output/android' / abi / 'libffmpeg.so')
              for abi in ABIS}
    if libraries(directory / f'{CORE}-{version}.aar', 'jni/', native) != native:
        raise ValueError('Core AAR differs from native output')
    for abi in ABIS:
        key = f'{abi}/libffmpeg.so'
        split = libraries(directory / f'{CORE}-{version}-{abi}.aar', 'jni/', [key])
        if split[key] != native[key]:
            raise ValueError(f'Split AAR differs from native output for {abi}')
    native.update(libraries(directory / f'{MEDIA}-{version}.aar', 'jni/',
                            [f'{abi}/libffmpeg_media3.so' for abi in ABIS]))
    apk = root / 'android/app/build/outputs/apk/debug/app-debug.apk'
    packaged = libraries(apk, 'lib/', native)
    for key, expected in native.items():
        if packaged[key] != expected:
            raise ValueError(f'Sample APK differs from release AAR for {key}')
    return file_hash(directory / 'SHA256SUMS')


if __name__ == '__main__':
    try:
        paths = []
        for variable in ('FFMPEG_RELEASE_DIR', 'FFMPEG_RELEASE_REPO'):
            if not os.environ.get(variable):
                raise ValueError(f'Set {variable}')
            paths.append(Path(os.environ[variable]))
        print(f'Candidate PASS SHA256SUMS={verify(*paths)}')
    except (OSError, KeyError, TypeError, ValueError, BadZipFile) as error:
        sys.exit(f'Candidate verification failed: {error}')
