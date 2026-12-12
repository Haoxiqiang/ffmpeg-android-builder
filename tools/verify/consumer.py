"""Collect the artifacts resolved by the independent, fixed-version consumer."""
from pathlib import Path
import re


def publication_files():
    settings = Path('tools/release/version.gradle')
    version = re.search(r'gradleProperty\("ffmpegSdkVersion"\)\.getOrElse\("([^"]+)"\)',
                        settings.read_text())
    if not version:
        raise ValueError('Cannot determine the SDK consumer version')
    root = Path('android/ffmpeg/build/repo/com/haoxiqiang/ffmpeg')
    for module in ('ffmpeg-android', 'ffmpeg-media3'):
        prefix = root / module / version[1] / f'{module}-{version[1]}'
        # Fixed versions bypass the changing Maven version index. Split AARs
        # are verified separately and are not dependencies of this APK.
        for extension in ('.aar', '.pom', '.module'):
            yield str(prefix) + extension
