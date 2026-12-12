"""Exercise matrix selection and stream checks without a host encoder in CI."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch


TOOL = Path(__file__).resolve().parents[2] / 'tools/verify/playback-fixtures.py'
fixtures = runpy.run_path(str(TOOL))


class PlaybackFixtures(unittest.TestCase):
    def plan(self, *args):
        return json.loads(subprocess.check_output(
            [sys.executable, str(TOOL), 'plan', *args]))['clips']

    def test_coverage(self):
        cases = {clip['id']: clip for clip in self.plan()}
        for height in (480, 720, 1080):
            for fps in (24, 30, 60):
                clip = cases[f'{height}p{fps}']
                self.assertEqual((clip['height'], clip['fps']), (height, fps))
        self.assertTrue(cases['720p30-vfr']['vfr'])
        self.assertEqual(cases['720p30-rotate90']['rotation'], 90)
        self.assertEqual(cases['720p30-full']['color_range'], 'pc')
        self.assertGreater(cases['720p30-long-gop']['gop'], cases['720p30']['gop'])
        self.assertLess(cases['720p30-low']['target_kbps'], cases['720p30']['target_kbps'])

    def test_selection(self):
        clips = self.plan('--case', '480p24', '--case', '720p30-vfr')
        self.assertEqual([c['id'] for c in clips], ['480p24', '720p30-vfr'])

    def test_bad_cadence_and_rotation(self):
        clip = next(fixtures['matrix']())
        video = dict(index=0, codec_name='h264', has_b_frames=2, pix_fmt='yuv420p',
                     color_transfer='bt709', color_range='tv', width=854, height=480,
                     bit_rate='800000', avg_frame_rate='24/1', r_frame_rate='24/1')
        audio = dict(codec_name='aac', profile='LC', sample_rate='48000', channels=2)
        packets = [dict(stream_index=0, pts=i, flags='K' if i % 24 == 0 else '')
                   for i in range(96)]
        data = dict(streams=[video, audio], format=dict(duration='4.0'), packets=packets)
        with patch('subprocess.check_output', side_effect=lambda _: json.dumps(data)):
            result = fixtures['inspect'](clip, TOOL)
            self.assertEqual(result['keyframes'], [0, 24, 48, 72])
            with self.assertRaises(ValueError):
                fixtures['inspect'](dict(clip, rotation=90), TOOL)
            packets[-1]['pts'] += 1
            with self.assertRaises(ValueError):
                fixtures['inspect'](clip, TOOL)
