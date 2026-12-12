import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import candidate


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.release = self.root / '1.2.3'
        self.release.mkdir()
        self.repo = self.root / 'repo'
        self.apk = self.root / 'android/app/build/outputs/apk/debug/app-debug.apk'
        self.apk.parent.mkdir(parents=True)
        self.libs = {}
        for abi in candidate.ABIS:
            core = f'{abi}/libffmpeg.so'
            output = self.root / 'output/android' / core
            output.parent.mkdir(parents=True)
            output.write_bytes(abi.encode())
            self.libs[core] = output.read_bytes()
            self.libs[f'{abi}/libffmpeg_media3.so'] = ('bridge' + abi).encode()
        self.archive(self.apk, self.libs, 'lib/')
        for name in candidate.publications('1.2.3'):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix != '.aar':
                path.write_text(name)
                continue
            so = 'libffmpeg_media3.so' if 'media3' in name else 'libffmpeg.so'
            abis = [abi for abi in candidate.ABIS if name.endswith(f'-{abi}.aar')]
            keys = [f'{abi}/{so}' for abi in abis or candidate.ABIS]
            self.archive(path, {key: self.libs[key] for key in keys}, 'jni/')
        (self.release / 'dependencies.json').write_text(json.dumps(
            dict(sdkVersion='1.2.3', abis=candidate.ABIS)))
        (self.release / 'notices-1.2.3.zip').write_bytes(b'notices')
        self.pack()

    def archive(self, path, entries, prefix):
        with ZipFile(path, 'w') as archive:
            for name, data in entries.items():
                archive.writestr(prefix + name, data)

    def pack(self):
        with ZipFile(self.release / 'maven-1.2.3.zip', 'w') as archive:
            for path in self.repo.rglob('*'):
                if path.is_file():
                    archive.write(path, path.relative_to(self.repo))
                    if path.suffix == '.aar':
                        (self.release / path.name).write_bytes(path.read_bytes())
        self.sums = self.release / 'SHA256SUMS'
        self.sums.write_text(''.join(f'{candidate.file_hash(p)}  {p.name}\n'
                                     for p in self.release.iterdir() if p != self.sums))

    def verify(self):
        return candidate.verify(self.release, self.repo, self.root)

    def test_exact_candidate(self):
        self.assertEqual(self.verify(), candidate.file_hash(self.sums))

    def test_extra_release_file(self):
        (self.release / 'other').touch()
        with self.assertRaisesRegex(ValueError, 'extra'):
            self.verify()

    def test_checksum_set(self):
        valid = self.sums.read_text()
        for invalid in [valid + valid, valid.split('\n', 1)[1], valid + '0' * 64 + '  ../foo\n']:
            self.sums.write_text(invalid)
            with self.assertRaises(ValueError):
                self.verify()
        self.sums.write_text(valid)
        (self.release / 'notices-1.2.3.zip').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
            self.verify()

    def test_repo_mismatch(self):
        next(self.repo.rglob('*.module')).write_text('changed')
        with self.assertRaisesRegex(ValueError, 'Unpacked Maven mismatch'):
            self.verify()

    def test_repacked_split(self):
        split = next(self.repo.rglob('*-x86.aar'))
        self.archive(split, {'x86/libffmpeg.so': b'wrong'}, 'jni/')
        self.pack()
        with self.assertRaisesRegex(ValueError, 'Split AAR'):
            self.verify()

    def test_native_output(self):
        (self.root / 'output/android/x86/libffmpeg.so').write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError, 'Core AAR'):
            self.verify()

    def test_apk_wrong_or_missing_bridge(self):
        self.libs['x86/libffmpeg_media3.so'] = b'wrong'
        self.archive(self.apk, self.libs, 'lib/')
        with self.assertRaisesRegex(ValueError, 'Sample APK'):
            self.verify()
        del self.libs['x86/libffmpeg_media3.so']
        self.archive(self.apk, self.libs, 'lib/')
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.verify()
