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

Start with a small, stable Java API:

```java
public final class FFmpeg {
  public static native String version();
  public static native int execute(String[] args);
}
```

Do not start with a fully asynchronous API. Once the basic command path is
stable, extend it with:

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

- identify FFmpeg 8.1.2 `fftools/ffmpeg.c` entry points
- rename or wrap `main`
- reset global state between invocations
- map `argv` from Java strings
- route FFmpeg logs to Android logcat and later to Java callbacks
- define cancellation semantics

### Android Sample

The sample should be a normal Android Gradle project:

- Java only
- no Kotlin plugin
- `MainActivity.java`
- native libraries loaded with `System.loadLibrary`
- simple UI for command input and log display
- sample command using app-accessible files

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
- The static entry currently supports vanilla FFmpeg only. External libraries
  will be wired after the `libffmpeg.so` aggregation path is stable.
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

Status: complete for the initial JNI load/version path.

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
- Link `ffmpeg_jni` against `ffmpeg`.
- Route basic native logs to logcat.

Implementation notes:

- `libffmpeg_jni.so` depends on `libffmpeg.so` and `liblog.so`.
- Java class name is `com.haoxiqiang.ffmpeg.FFmpeg`.
- `FFmpeg.version()` returns FFmpeg's `av_version_info()`.
- `FFmpeg.execute(new String[] {"-version"})` logs the FFmpeg version and
  returns `0`.
- Other commands currently return `-38` (`RESULT_UNSUPPORTED`) until the
  FFmpeg `fftools` command path is integrated.

Acceptance:

- `output/android/arm64-v8a/libffmpeg_jni.so` exists.
- Java can call `FFmpeg.version()`.
- A simple FFmpeg command returns a meaningful exit code.

Remaining CLI work:

- identify the correct FFmpeg 8.1.2 `fftools` entry points
- include or adapt `fftools` sources in the JNI target
- reset global CLI state between invocations
- map Java `String[]` to native `argv`
- route FFmpeg logs and progress to Java callbacks
- define cancellation behavior

### Phase 4: Java Sample App

Status: next.

- Create Java-only Android sample project.
- Add Java wrapper class for JNI methods.
- Add `MainActivity.java`.
- Package native libraries for `arm64-v8a`.
- Demonstrate one command against sample/app-local media paths.

Acceptance:

- Sample builds with Gradle.
- No Kotlin source or Kotlin Gradle plugin is used.
- App loads `libffmpeg.so` and `libffmpeg_jni.so`.
- App can display FFmpeg version and command result.

### Phase 5: Multi-ABI and Packaging

Status: planned.

- Extend from `arm64-v8a` to:
  - `armeabi-v7a`
  - `x86_64`
  - `x86`
- Add AAR packaging if desired.
- Keep CLI flags for selecting ABIs.
- Keep current external-library enable flags compatible where practical.

Acceptance:

- Per-ABI `libffmpeg.so` and `libffmpeg_jni.so` exist.
- Optional AAR contains all selected ABIs.
- CI or local matrix can build each ABI independently.

## Open Questions

- Should `libffmpeg.so` include all default FFmpeg components, or should the
  first CMake version use a reduced codec/muxer/filter set?
- Which CLI commands must be supported first in the sample?
- Is GPL support required in the first release path, or should the first
  deliverable stay LGPL-only?
- Should AAR packaging be part of the first implementation milestone or a later
  packaging milestone?
