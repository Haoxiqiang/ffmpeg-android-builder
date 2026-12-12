"""Verify the CPU window copy without an Android SDK or emulator."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class PixelTests(unittest.TestCase):
    def test_rotations_and_padding(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'rgba_copy'
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-O2',
                            '-I', root / 'android/ffmpeg-media3/src/main/cpp',
                            Path(__file__).with_name('rgba_copy.cc'), '-o', binary], check=True)
            subprocess.run([binary], check=True)
