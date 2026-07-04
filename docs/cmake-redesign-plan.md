# CMake Redesign Plan

This document tracks the migration from the current Bash-only FFmpeg Android
build to a CMake-driven deliverable that exposes Android-facing artifacts as
`libffmpeg.so` and `libffmpeg_jni.so`, plus a Java sample app.

## Baseline Verification

The existing script was tested with:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker.sh -abis=arm64-v8a
```

Result:

- Build completed successfully for `arm64-v8a`.
- FFmpeg source version: `8.1.2`.
- Android API level: `21`.
- Android NDK: `27.0.12077973`.
- Output shared libraries:
  - `output/lib/arm64-v8a/libavcodec.so`
  - `output/lib/arm64-v8a/libavdevice.so`
  - `output/lib/arm64-v8a/libavfilter.so`
  - `output/lib/arm64-v8a/libavformat.so`
  - `output/lib/arm64-v8a/libavutil.so`
  - `output/lib/arm64-v8a/libswresample.so`
  - `output/lib/arm64-v8a/libswscale.so`
- Headers were copied under `output/include/arm64-v8a/`.
- `stats/text-relocations.txt` did not contain `TEXTREL`.

Observed warning:

```text
ld.lld: warning: /opt/homebrew/opt/llvm@17/lib/libunwind.a: archive member ... is neither ET_REL nor LLVM bitcode
```

The warning did not fail the build, but the CMake path should avoid leaking
Homebrew LLVM library paths into Android linking.

## Target Artifacts

The redesigned build should produce these Android-facing artifacts:

- `libffmpeg.so`
  - A single native FFmpeg runtime library for Android.
  - Internally aggregates FFmpeg libraries that are currently produced as
    separate `libav*.so` files.
  - Built from FFmpeg static libraries compiled with PIC.
- `libffmpeg_jni.so`
  - JNI entry library loaded by Java.
  - Links against `libffmpeg.so`.
  - Provides Java-callable wrappers for common CLI-style FFmpeg operations.
- Java sample app
  - Android sample project implemented in Java, not Kotlin.
  - Demonstrates loading both native libraries.
  - Demonstrates at least version querying and one FFmpeg command execution.
- Optional release package
  - AAR packaging can be added after the two native libraries and sample app
    are stable.

## Design Decisions

### FFmpeg Library Shape

The existing build uses:

```text
--enable-shared --disable-static
```

The new single-library path should use a separate build mode:

```text
--disable-shared --enable-static --enable-pic
```

Then CMake should link the installed FFmpeg static libraries into
`libffmpeg.so`.

Expected initial FFmpeg static libraries:

- `libavdevice.a`
- `libavfilter.a`
- `libavformat.a`
- `libavcodec.a`
- `libswresample.a`
- `libswscale.a`
- `libavutil.a`

The link order must follow FFmpeg dependency direction, with higher-level
libraries before lower-level libraries.

### JNI API Scope

Start with a small, stable Java API and keep the synchronous path explicit:

```java
public final class FFmpeg {
  public static native String version();
  public static native int execute(String[] args);
  public static Result executeWithOutput(String[] args);
}
```

The first implemented path is synchronous. App code should call it from a
background thread when running commands that may take noticeable time. Once the
basic command path is stable, extend it with:

- background execution
- cancellation
- log callback
- progress callback
- structured return result

### CLI Wrapper Strategy

The JNI CLI wrapper should reuse FFmpeg `fftools` sources instead of shelling
out to an executable. This keeps Android packaging to libraries and avoids
depending on app-private executable paths.

Important follow-up work:

- strengthen reset behavior for FFmpeg CLI global state between invocations
- route structured logs to Java callbacks
- route progress to Java callbacks
- define cancellation semantics

### Android Sample

The sample should be a normal Android Gradle project:

- Java only
- no Kotlin plugin
- `MainActivity.java`
- native libraries loaded with `System.loadLibrary`
- UI for command input, presets, status, and scrollable log display
- sample command using app-accessible files
- instrumentation regression entry that can run on an emulator/device without
  AndroidX or JUnit dependencies

Initial native load order:

```java
System.loadLibrary("ffmpeg");
System.loadLibrary("ffmpeg_jni");
```

## Proposed Repository Layout

```text
cmake/
  ffmpeg-android-toolchain.cmake
  ffmpeg-static.cmake
  ffmpeg-shared-wrapper.cmake

