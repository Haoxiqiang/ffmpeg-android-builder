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
  - folds enabled external static libraries into `libffmpeg.so`
  - builds `libffmpeg_jni.so`
  - supports outputting to `output/android/<abi>/`
  - verified for `arm64-v8a`, `armeabi-v7a`, `x86_64`, and `x86` without
    split FFmpeg shared-library dependencies
  - verified for `arm64-v8a` and `x86_64` with `--enable-libopus`
- Java wrapper:
  - `java/com/haoxiqiang/ffmpeg/FFmpeg.java`
  - loads `ffmpeg` and `ffmpeg_jni`
  - exposes `version()` and `execute(String[] args)`
  - runs FFmpeg CLI arguments through the JNI wrapper synchronously
- Java sample app:
  - `sample-java/`
  - Android app module written in Java
  - no Kotlin plugin
  - consumes the local `:ffmpeg` Android library module
- Android library/AAR module:
  - `sample-java/ffmpeg/`
  - packages Java wrapper classes
  - packages native libraries from `output/android/<abi>/`
  - verified release AAR for `arm64-v8a` and `x86_64`
- unified CMake build entry:
  - `ffmpeg-android-maker-cmake.sh`
  - runs the static FFmpeg build
  - runs the CMake shared/JNI build
  - validates dynamic dependencies and text relocations
  - verified for `arm64-v8a`, `armeabi-v7a`, `x86_64`, and `x86`

Not yet implemented:

- async execution, cancellation, log callback, progress callback
- broad external-library validation beyond the initial `libopus` path

## Repository Layout

Source-controlled inputs:

```text
ffmpeg-android-maker.sh          legacy shared FFmpeg build entry
ffmpeg-android-maker-static.sh   static FFmpeg build entry for CMake aggregation
ffmpeg-android-maker-cmake.sh    end-to-end static plus CMake shared/JNI entry
scripts/                         shared Bash build helpers and component scripts
cmake/ffmpeg-shared/             CMake project that produces libffmpeg.so
java/                            Java wrapper source for libffmpeg_jni.so
sample-java/                     Java-only Android sample app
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

Recommended end-to-end command for the currently verified Android package
shape:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64
```

This produces:

```text
output/android/arm64-v8a/libffmpeg.so
output/android/arm64-v8a/libffmpeg_jni.so
output/android/x86_64/libffmpeg.so
output/android/x86_64/libffmpeg_jni.so
```

The vanilla CMake path has also been locally verified for the remaining ABIs
with single-ABI commands:

```bash
./ffmpeg-android-maker-cmake.sh -abis=armeabi-v7a
./ffmpeg-android-maker-cmake.sh -abis=x86
```

It also checks that the CMake output does not contain `TEXTREL` and does not
depend on split FFmpeg shared libraries. The current verified Android output
contains only:

```text
output/android/arm64-v8a/libffmpeg.so
output/android/arm64-v8a/libffmpeg_jni.so
output/android/x86_64/libffmpeg.so
output/android/x86_64/libffmpeg_jni.so
```

Lower-level CMake command for debugging:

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
- enabled external static archives installed under `build/external/<abi>/lib`
  with `--whole-archive`
- Android system libraries: `android`, `log`, `mediandk`, `z`, `m`, `atomic`
- Android 15 16 KB page size linker flag:
  - `-Wl,-z,max-page-size=16384`

The current JNI wrapper provides:

```java
String version = FFmpeg.version();
int result = FFmpeg.execute(new String[] {"-version"});
FFmpeg.Result output = FFmpeg.executeWithOutput(new String[] {"-hide_banner", "-formats"});
```

`execute(...)` prepends the native `ffmpeg` program name internally and calls
the FFmpeg `fftools` entry point from `libffmpeg_jni.so`. The call is currently
synchronous and intended for short commands or background-thread usage from the
app. `executeWithOutput(...)` additionally captures native stdout/stderr so the
Java sample can display FFmpeg CLI output.

Remaining JNI work:

