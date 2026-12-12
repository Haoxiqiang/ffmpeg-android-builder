#!/usr/bin/env python3
"""Report per-ABI native build size without following symlinks or deleting files."""
import argparse
import json
import os
from pathlib import Path

BUILD = Path(__file__).resolve().parents[2] / "build"
ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64", "x86")


def size(tree):
    if not tree.is_dir() or tree.is_symlink():
        return 0
    total = 0
    for directory, _, names in os.walk(tree):
        for name in names:
            total += (Path(directory) / name).lstat().st_size
    return total


def inventory():
    for abi in ABIS:
        for stage, root in (("external", BUILD / "external"), ("ffmpeg", BUILD / "ffmpeg"),
                            ("ffmpeg-static", BUILD / "ffmpeg-static"),
                            ("jni", BUILD / "cmake/ffmpeg-shared")):
            current = size(root / abi)
            if stage.startswith("ffmpeg"):
                current += size(root / "build" / abi)
            stored = BUILD / "cache" / stage / abi
            inactive = size(stored)
            if current or inactive:
                yield dict(abi=abi, stage=stage, activeBytes=current, inactiveBytes=inactive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = list(inventory())
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print("ABI          Stage             Active MiB   Inactive MiB")
        for row in rows:
            print(f"{row['abi']:12} {row['stage']:16} {row['activeBytes']/2**20:10.1f}"
                  f" {row['inactiveBytes']/2**20:14.1f}")
        print(f"Total logical size: {sum(r['activeBytes'] + r['inactiveBytes'] for r in rows)/2**20:.1f} MiB")
