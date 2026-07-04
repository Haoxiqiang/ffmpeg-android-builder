# FFmpeg Android CMake Maker

This fork is based on
[`Javernaut/ffmpeg-android-maker`](https://github.com/Javernaut/ffmpeg-android-maker).
The original project is a Bash-based FFmpeg cross-compilation system for
Android. This fork keeps that proven source download and toolchain setup as a
baseline, then redesigns the Android-facing output around CMake, JNI, and a
Java sample app.

## Goal

The target Android integration shape is:

- `libffmpeg.so`
  - one native FFmpeg runtime library
  - produced by linking FFmpeg static archives into a shared library
  - replaces Android app integration against multiple `libav*.so` files
- `libffmpeg_jni.so`
  - JNI entry library for Java
  - links against `libffmpeg.so`
  - exposes common FFmpeg CLI-style operations
- Java sample app
  - Android sample project written in Java
  - no Kotlin source and no Kotlin Gradle plugin
  - demonstrates loading and calling the native libraries

The long-term packaging target is an optional AAR containing the Java wrapper
and selected ABI libraries.

## Current Status

Implemented:

- existing shared-library baseline build verified for `arm64-v8a`
- static FFmpeg build entry:
  - `ffmpeg-android-maker-static.sh`
  - installs static archives under `build/ffmpeg-static/<abi>/`
  - copies static Android-facing output under `output/static/`
- CMake wrapper project:
  - `cmake/ffmpeg-shared/`
  - links FFmpeg static archives into `libffmpeg.so`
  - builds `libffmpeg_jni.so`
  - supports outputting to `output/android/<abi>/`
  - verified for `arm64-v8a` without split FFmpeg shared-library dependencies
- Java wrapper:
  - `java/com/haoxiqiang/ffmpeg/FFmpeg.java`
  - loads `ffmpeg` and `ffmpeg_jni`
  - exposes `version()` and `execute(String[] args)`

In progress:

- wiring full FFmpeg CLI execution through JNI
- adding the Java sample app

Not yet implemented:

- async execution, cancellation, log callback, progress callback
- AAR packaging
- external-library support in the new static/CMake path
- multi-ABI validation beyond the initial `arm64-v8a` path

## Repository Layout

Source-controlled inputs:

```text
ffmpeg-android-maker.sh          legacy shared FFmpeg build entry
ffmpeg-android-maker-static.sh   static FFmpeg build entry for CMake aggregation
scripts/                         shared Bash build helpers and component scripts
cmake/ffmpeg-shared/             CMake project that produces libffmpeg.so
docs/                            design notes and build documentation
tools/                           host setup references
```

Generated directories:

```text
sources/   downloaded source cache
build/     build and install trees
output/    Android-facing artifacts
stats/     build diagnostics
```

Generated directories are disposable and ignored by git.

## Requirements

Required environment variables:

```bash
export ANDROID_SDK_HOME=/absolute/path/to/android/sdk
export ANDROID_NDK_HOME=/absolute/path/to/android/ndk
```

The current local validation used:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973
```

Host tools used by the current build path include:

- `cmake`
- Android NDK `make`
- `ninja`
- `meson`
- `nasm`
- `pkg-config`
- `git`
- `curl`
- `tar`

The Dockerfile under `tools/docker/Dockerfile` remains the best executable
reference for Linux host dependencies inherited from the upstream project.

## Baseline Shared Build

The legacy upstream-style build still works and produces multiple FFmpeg shared
libraries:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker.sh -abis=arm64-v8a
```

Expected output shape:

```text
output/lib/arm64-v8a/libavcodec.so
output/lib/arm64-v8a/libavdevice.so
output/lib/arm64-v8a/libavfilter.so
output/lib/arm64-v8a/libavformat.so
output/lib/arm64-v8a/libavutil.so
output/lib/arm64-v8a/libswresample.so
output/lib/arm64-v8a/libswscale.so
output/include/arm64-v8a/
```

This is retained as a compatibility and regression baseline.

## Static FFmpeg Build

Build FFmpeg static archives for CMake aggregation:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-static.sh -abis=arm64-v8a
```

Expected output:

```text
build/ffmpeg-static/arm64-v8a/lib/libavdevice.a
build/ffmpeg-static/arm64-v8a/lib/libavfilter.a
build/ffmpeg-static/arm64-v8a/lib/libavformat.a
build/ffmpeg-static/arm64-v8a/lib/libavcodec.a
build/ffmpeg-static/arm64-v8a/lib/libswresample.a
build/ffmpeg-static/arm64-v8a/lib/libswscale.a
build/ffmpeg-static/arm64-v8a/lib/libavutil.a
output/static/lib/arm64-v8a/
output/static/include/arm64-v8a/
```

The current static path disables FFmpeg assembly optimizations. This is a
deliberate first step to avoid non-PIC AArch64 relocation failures when the
archives are linked into `libffmpeg.so`. Reintroducing assembly safely is a
later optimization task.

## CMake `libffmpeg.so`

Configure and build the shared wrapper:

```bash
cmake -S cmake/ffmpeg-shared \
  -B build/cmake/ffmpeg-shared/arm64-v8a \
  -DCMAKE_TOOLCHAIN_FILE=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973/build/cmake/android.toolchain.cmake \
  -DANDROID_ABI=arm64-v8a \
  -DANDROID_PLATFORM=android-21 \
  -DFFMPEG_STATIC_ROOT=/Users/haoxiqiang/workspace/ffmpeg-android-maker/build/ffmpeg-static/arm64-v8a \
  -DFFMPEG_OUTPUT_DIR=/Users/haoxiqiang/workspace/ffmpeg-android-maker/output/android/arm64-v8a

cmake --build build/cmake/ffmpeg-shared/arm64-v8a
```

Expected output:

```text
output/android/arm64-v8a/libffmpeg.so
output/android/arm64-v8a/libffmpeg_jni.so
```

The CMake wrapper currently links:

- FFmpeg static archives with `--whole-archive`
- Android system libraries: `android`, `log`, `mediandk`, `z`, `m`, `atomic`
- Android 15 16 KB page size linker flag:
  - `-Wl,-z,max-page-size=16384`

The current JNI wrapper provides:

```java
String version = FFmpeg.version();
int result = FFmpeg.execute(new String[] {"-version"});
```

`execute("-version")` returns `0`. Other CLI commands currently return
`FFmpeg.RESULT_UNSUPPORTED` until the `fftools` command path is wired into
`libffmpeg_jni.so`.

## Design Notes

Detailed planning lives in:

- `docs/cmake-redesign-plan.md`
- `docs/build-flow.md`
- `docs/external-libraries.md`

The active implementation plan is:

1. Keep the legacy shared build as a known-good baseline.
2. Build FFmpeg static archives per ABI.
3. Link those archives into one `libffmpeg.so` with CMake.
4. Add `libffmpeg_jni.so`.
5. Add a Java-only Android sample app.
6. Add optional AAR packaging.
7. Expand validation to all supported ABIs.

## License

This fork keeps the original project's MIT-licensed build scripts. See
`LICENSE.txt`.

Produced FFmpeg binaries have their own license obligations. The current first
path is intended to stay LGPL-only by default. Enabling GPL libraries such as
`libx264` or `libx265` changes the resulting binary licensing obligations.
