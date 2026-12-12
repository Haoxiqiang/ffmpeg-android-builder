#!/usr/bin/env bash
# Run after a native build. Exercise prebuilt Gradle without touching its outputs.
set -euo pipefail
cd "$(dirname "$0")/../.."
abi=${1:?Pass one built ABI}
case "$abi" in
  arm64-v8a|armeabi-v7a|x86|x86_64) ;;
  *) echo "Invalid ABI: $abi" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tmp=$(cd "$tmp" && pwd -P)
python3 - "$tmp" "$abi" <<'PY'
from pathlib import Path
from shutil import copytree, copyfile, ignore_patterns
import json
import sys

tmp, abi = Path(sys.argv[1]), sys.argv[2]
for name in ("android", "config", "tools"):
    copytree(name, tmp / name, ignore=ignore_patterns("build", ".gradle", ".cxx"))
native = Path("output/android") / abi
install = Path("build/ffmpeg-static") / abi
info = json.loads((native / "manifest.json").read_text())
if (install / ".inputs").read_text().strip() != info["cacheKey"]:
    sys.exit("Build the requested Android ABI before running the header test")
copytree(native, tmp / native)
copytree(install / "include", tmp / install / "include")
copyfile(install / ".inputs", tmp / install / ".inputs")
(tmp / "profile").write_text(info["profile"])
(tmp / "api").write_text(str(info["androidApi"]))
PY
cd "$tmp"
bridge() {
  ./android/gradlew --offline --console=plain --max-workers=2 -p android \
    "-PffmpegAbis=$abi" "-PffmpegProfile=$(cat profile)" "-PffmpegAndroidApi=$(cat api)" \
    -PffmpegPrebuilt=true ":ffmpeg-media3:buildBridge_$abi"
}
expect_error() {
  if bridge > log 2>&1; then echo "Unexpected success: $1" >&2; exit 1; fi
  grep -Fq "$1" log || { cat log >&2; exit 1; }
}
install="build/ffmpeg-static/$abi"
exported="output/static/include/$abi"
cache=android/ffmpeg-media3/build/bridge/$abi
bridge
grep -Fq "=$tmp/$install/include" "$cache"/cmake-*/CMakeCache.txt
echo stale > "$install/.inputs"
expect_error "Missing FFmpeg headers for $abi"
mkdir -p "$exported/libavutil"
echo '#define FFMPEG_VERSION "wrong"' > "$exported/libavutil/ffversion.h"
expect_error "Headers for $abi do not match FFmpeg"
cp -R "$install/include/." "$exported/"
bridge
grep -Fq "=$tmp/$exported" "$cache"/cmake-*/CMakeCache.txt
echo "Media3 internal and exported headers verified for $abi"
