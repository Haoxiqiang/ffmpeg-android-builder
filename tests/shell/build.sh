#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
unset FFMPEG_SRC FFMPEG_ANDROID_BUILDER FFMPEG_ARCHIVE_DIR
expect_failure() {
  if "$@" >/dev/null 2>&1; then echo "Unexpected success: $*" >&2; exit 1; fi
}
for bad in --jobs=0 --abi-jobs=-2 --jobs=08 --cache-keep=foo --profile=no --bogus -abis=bogus -abis=arm, -abis= -android=0 -android=21foo --source-tar=../bad --target=bad; do
  expect_failure ./build.sh --dry-run "$bad"
done
expect_failure ./build.sh --dry-run --profile=cloak --profile=cloak-min
expect_failure ./build.sh --dry-run --source-git-tag=n9.1 --source-tar=9.1
expect_failure ./build.sh --dry-run --source-git-branch=bad.lock
expect_failure ./build.sh --dry-run --target=aar -android=37
expect_failure ./build.sh --dry-run --target=shared --export-static
expect_failure ./build.sh --dry-run --target=static --thin-lto
expect_failure ./build.sh --dry-run --target=shared --compact-jni
./build.sh --dry-run --ccache --compact-jni --thin-lto | grep 'ccache=true thinLto=true compactJni=true'
./build.sh --dry-run | grep 'profile=default api=21 abis=x86 x86_64 armeabi-v7a arm64-v8a'
./ffmpeg-android-maker.sh --dry-run | grep 'target=shared'
./ffmpeg-android-maker-static.sh --print-config --profile=cloak | grep 'target=static profile=cloak-remux api=26 abis=armeabi-v7a arm64-v8a'
./ffmpeg-android-maker-cmake.sh --dry-run --profile=cloak-min -abis=arm64,arm64-v8a -android=24 -opus -opus |
  grep -E 'profile=cloak-remux-min api=24 abis=arm64-v8a$|libraries=libopus gpl=false'
