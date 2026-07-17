# FFmpeg Android CMake Maker

[简体中文](README.md) | **English**

This project cross-compiles FFmpeg for Android and aggregates the usual set of
FFmpeg shared libraries into one `libffmpeg.so` per ABI. It removes the need to
package, load, and configure split libraries such as `libavcodec.so`,
`libavformat.so`, and `libavutil.so`, making the result easier to integrate
directly into an Android project or package as an AAR.

Bash scripts handle source downloads, Android NDK cross-compilation, and build
configuration. CMake then links the following into a single shared library:

- FFmpeg static libraries
- Enabled third-party static libraries such as `libopus`, `libx264`, and
  `libx265`
- The FFmpeg CLI entry point, JNI bridge, and Java API

The final output has a simple structure:

```text
output/android/<abi>/libffmpeg.so
```

The build also checks for text relocations and unexpected dependencies on
split `libav*.so` libraries.

This project is based on
[`Javernaut/ffmpeg-android-maker`](https://github.com/Javernaut/ffmpeg-android-maker).
It preserves the upstream source download and Android toolchain setup while
adding static builds, CMake aggregation, JNI, a Java sample, and an AAR module.

## Quick Start

Install the Android SDK, Android NDK, and the common build tools, including
`cmake`, `ninja`, `nasm`, `pkg-config`, `git`, `curl`, and `tar`. For a Linux
setup reference, see [`tools/docker/Dockerfile`](tools/docker/Dockerfile).

Set the absolute SDK and NDK paths:

```bash
export ANDROID_SDK_HOME=/absolute/path/to/android/sdk
export ANDROID_NDK_HOME=/absolute/path/to/android/ndk
```

Use the unified CMake build entry point:

```bash
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64
```

The generated files are:

```text
output/android/arm64-v8a/libffmpeg.so
output/android/x86_64/libffmpeg.so
```

When `-abis` is omitted, the build targets `x86`, `x86_64`, `armeabi-v7a`, and
`arm64-v8a` by default.

## Common Configuration

```bash
# Select the Android API level
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a -android=24

# Enable an external library; it is also aggregated into libffmpeg.so
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libopus

# Build all supported non-GPL external libraries
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a -all-free

# Select an FFmpeg version
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --source-tar=8.1.2
```

Supported external libraries:

- Non-GPL: `libaom`, `libdav1d`, `libmp3lame`, `libopus`, `libtwolame`,
  `libspeex`, `libvpx`, `libwebp`, `libfreetype`, `libfribidi`, `mbedtls`,
  `libbluray`, and `libxml2`
- GPL: `libx264` and `libx265`

See [`docs/external-libraries.md`](docs/external-libraries.md) for all flags and
validated combinations. Enabling `libx264` or `libx265` also enables FFmpeg's
GPL configuration. Review the corresponding license obligations before
distributing the output.

## Android Integration

Copy the required ABI directories from `output/android/` into the application's
`jniLibs` directory:

```text
app/src/main/jniLibs/
├── arm64-v8a/libffmpeg.so
└── x86_64/libffmpeg.so
```

The Java wrapper is located under `java/com/haoxiqiang/ffmpeg/` and loads the
single native library with:

```java
System.loadLibrary("ffmpeg");
```

It provides version queries, FFmpeg command execution, captured output, log and
progress callbacks, and cancellation:

```java
String version = FFmpeg.version();

FFmpeg.Result result = FFmpeg.executeWithOutput(new String[] {
    "-hide_banner", "-i", inputPath, "-c", "copy", outputPath
});
```

Command execution is synchronous and should run on a worker thread. Arguments
passed to `FFmpeg.execute(...)` must not include the `ffmpeg` program name.

`sample-java/` contains a Java-only sample application and an Android Library
module. Use it to verify the API or generate an AAR containing the Java wrapper
and `libffmpeg.so`:

```bash
cd sample-java
./gradlew -PffmpegAbis=arm64-v8a,x86_64 :ffmpeg:assembleRelease
```

The AAR is generated at:

```text
sample-java/ffmpeg/build/outputs/aar/ffmpeg-release.aar
```

## Build Entry Points

| Script | Purpose |
| --- | --- |
| `ffmpeg-android-maker-cmake.sh` | Recommended entry point; statically builds and aggregates everything into one `libffmpeg.so` |
| `ffmpeg-android-maker-static.sh` | Generates only the FFmpeg and external dependency static libraries |
| `ffmpeg-android-maker.sh` | Preserved upstream-compatible entry point; generates multiple FFmpeg shared libraries |

Downloaded sources, intermediate build files, diagnostics, and final outputs
are stored in `sources/`, `build/`, `stats/`, and `output/`. These directories
are generated and are not source-controlled state.

More implementation details:

- [`docs/build-flow.md`](docs/build-flow.md)
- [`docs/cmake-redesign-plan.md`](docs/cmake-redesign-plan.md)
- [`docs/external-libraries.md`](docs/external-libraries.md)

## License

The build scripts retain the upstream project's MIT License. See
[`LICENSE.txt`](LICENSE.txt). FFmpeg and its external libraries have their own
license requirements; verify compliance based on the enabled components and
FFmpeg configuration before distributing any binaries.
