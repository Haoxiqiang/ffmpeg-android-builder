# CMake Android Package Design

This document tracks the current CMake-driven Android package shape.

## Target Artifact

The CMake build produces one Android-facing native library per ABI:

```text
output/android/<abi>/libffmpeg.so
```

`libffmpeg.so` contains:

- FFmpeg static archives linked into one shared library
- enabled external static archives linked into the same shared library
- the Android JNI bridge used by `com.haoxiqiang.ffmpeg.FFmpeg`
- the FFmpeg `fftools` CLI entry point used by `FFmpeg.execute(...)`

The Java wrapper loads only:

```java
System.loadLibrary("ffmpeg");
```

## Build Flow

The CMake package entry point is:

```bash
./ffmpeg-android-maker-cmake.sh
```

It performs these steps:

1. runs `ffmpeg-android-maker-static.sh` to build static FFmpeg archives
2. configures `cmake/ffmpeg-shared`
3. links `libffmpeg.so` for each selected ABI
4. strips the resulting shared library
5. checks dynamic dependencies for `TEXTREL` and split FFmpeg `.so`
   dependencies

## CMake Inputs

The CMake project requires:

- `FFMPEG_STATIC_ROOT`: static FFmpeg install root for the ABI
- `FFMPEG_SOURCE_DIR`: FFmpeg source tree
- `FFMPEG_BUILD_DIR`: FFmpeg build tree containing generated headers/resources
- `FFMPEG_EXTERNAL_ROOT`: optional external library install root
- `FFMPEG_OUTPUT_DIR`: output directory for `libffmpeg.so`

## JNI Scope

The Java API intentionally stays small:

```java
public final class FFmpeg {
  public static native String version();
  public static native int execute(String[] args);
  public static Result executeWithOutput(String[] args);
  public static native void setLogCallback(LogCallback callback);
  public static native void setProgressCallback(ProgressCallback callback);
  public static native void cancel();
}
```

Command execution is synchronous. App code should call it from a background
thread for commands that may take noticeable time.

## Android Packaging

The Android library module under `sample-java/ffmpeg` packages:

- Java wrapper classes from `java/`
- native libraries from `output/android/<abi>/`
- build-script license and FFmpeg notice assets
- consumer ProGuard rules

Expected AAR native contents:

```text
jni/<abi>/libffmpeg.so
```

## Validation

Focused validation for the CMake package:

```bash
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a
```

After a build, confirm:

- `output/android/<abi>/libffmpeg.so` exists
- dynamic dependency inspection has no `TEXTREL`
- dynamic dependency inspection has no split FFmpeg libraries such as
  `libavcodec.so`
- the sample Android library can assemble and verify its release AAR