(
  source scripts/parse-arguments.sh -all-free -opus -all-gpl -x265
  [[ ${#EXTERNAL_LIBRARIES[@]} == 15 && $FFMPEG_GPL_ENABLED == true ]]
)

minimal=$(./build.sh --dry-run --profile=cloak-remux-min)
for flag in --disable-network --enable-swresample --enable-encoder=aac \
            --enable-filter=aresample,aformat,anull,atrim; do
  [[ $minimal == *" $flag "* ]]
done
for component in demuxer:matroska decoder:opus parser:opus bsf:trim bsf:side_data; do
  grep -Eq -- "--enable-${component%:*}=([^ ]*,)?${component#*:}(,| )" <<< "$minimal"
done

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -R build.sh scripts config "$tmp"
cd "$tmp"
mkdir output
touch output/preserved
expect_failure ./build.sh --clean-all --profile=bad
[[ -f output/preserved ]]
bash "$root/tests/shell/download.sh"
echo "Build interface and archive tests passed"

# Exercise the real orchestration against a tiny install fixture. No NDK needed.
export ANDROID_SDK_HOME=$tmp/sdk ANDROID_NDK_HOME=$tmp/sdk/ndk
source scripts/export-host-variables.sh
bin=$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/$HOST_TAG/bin
mkdir -p "$bin" "$(dirname "$MAKE_EXECUTABLE")"
echo 'Pkg.Revision = 28.2' > "$ANDROID_NDK_HOME/source.properties"
for tool in "$MAKE_EXECUTABLE" "$bin/aarch64-linux-android26-clang" "$bin/i686-linux-android26-clang"; do
  ln -s /usr/bin/true "$tool"
done
printf '%064d  ffmpeg-8.0.tar.bz2\n' 0 >> config/archive-sha256.txt
for version in 8.0 9.1; do
  tree=sources/ffmpeg/ffmpeg-$version
  mkdir -p "$tree/fftools"
  awk -v name="ffmpeg-$version.tar.bz2" '$2 == name {print $1}' config/archive-sha256.txt > "$tree/.archive-sha256"
  echo main > "$tree/fftools/ffmpeg.c"
  ln -s /usr/bin/true "$tree/configure"
done
cat > scripts/ffmpeg/build-static.sh <<'FIXTURE'
[[ -z $CPPFLAGS && -z $LDFLAGS && -z $PKG_CONFIG_PATH ]]
tree=$BUILD_DIR_FFMPEG_STATIC/build/$ANDROID_ABI
mkdir -p "$tree/ffbuild" "$tree/libavutil" "$FFMPEG_ROOT/lib" "$FFMPEG_ROOT/include/libavutil"
echo config > "$tree/config.h"
echo "#define FFMPEG_VERSION \"$FFMPEG_SOURCE_VALUE\"" > "$tree/libavutil/ffversion.h"
cp "$tree/libavutil/ffversion.h" "$FFMPEG_ROOT/include/libavutil/"
echo FFMPEG_CONFIGURATION=fixture > "$tree/ffbuild/config.mak"
echo header > "$FFMPEG_ROOT/include/libavutil/avutil.h"
echo "$SOURCES_DIR_ffmpeg" > "$FFMPEG_ROOT/lib/libavutil.a"
echo "$ANDROID_ABI" >> "$BASE_DIR/builds"
echo "$NATIVE_KEY" > "$BASE_DIR/$ANDROID_ABI.key"
FIXTURE
fixture() { LDFLAGS=-L/host CPPFLAGS=-I/host PKG_CONFIG_PATH=/host ./build.sh --target=static --profile=cloak-min "$@" > report; }
fixture -abis=arm64
fixture -abis=arm64,x86
grep -q 'Reusing FFmpeg arm64-v8a' report
[[ $(wc -l < builds) -eq 2 ]]
grep -q '"ffmpegVersion": "9.1"' build/manifest/arm64-v8a.json
echo stale > build/ffmpeg-static/arm64-v8a/include/libavutil/ffversion.h
fixture -abis=arm64 2> header-warning
grep -q '9.1' output/static/include/arm64-v8a/libavutil/ffversion.h
echo broken > build/ffmpeg-static/arm64-v8a/lib/libavutil.a
fixture -abis=arm64 2> checksum-warning
grep -q 'ffmpeg-9.1$' output/static/lib/arm64-v8a/libavutil.a
current_key=$(cat arm64-v8a.key)
fixture -abis=arm64 --source-tar=8.0
[[ $(cat arm64-v8a.key) != "$current_key" ]]
grep -q 'ffmpeg-8.0$' output/static/lib/arm64-v8a/libavutil.a
grep -q 'ffmpeg-9.1$' output/static/lib/x86/libavutil.a
[[ $(wc -l < builds) -eq 5 ]]
fixture -abis=arm64
grep -q 'Reusing FFmpeg arm64-v8a' report
[[ $(wc -l < builds) -eq 5 ]]
grep -q 'ffmpeg-9.1$' output/static/lib/arm64-v8a/libavutil.a
echo '# unrelated' >> config/profiles.sh
fixture -abis=arm64
grep -q 'Reusing published libraries arm64-v8a' report
echo stale > output/static/lib/arm64-v8a/libavutil.a
fixture -abis=arm64
grep -q 'ffmpeg-9.1$' output/static/lib/arm64-v8a/libavutil.a
python3 - <<'CHECK'
import json
with open("build/manifest/arm64-v8a.json") as f:
    report = json.load(f)
assert report["cache"] == {"external": True, "ffmpeg": True}
assert set(report["timings"]) == {"external", "ffmpeg", "publish"}
assert min(report["timings"].values()) >= 0
assert len(report["sourceSha256"]) == 64
CHECK
echo "Cache, source selection and ABI isolation tests passed"


# Exercise the actual Android stage with a tiny linker and verifier.
mkdir -p tools/verify cmake/ffmpeg-shared
ln -s /usr/bin/true "$bin/llvm-strip"
cat > "$bin/cmake" <<'FIXTURE'
#!/usr/bin/env bash
set -e
if [[ $1 == --build ]]; then
  mkdir -p "$2/dist"
  echo "$JNI_KEY" > "$2/dist/libffmpeg.so"
  echo "$JNI_KEY" >> "$BASE_DIR/links"
fi
FIXTURE
cat > tools/verify/elf.sh <<'FIXTURE'
#!/usr/bin/env bash
echo "$2" >> "$BASE_DIR/verifications"
[[ $(cat "$1") == "$JNI_KEY" && ! -e "$BASE_DIR/reject" ]]
FIXTURE
chmod +x "$bin/cmake" tools/verify/elf.sh
android_fixture() {
  PATH="$bin:$PATH" ./build.sh --profile=cloak-min -abis=arm64 "$@" > report
}
archive=output/static/lib/arm64-v8a/libavutil.a
echo untouched > "$archive"
android_fixture
[[ $(cat "$archive") == untouched ]]
android_fixture --source-tar=8.0
android_fixture --export-static
grep -q 'ffmpeg-9.1$' "$archive"
grep -q 'Reusing JNI arm64-v8a' report
[[ $(wc -l < links) -eq 2 && $(wc -l < verifications) -eq 3 ]]
cmp build/manifest/arm64-v8a.json output/android/arm64-v8a/manifest.json
touch reject
expect_failure android_fixture
rm reject
echo corrupt > build/cmake/ffmpeg-shared/arm64-v8a/dist/libffmpeg.so
android_fixture 2> jni-warning
echo changed > cmake/ffmpeg-shared/example.c
android_fixture
[[ $(wc -l < links) -eq 4 && $(wc -l < builds) -eq 5 ]]
android_fixture --compact-jni
[[ $(wc -l < links) -eq 5 && $(wc -l < builds) -eq 5 ]]
android_fixture
grep -q 'Reusing JNI' report
ln -s /usr/bin/true "$bin/ccache"
android_fixture --ccache
grep -q 'Reusing JNI' report
grep -q '"ccache": true' output/android/arm64-v8a/manifest.json
echo "JNI cache, ELF gate and optional static export tests passed"

# Changing profile flags invalidates FFmpeg but preserves dependencies and
# replays their linker and configure additions, even across shell processes.
mkdir -p sources/libopus/opus-1.6.1
touch sources/libopus/opus-1.6.1/configure
awk '$2 == "opus-1.6.1.tar.gz" {print $1}' config/archive-sha256.txt > sources/libopus/opus-1.6.1/.archive-sha256
cat > scripts/libopus/build.sh <<'FIXTURE'
[[ $PWD == "$BUILD_DIR/work/$ANDROID_ABI/libopus" ]]
echo archive > "$INSTALL_DIR/lib/libopus.a"
FFMPEG_EXTRA_LD_FLAGS+=" -lm"
EXTRA_BUILD_CONFIGURATION_FLAGS+=" --fixture"
echo opus >> "$BASE_DIR/external-builds"
FIXTURE
cat >> scripts/ffmpeg/build-static.sh <<'FIXTURE'
[[ $FFMPEG_EXTRA_LD_FLAGS == " -lm" ]]
[[ $EXTRA_BUILD_CONFIGURATION_FLAGS == "$FFMPEG_PROFILE_CONFIGURATION_FLAGS --fixture" ]]
FIXTURE
fixture -abis=arm64 -opus
./build.sh --target=static --profile=cloak -abis=arm64 -opus > report
[[ $(wc -l < external-builds) -eq 1 ]]
[[ $(wc -l < builds) -eq 7 ]]
echo "External cache and flag restoration tests passed"

fixture -abis=arm64 -opus --cache-keep=1
[[ $(wc -l < builds) -eq 7 ]]
[[ $(ls build/cache/ffmpeg-static/arm64-v8a | wc -l) -eq 1 ]]
fixture -abis=arm64 -opus --cache-keep=0
[[ ! -e build/cache/ffmpeg-static/arm64-v8a ]]
cat >> scripts/ffmpeg/build-static.sh <<'FIXTURE'
[[ $HOST_NPROC == 2 ]]
touch "$BASE_DIR/$ANDROID_ABI.started"
for attempt in {1..100}; do
  if [[ -f $BASE_DIR/arm64-v8a.started && -f $BASE_DIR/x86.started ]]; then break; fi
  sleep 0.1
done
[[ -f $BASE_DIR/arm64-v8a.started && -f $BASE_DIR/x86.started ]]
FIXTURE
fixture -abis=arm64,x86 -opus --abi-jobs=2 --jobs=4 --clean
[[ $(wc -l < builds) -eq 9 ]]
[[ $(wc -l < external-builds) -eq 3 ]]
[[ $(cat stats/text-relocations-static.txt) == $'Static archives for arm64-v8a\nStatic archives for x86' ]]
cat >> scripts/ffmpeg/build-static.sh <<'FIXTURE'
if [[ $ANDROID_ABI == x86 ]]; then exit 3; fi
sleep 0.1
touch "$BASE_DIR/worker-finished"
FIXTURE
expect_failure fixture -abis=arm64,x86 -opus --abi-jobs=2 --jobs=4
[[ -f worker-finished && ! -e build/ffmpeg-static/x86/.inputs ]]
echo "Cache eviction and parallel worker tests passed"

# ThinLTO changes native archives. Compact exports only change the JNI key.
android_fixture --thin-lto -opus --jobs=2
grep -q '"thinLto": true' output/android/arm64-v8a/manifest.json
grep -q '"cacheHit": false' output/android/arm64-v8a/manifest.json
android_fixture --thin-lto -opus --jobs=2
grep -q 'Reusing FFmpeg' report
mkdir -p tools/verify
cp "$root/tools/verify/cache.py" tools/verify/
python3 tools/verify/cache.py --json > sizes.json
python3 - <<'CHECK'
import json
with open("sizes.json") as stream:
    entries = json.load(stream)
assert any(e["activeBytes"] and e["inactiveBytes"] for e in entries)
CHECK
echo "Optimization flags and native cache report tests passed"

# Static playback must include AV1 on both fresh and cached publications.
expect_failure ./build.sh --dry-run --profile=quetta-tv
expect_failure ./build.sh --dry-run --target=static --profile=quetta-tv -x264
tv=$(./build.sh --dry-run --target=static --profile=quetta-tv)
[[ $tv == *"api=28 abis=armeabi-v7a arm64-v8a"* && $tv == *"libraries=libdav1d gpl=false asm=on"* ]]
for flag in --disable-programs --disable-network --disable-everything --enable-zlib; do
  [[ $tv == *" $flag "* ]]
done
ln -s /usr/bin/true "$bin/aarch64-linux-android28-clang"
source config/versions.sh
tree=sources/libdav1d/dav1d-$DAV1D_VERSION
mkdir -p "$tree"
touch "$tree/meson.build"
awk -v name="dav1d-$DAV1D_VERSION.tar.xz" '$2 == name {print $1}' config/archive-sha256.txt > "$tree/.archive-sha256"
cat > scripts/libdav1d/build.sh <<'FIXTURE'
mkdir -p "$INSTALL_DIR/include/dav1d"
echo header > "$INSTALL_DIR/include/dav1d/dav1d.h"
echo av1 > "$INSTALL_DIR/lib/libdav1d.a"
FIXTURE
cat > scripts/ffmpeg/build-static.sh <<'FIXTURE'
tree=$BUILD_DIR_FFMPEG_STATIC/build/$ANDROID_ABI
mkdir -p "$tree/ffbuild" "$tree/libavutil" "$FFMPEG_ROOT/lib" "$FFMPEG_ROOT/include/libavutil"
echo "#define FFMPEG_VERSION \"$FFMPEG_SOURCE_VALUE\"" > "$tree/libavutil/ffversion.h"
cp "$tree/libavutil/ffversion.h" "$FFMPEG_ROOT/include/libavutil/"
echo FFMPEG_CONFIGURATION=fixture > "$tree/ffbuild/config.mak"
echo header > "$FFMPEG_ROOT/include/libavutil/avutil.h"
for name in avcodec avformat avutil swresample swscale; do echo ok > "$FFMPEG_ROOT/lib/lib$name.a"; done
echo "#define CONFIG_NETWORK 0" > "$tree/config.h"
python3 - <<'PY' > "$tree/config_components.h"
import os
for flag in os.environ["FFMPEG_PROFILE_CONFIGURATION_FLAGS"].split():
    if flag.startswith("--enable-") and "=" in flag:
        option, names = flag.split("=")
        for name in names.replace("adpcm_*", "adpcm_ima_wav").replace("pcm_*", "pcm_s16le").split(","):
            print(f"#define CONFIG_{name.upper()}_{option.split('-')[-1].upper()} 1")
print("#define CONFIG_VP9_SUPERFRAME_SPLIT_BSF 1")
PY
FIXTURE
tv_fixture() { ./build.sh --target=static --profile=quetta-tv -abis=arm64 --enable-libdav1d > report; }
tv_fixture
archive=output/static/lib/arm64-v8a/libdav1d.a
[[ $(cat "$archive") == av1 && -s output/static/include/arm64-v8a/dav1d/dav1d.h ]]
echo broken > "$archive"
tv_fixture
grep -q 'Reusing FFmpeg arm64-v8a' report
[[ $(cat "$archive") == av1 ]]
tv_fixture
grep -q 'Reusing published libraries arm64-v8a' report
(
  export FFMPEG_ANDROID_BUILDER=$PWD
  tree=sources/ffmpeg/ffmpeg-$FFMPEG_VERSION
  echo "$FFMPEG_VERSION" > "$tree/RELEASE"
  tv_fixture
  echo patch > "$tree/patch"
  tv_fixture
  if grep -q 'Reusing FFmpeg' report; then exit 1; fi
  export FFMPEG_ANDROID_BUILDER=$PWD/missing
  expect_failure tv_fixture
  export FFMPEG_SRC=$PWD/$tree
  tv_fixture
  echo wrong > "$tree/RELEASE"
  expect_failure tv_fixture
)
echo 'echo "#define CONFIG_NETWORK 1" >> "$tree/config.h"' >> scripts/ffmpeg/build-static.sh
expect_failure tv_fixture
echo "Quetta TV static playback checks passed"