jni/
  CMakeLists.txt
  include/
  src/
    ffmpeg_jni.c
    ffmpeg_cli.c

sample-java/
  settings.gradle
  build.gradle
  app/
    build.gradle
    src/main/AndroidManifest.xml
    src/main/java/.../MainActivity.java
    src/main/java/.../FFmpeg.java
```

The exact layout can change during implementation, but JNI sources and sample
app code should stay separate from generated `build/`, `sources/`, `output/`,
and `stats/`.

## Iteration Plan

### Phase 0: Baseline

Status: complete.

- Build vanilla FFmpeg for `arm64-v8a`.
- Verify existing outputs and text relocation gate.
- Confirm NDK and SDK paths.

Acceptance:

- `output/lib/arm64-v8a/*.so` exists.
- `output/include/arm64-v8a/` exists.
- `stats/text-relocations.txt` has no `TEXTREL`.

### Phase 1: Static FFmpeg Install

Status: complete.

Implemented entry point:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-static.sh -abis=arm64-v8a
```

- Add a separate build mode or script entry for static FFmpeg output.
- Configure FFmpeg with `--disable-shared --enable-static --enable-pic`.
- Preserve Android flags, sysroot, API level, ABI handling, and 16 KB page size
  linker flag.
- Install static FFmpeg libraries and headers into a deterministic per-ABI
  directory.

Implementation notes:

- Static FFmpeg is installed under `build/ffmpeg-static/<abi>/`.
- Android-facing copies are placed under `output/static/lib/<abi>/` and
  `output/static/include/<abi>/`.
- The static entry supports enabled external libraries by building them first
  into `build/external/<abi>/`, then applying their FFmpeg configure/link
  flags before the static FFmpeg build.
- The static path uses an out-of-tree FFmpeg build. If the source tree was
  previously configured in-tree by the legacy shared build, the static script
  runs `make distclean` in the generated source cache first.
- The first static aggregation path disables FFmpeg assembly optimizations to
  avoid non-PIC AArch64 relocation failures when linking all static archives
  into `libffmpeg.so`.

Acceptance:

- `build/ffmpeg-static/arm64-v8a/lib/*.a` exists.
- `build/ffmpeg-static/arm64-v8a/include/` exists.
- No shared `libav*.so` is required for the next phase.

### Phase 2: CMake `libffmpeg.so`

Status: complete for the initial `arm64-v8a` vanilla path.

Implemented CMake project:

```text
cmake/ffmpeg-shared/
```

Verified output:

```text
output/android/arm64-v8a/libffmpeg.so
```

- Add a CMake target that imports FFmpeg static libraries.
- Link them into one shared library named `ffmpeg`.
- Link required Android/system libraries, initially:
  - `android`
  - `log`
  - `mediandk`
  - `z`
  - `m`
  - `atomic`
- Ensure no unresolved symbols.
- Copy `libffmpeg.so` to `output/android/arm64-v8a/`.

Implementation notes:

- `FFMPEG_STATIC_ROOT` points CMake at a per-ABI static FFmpeg install.
- `FFMPEG_OUTPUT_DIR` controls where `libffmpeg.so` is written.
- Dynamic dependency inspection confirmed that `libffmpeg.so` depends on
  Android system libraries only and does not depend on split FFmpeg shared
  libraries such as `libavcodec.so` or `libavformat.so`.

Acceptance:

- `output/android/arm64-v8a/libffmpeg.so` exists.
- `readelf -d` does not list dependencies on `libavcodec.so`,
  `libavformat.so`, or other FFmpeg split shared libraries.
- Text relocation check passes.

### Phase 3: JNI Library

Status: complete for the initial synchronous CLI and output-capture path.

Implemented files:

```text
cmake/ffmpeg-shared/ffmpeg_jni.c
java/com/haoxiqiang/ffmpeg/FFmpeg.java
```

Verified output:

```text
output/android/arm64-v8a/libffmpeg_jni.so
```

- Add `libffmpeg_jni.so` CMake target.
- Implement `FFmpeg.version()`.
- Implement synchronous `FFmpeg.execute(String[] args)`.
- Implement synchronous `FFmpeg.executeWithOutput(String[] args)`.
- Link `ffmpeg_jni` against `ffmpeg`.
- Capture FFmpeg CLI stdout/stderr for Java display.

Implementation notes:

- `libffmpeg_jni.so` depends on `libffmpeg.so` plus Android system libraries.
- Java class name is `com.haoxiqiang.ffmpeg.FFmpeg`.
- `FFmpeg.version()` returns FFmpeg's `av_version_info()`.
- `FFmpeg.execute(String[] args)` maps Java arguments into native `argv`,
  prepends the `ffmpeg` program name internally, and calls a renamed FFmpeg
  `fftools/ffmpeg.c` entry point.
- `FFmpeg.executeWithOutput(String[] args)` returns a structured Java result
  with `exitCode` and captured CLI output.
- The CMake target compiles the required `fftools` sources and generated graph
  resources into `libffmpeg_jni.so`.
- `FFmpeg.execute(new String[] {"-version"})` returns `0`.
- The output-capture path redirects native stdout/stderr through a pipe during
  command execution. This is necessary because commands such as `-version`,
  `-formats`, `-codecs`, and `-filters` do not rely exclusively on `av_log`.

Acceptance:

- `output/android/arm64-v8a/libffmpeg_jni.so` exists.
- Java can call `FFmpeg.version()`.
- A simple FFmpeg command returns a meaningful exit code.
- Java can display captured FFmpeg CLI output for `-version` and `-formats`.

Remaining CLI work:

- reset global CLI state between invocations
- route FFmpeg logs and progress to Java callbacks
- define cancellation behavior
- protect output capture if multiple app threads attempt to execute commands
  concurrently

### Phase 4: Java Sample App

Status: complete for the Java-only command/debug sample with device regression
coverage.

Implemented project:

```text
sample-java/
```

- Create Java-only Android sample project.
- Add Java wrapper class for JNI methods.
- Add `MainActivity.java`.
- Package native libraries for `arm64-v8a`.
- Demonstrate FFmpeg CLI information commands.
- Add instrumentation tests for core JNI and output-capture behavior.

Implementation notes:

- The sample uses Android Gradle Plugin `8.9.3`.
- The verified local build used JDK 17 and Gradle 8.13:

  ```bash
  cd sample-java
  JAVA_HOME=/Users/haoxiqiang/Library/Java/JavaVirtualMachines/jbr-17.0.6/Contents/Home \
  /Users/haoxiqiang/.gradle/wrapper/dists/gradle-8.13-bin/5xuhj0ry160q40clulazy9h7d/gradle-8.13/bin/gradle \
    --offline :app:assembleDebug :app:assembleDebugAndroidTest
  ```

- No Kotlin plugin or Kotlin source is used.
- `sample-java/app` references shared Java sources from the repository root
  `java/` directory.
- `sample-java/app` packages native libraries from `output/android/`.
- The sample screen can call `FFmpeg.version()` and execute arbitrary FFmpeg
  argument strings through `FFmpeg.executeWithOutput(...)`.
- The output panel is vertically and horizontally scrollable so long FFmpeg
  output can be inspected on device.
- Preset commands currently include:
  - `-version`
  - `-hide_banner -formats`
  - `-hide_banner -codecs`
  - `-hide_banner -filters`
- The verified debug APK contains `lib/arm64-v8a/libffmpeg.so` and
  `lib/arm64-v8a/libffmpeg_jni.so`.
- The sample includes `FFmpegRegressionInstrumentation`, a dependency-free
  instrumentation runner that verifies:
  - `FFmpeg.version()`
  - `ffmpeg -version`
  - `ffmpeg -hide_banner -formats`

Verified device regression command:

```bash
adb shell am instrument -w \
  com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
```

Verified emulator result:

```text
INSTRUMENTATION_RESULT: command_formats=PASS
INSTRUMENTATION_RESULT: command_version=PASS
INSTRUMENTATION_RESULT: failures=0
INSTRUMENTATION_RESULT: summary=PASS
INSTRUMENTATION_RESULT: version_api=PASS 8.1.2
INSTRUMENTATION_CODE: 0
```

Acceptance:

- Sample builds with Gradle.
- Instrumentation APK builds with Gradle.
- No Kotlin source or Kotlin Gradle plugin is used.
- App loads `libffmpeg.so` and `libffmpeg_jni.so`.
- App can display FFmpeg version, command result, and captured command output.
- Device regression runner passes on `emulator-5554`.

Remaining sample work:

- add real media-file commands using app-local input/output paths
- add sample assets or generated app-local media for transcode/extract tests
- add callback-driven progress rendering once native progress callbacks exist

### Phase 5: Unified Entry and Multi-ABI Validation

Status: complete for the vanilla FFmpeg CMake path across all supported ABIs.

Implemented foundation:

```text
ffmpeg-android-maker-cmake.sh
```

- Extend from `arm64-v8a` to:
  - `armeabi-v7a`
  - `x86_64`
  - `x86`
- Keep CLI flags for selecting ABIs.
- Keep current external-library enable flags compatible where practical.

Implementation notes:

- The CMake entry runs the static FFmpeg build first.
- It then builds `libffmpeg.so` and `libffmpeg_jni.so` for every selected ABI.
- It writes Android-facing output to `output/android/<abi>/`.
- It checks dynamic dependencies for `TEXTREL`.
- It fails if the CMake output depends on split FFmpeg shared libraries such as
  `libavcodec.so` or `libavformat.so`.
- The argument forwarding path was verified with single-ABI and multi-ABI
  selections, so the static prebuild and CMake wrapper build now operate on
  the same selected ABI list.

Verified package-shape command:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64
```

Verified output:

```text
output/android/arm64-v8a/libffmpeg.so
output/android/arm64-v8a/libffmpeg_jni.so
output/android/x86_64/libffmpeg.so
output/android/x86_64/libffmpeg_jni.so
```

Verified additional ABI commands:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=armeabi-v7a

ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=x86
```

Verified additional ABI output:

```text
output/android/armeabi-v7a/libffmpeg.so
output/android/armeabi-v7a/libffmpeg_jni.so
output/android/x86/libffmpeg.so
output/android/x86/libffmpeg_jni.so
```

Dynamic dependency inspection did not find `TEXTREL` and did not find split
FFmpeg shared-library dependencies for `arm64-v8a`, `armeabi-v7a`, `x86_64`,
or `x86`.

Acceptance:

- Per-ABI `libffmpeg.so` and `libffmpeg_jni.so` exist.
- CI or local matrix can build each ABI independently.

Remaining work:

- validate broader external-library combinations in the static/CMake path

### Phase 6: Release Packaging and SDK Surface

Status: complete for the initial local Android library/AAR packaging path.

Implemented module:

```text
sample-java/ffmpeg/
```

The current packaging path creates a local Android library module that can be
consumed by the sample app and assembled into a release AAR.

Implemented work:

- Added AAR packaging for:
  - Java wrapper classes
  - `jni/<abi>/libffmpeg.so`
  - `jni/<abi>/libffmpeg_jni.so`
  - `assets/ffmpeg/LICENSE-BUILD-SCRIPTS.txt`
  - `assets/ffmpeg/NOTICE.txt`
- The sample app now depends on `project(":ffmpeg")` instead of directly
  attaching root Java sources and native libraries.
- The library module references Java sources from `../../java`.
- The library module packages native libraries from `../../output/android`.
- Consumer ProGuard rules keep `com.haoxiqiang.ffmpeg.FFmpeg` and
  `FFmpeg.Result`.

Verified build command:

```bash
cd sample-java
JAVA_HOME=/Users/haoxiqiang/Library/Java/JavaVirtualMachines/jbr-17.0.6/Contents/Home \
/Users/haoxiqiang/.gradle/wrapper/dists/gradle-8.13-bin/5xuhj0ry160q40clulazy9h7d/gradle-8.13/bin/gradle \
  --offline :app:assembleDebug :app:assembleDebugAndroidTest :ffmpeg:assembleRelease
```

Verified release AAR:

```text
sample-java/ffmpeg/build/outputs/aar/ffmpeg-release.aar
```

Verified AAR contents:

```text
assets/ffmpeg/LICENSE-BUILD-SCRIPTS.txt
assets/ffmpeg/NOTICE.txt
classes.jar
jni/arm64-v8a/libffmpeg.so
jni/arm64-v8a/libffmpeg_jni.so
jni/x86_64/libffmpeg.so
jni/x86_64/libffmpeg_jni.so
proguard.txt
```

Verified device regression after consuming the library module:

```text
INSTRUMENTATION_RESULT: command_formats=PASS
INSTRUMENTATION_RESULT: command_version=PASS
INSTRUMENTATION_RESULT: failures=0
INSTRUMENTATION_RESULT: summary=PASS
INSTRUMENTATION_RESULT: version_api=PASS 8.1.2
INSTRUMENTATION_CODE: 0
```

The latest regression was run on an `arm64-v8a` emulator after assembling an
APK and release AAR that both contained `arm64-v8a` and `x86_64` native
libraries.

Remaining packaging work:

- Decide final Maven coordinates and versioning.
- Decide whether release artifacts should additionally support ABI-split AARs.
- Add a published artifact verification task or script.

### Phase 7: External Libraries in CMake Path

Status: complete for the initial multi-ABI `libopus` validation path.

The legacy Bash path supports multiple external libraries. The static/CMake
aggregation path now reuses the existing argument parser and component scripts
for enabled external libraries.

Implemented work:

- The static entry builds `${EXTERNAL_LIBRARIES[@]}` before FFmpeg for each
  selected ABI.
- External component installs are written under `build/external/<abi>/`.
- Component-provided `FFMPEG_EXTRA_LD_FLAGS` and
  `EXTRA_BUILD_CONFIGURATION_FLAGS` are applied before the static FFmpeg
  configure step.
- The CMake shared wrapper receives `FFMPEG_EXTERNAL_ROOT` and folds external
  static archives from `build/external/<abi>/lib/*.a` into `libffmpeg.so`.

Verified command:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64 --enable-libopus
```

Verified result:

- `build/external/arm64-v8a/lib/libopus.a` exists.
- `build/external/x86_64/lib/libopus.a` exists.
- FFmpeg config enables `CONFIG_LIBOPUS`,
  `CONFIG_LIBOPUS_DECODER`, and `CONFIG_LIBOPUS_ENCODER` for both ABIs.
- `output/android/arm64-v8a/` and `output/android/x86_64/` both contain
  `libffmpeg.so` and `libffmpeg_jni.so`.
- Dynamic dependency inspection does not find `TEXTREL`, split FFmpeg shared
  libraries, or `libopus.so`.
- `libffmpeg_jni.so` still exports the expected Java and CLI entry symbols.

Remaining external-library work:

- Validate more LGPL libraries with transitive archives.
- Validate GPL-enabled builds separately and document the resulting licensing
  obligations.
- Replace the current sorted archive glob with explicit ordering if a library
  combination exposes link-order sensitivity.

## Open Questions

- Should `libffmpeg.so` include all default FFmpeg components, or should the
  first CMake version use a reduced codec/muxer/filter set?
- Which CLI commands must be supported first in the sample?
- Is GPL support required in the first release path, or should the first
  deliverable stay LGPL-only?
