"""Validate and fingerprint a trusted local Quetta TV source override."""
import hashlib
import os
from pathlib import Path
import sys


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as reader:
        for chunk in iter(lambda: reader.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(path, version):
    release = path / "RELEASE"
    if not (path / "configure").is_file() or not release.is_file() or release.read_text().strip() != version:
        raise SystemExit(f"Expected FFmpeg {version} release sources in {path}")
    return path


def fingerprint(path):
    # An override can be patched without changing RELEASE.
    digest = hashlib.sha256()
    for directory, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(files):
            if name == ".git":
                continue
            file = Path(directory) / name
            digest.update(os.fsencode(file.relative_to(path)) + b"\0" + bytes.fromhex(sha(file)))
    return digest.hexdigest()


if __name__ == "__main__":
    path = validate(Path(sys.argv[1]), sys.argv[2])
    if (path / "config.h").exists():
        raise SystemExit("Use a clean out-of-tree FFmpeg source directory")
    print(fingerprint(path))