- cancellation
- log callback
- progress callback
- stronger guarantees around repeated command execution and global FFmpeg CLI
  state

### External Libraries

The CMake path reuses the existing external-library argument parsing and
component scripts. For example, `libopus` can be enabled with:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64 --enable-libopus
```

The static stage builds enabled external libraries into
`build/external/<abi>/`, configures FFmpeg with the component-provided flags,
and the CMake stage links the resulting external `.a` archives into
`libffmpeg.so`.

The initial `--enable-libopus` validation confirmed for `arm64-v8a` and
`x86_64`:

- `CONFIG_LIBOPUS`, `CONFIG_LIBOPUS_DECODER`, and `CONFIG_LIBOPUS_ENCODER`
  are enabled in the FFmpeg static build.
- each ABI output directory contains only `libffmpeg.so` and
  `libffmpeg_jni.so`.
- Dynamic dependency inspection does not show `TEXTREL`, split `libav*.so`, or
  `libopus.so` dependencies.

Complex external-library combinations still need matrix validation, especially
where archive order, transitive libraries, or GPL licensing are involved.

## Android Library And Java Sample

Build the Java-only sample, instrumentation APK, and release AAR after
generating `output/android/<abi>`:

```bash
cd sample-java
JAVA_HOME=/Users/haoxiqiang/Library/Java/JavaVirtualMachines/jbr-17.0.6/Contents/Home \
/Users/haoxiqiang/.gradle/wrapper/dists/gradle-8.13-bin/5xuhj0ry160q40clulazy9h7d/gradle-8.13/bin/gradle \
  --offline :app:assembleDebug :app:assembleDebugAndroidTest :ffmpeg:assembleRelease
```

The Android library module:

- lives under `sample-java/ffmpeg`
- references the Java wrapper from `../../java`
- packages native libraries from `../../output/android`
- packages notice and build-script license metadata under `assets/ffmpeg/`
- produces `sample-java/ffmpeg/build/outputs/aar/ffmpeg-release.aar`

The verified release AAR contains:

```text
classes.jar
assets/ffmpeg/LICENSE-BUILD-SCRIPTS.txt
assets/ffmpeg/NOTICE.txt
jni/arm64-v8a/libffmpeg.so
jni/arm64-v8a/libffmpeg_jni.so
jni/x86_64/libffmpeg.so
jni/x86_64/libffmpeg_jni.so
proguard.txt
```

The sample app:

- depends on `project(":ffmpeg")`
- calls `FFmpeg.version()`
- calls `FFmpeg.executeWithOutput(new String[] {"-version"})`
- provides a scrollable output panel for FFmpeg CLI text
- does not use Kotlin

The verified debug APK contains:

```text
lib/arm64-v8a/libffmpeg.so
lib/arm64-v8a/libffmpeg_jni.so
lib/x86_64/libffmpeg.so
lib/x86_64/libffmpeg_jni.so
```

The sample also includes a dependency-free instrumentation runner for device
regression checks:

```bash
adb install -r sample-java/app/build/outputs/apk/debug/app-debug.apk
adb install -r sample-java/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb shell am instrument -w \
  com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
```

The runner verifies `FFmpeg.version()`, `ffmpeg -version`, and
`ffmpeg -hide_banner -formats`.

The latest local regression ran on an `arm64-v8a` emulator with the APK
containing both `arm64-v8a` and `x86_64` native libraries.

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
6. Package the Java wrapper and selected ABI libraries as an AAR.
7. Expand validation to the remaining supported ABIs.
8. Expand external-library validation beyond the initial `libopus` path.

## License

This fork keeps the original project's MIT-licensed build scripts. See
`LICENSE.txt`. The Android library module also packages this build-script
license and a redistribution notice under `assets/ffmpeg/`.

Produced FFmpeg binaries have their own license obligations. The current first
path is intended to stay LGPL-only by default. Enabling GPL libraries such as
`libx264` or `libx265` changes the resulting binary licensing obligations.
