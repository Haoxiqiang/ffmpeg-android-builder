"""Check experimental profile selection and isolation without a toolchain."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import profile_analysis as analysis
import profile_device


class ProfileAnalysisTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.plans = analysis.plans(analysis.ROOT)

    def test_capabilities(self):
        selected = {name: plan['components'] for name, plan in self.plans.items()}
        self.assertEqual(selected['remux-only']['decoder'], '')
        self.assertEqual(selected['remux-only']['encoder'], '')
        self.assertIn('mp4', selected['remux-only']['muxer'])
        self.assertEqual(selected['audio-transcode']['encoder'], 'aac')
        self.assertIn('opus', selected['audio-transcode']['decoder'])
        self.assertNotIn('h264', selected['audio-transcode']['decoder'])
        self.assertEqual(selected['player']['decoder'], 'aac,h264')
        self.assertEqual(selected['player']['muxer'], '')
        for profile in selected.values():
            self.assertEqual(set(profile['protocol'].split(',')), {'file', 'pipe', 'fd'})

    def test_private_configuration_and_disposable_sources(self):
        source = self.root / 'ffmpeg-9.1'
        source.mkdir()
        (source / 'configure').write_text('original')
        original = (analysis.ROOT / 'config/profiles.sh').read_bytes()
        work = self.root / 'temporary'
        plan = self.plans['player']
        analysis.stage(analysis.ROOT, work, source, plan)
        flags = subprocess.check_output(
            ['bash', '-ec', 'source config/profiles.sh; echo "$CLOAK_REMUX_MIN_CONFIGURATION_FLAGS"'],
            cwd=work, text=True)
        self.assertEqual(flags.split(), plan['flags'])
        self.assertEqual((analysis.ROOT / 'config/profiles.sh').read_bytes(), original)
        (work / 'sources/ffmpeg/ffmpeg-9.1/configure').write_text('modified')
        self.assertEqual((source / 'configure').read_text(), 'original')
        with self.assertRaises(FileExistsError):
            analysis.stage(analysis.ROOT, work, source, plan)

    def test_headers_reject_missing_and_unexpected_features(self):
        config = self.root / 'config.h'
        config.write_text('#define CONFIG_NETWORK 0\n#define CONFIG_VULKAN 0\n#define CONFIG_GPL 0\n'
                          '#define CONFIG_FFMPEG 1\n#define CONFIG_SWSCALE 1\n#define CONFIG_SWRESAMPLE 1\n')
        expected = self.plans['player']['components']
        flags = ('AAC_PARSER H264_PARSER AAC_DECODER H264_DECODER FILE_PROTOCOL PIPE_PROTOCOL '
                 'FD_PROTOCOL MOV_DEMUXER AFORMAT_FILTER ALPHAMERGE_FILTER ANULL_FILTER ATRIM_FILTER '
                 'CROP_FILTER FORMAT_FILTER HFLIP_FILTER NULL_FILTER ROTATE_FILTER TRANSPOSE_FILTER '
                 'TRIM_FILTER VFLIP_FILTER').split()
        components = self.root / 'config_components.h'
        for change in [flags, flags[1:], flags + ['AAC_ENCODER'], flags + ['HTTP_PROTOCOL']]:
            components.write_text(''.join(f'#define CONFIG_{s} 1\n' for s in change))
            if change == flags:
                self.assertEqual(analysis.verify_headers(self.root, expected), sorted(flags))
            else:
                with self.assertRaises(ValueError):
                    analysis.verify_headers(self.root, expected)
        config.write_text(config.read_text().replace('NETWORK 0', 'NETWORK 1'))
        with self.assertRaisesRegex(ValueError, 'NETWORK'):
            analysis.verify_headers(self.root, expected)

    def test_workload_rejects_stale_or_swapped_variant(self):
        name = 'player'
        folder = self.root / name
        folder.mkdir()
        plan = self.plans[name]
        binary = folder / 'libffmpeg.so'
        binary.write_bytes(b'core')
        info = dict(abi='arm64-v8a', androidApi=26, profile=analysis.MIN, externalLibraries=[],
                    profileFlags=plan['base'] + plan['flags'], sha256=profile_device.sha(binary),
                    sizeBytes=4)
        manifest = folder / 'manifest.json'
        manifest.write_text(json.dumps(info))
        report = dict(complete=True, abi='arm64-v8a', api=26, plans=self.plans,
                      variants={name: dict(size_bytes=4, sha256=info['sha256'], components=['AAC_DECODER'])})
        with patch.object(profile_device, 'verify_headers', return_value=['AAC_DECODER']):
            self.assertEqual(profile_device.validate(self.root, name, report), info)
            for change in [dict(complete=False), dict(abi='x86_64'), dict(api=27)]:
                with self.assertRaises(ValueError):
                    profile_device.validate(self.root, name, {**report, **change})
            binary.write_bytes(b'edit')
            with self.assertRaises(ValueError):
                profile_device.validate(self.root, name, report)
            binary.write_bytes(b'core')
            manifest.write_text(json.dumps({**info, 'profileFlags': self.plans['remux-only']['flags']}))
            with self.assertRaises(ValueError):
                profile_device.validate(self.root, name, report)

    def test_manifest_cannot_mask_wrong_binary(self):
        folder = self.root / 'output/android/arm64-v8a'
        folder.mkdir(parents=True)
        plan = self.plans['remux-only']
        manifest = dict(abi='arm64-v8a', androidApi=26, profile=analysis.MIN, externalLibraries=[],
                        profileFlags=plan['base'] + plan['flags'], sha256='0' * 64, sizeBytes=4)
        (folder / 'manifest.json').write_text(json.dumps(manifest))
        (folder / 'libffmpeg.so').write_bytes(b'test')
        with patch.object(subprocess, 'run'), self.assertRaisesRegex(ValueError, 'checksum'):
            analysis.measure(self.root, self.root, plan, 'arm64-v8a', 26)
