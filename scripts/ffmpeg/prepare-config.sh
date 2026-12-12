#!/usr/bin/env bash
# Keep the full configure invocation in config.mak for local build reports.
# Only the strings compiled into the Android libraries need portable paths.
python3 - <<'PY'
import os
from pathlib import Path
import shutil

header = Path("config.h")
text = header.read_text()
for key, label in (("BASE_DIR", "."), ("ANDROID_NDK_HOME", "<ndk>"),
                   ("ANDROID_SDK_HOME", "<sdk>")):
    text = text.replace(os.environ[key], label)
for name in ("pkg-config", "nasm"):
    path = shutil.which(name)
    if path:
        text = text.replace(path, name)
header.write_text(text)
PY
