"""Gradle entry point for the Quetta TV static dependencies."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
NDK = "28.2.13676358"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("abi", nargs="?", choices=("arm64-v8a", "armeabi-v7a", "x86_64"))
    abi = parser.parse_args().abi
    sdk = os.getenv("ANDROID_HOME") or os.getenv("ANDROID_SDK_ROOT") or os.getenv("ANDROID_SDK_HOME")
    candidates = [Path(sdk) / "ndk" / NDK] if sdk else []
    if os.getenv("ANDROID_NDK_HOME"):
        candidates.append(Path(os.environ["ANDROID_NDK_HOME"]))
    for ndk in candidates:
        properties = ndk / "source.properties"
        if properties.is_file() and NDK in properties.read_text():
            break
    else:
        raise SystemExit(f"Set ANDROID_NDK_HOME to Android NDK {NDK}")
    os.environ.update(ANDROID_NDK_HOME=str(ndk.resolve()),
                      ANDROID_SDK_HOME=str(Path(sdk or ndk).resolve()))
    for key in ("FFMPEG_SRC", "FFMPEG_ANDROID_BUILDER", "FFMPEG_ARCHIVE_DIR"):
        if os.getenv(key):
            os.environ[key] = str(Path(os.environ[key]).resolve())
    args = [str(ROOT / "build.sh"), "--target=static", "--profile=quetta-tv"]
    if abi:
        args.append("-abis=" + abi)
    if os.getenv("FFMPEG_JOBS"):
        args.append("--jobs=" + os.environ["FFMPEG_JOBS"])
    # Independent Gradle processes share source extraction and aggregate reports.
    (ROOT / "sources").mkdir(exist_ok=True)
    with (ROOT / "sources/.quetta.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raise SystemExit(subprocess.call(args, pass_fds=(lock.fileno(),)))


if __name__ == "__main__":
    main()
