#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
abi=$1
api=$2
revision=$3
out=$4
headers=${5:?Pass the matching FFmpeg include directory}
ndk=${ANDROID_NDK_HOME:?}
case "$OSTYPE" in
  darwin*) HOST_TAG=darwin-x86_64 ;;
  linux*) HOST_TAG=linux-x86_64 ;;
  *) echo "Unsupported NDK host: $OSTYPE" >&2; exit 1 ;;
esac
export HOST_TAG
if ! grep -Fxq "Pkg.Revision = $revision" "$ndk/source.properties"; then
  echo "Bridge requires the same NDK as libffmpeg.so ($revision)" >&2
  exit 1
fi
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH LIBRARY_PATH
work="$out/cmake-$revision-$api"
cmake -S . -B "$work" -G Ninja \
  -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI="$abi" -DANDROID_PLATFORM="android-$api" -DANDROID_STL=c++_static \
  -DCORE_HEADERS="$headers" \
  -DCORE_LIBRARY="$PWD/../../output/android/$abi/libffmpeg.so" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build "$work"
"$ndk/toolchains/llvm/prebuilt/$HOST_TAG/bin/llvm-strip" --strip-unneeded \
  -o "$out/bridge.tmp" "$work/libffmpeg_media3.so"
../../tools/verify/elf.sh "$out/bridge.tmp" "$abi" --media3
mv "$out/bridge.tmp" "$out/libffmpeg_media3.so"
