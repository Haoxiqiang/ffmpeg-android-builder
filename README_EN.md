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

## SDK build and verification

Use Python 3 and shasum in addition to the tools below. The legacy CMake
script forwards to `./build.sh --target=android`. The shell defaults to API 21
and all four ABIs. Direct Gradle builds default to cloak-remux and API 26.
The Java wrapper and JNI library must be upgraded together.

```bash
./build.sh --dry-run --profile=cloak-remux-min
./build.sh --target=aar --profile=cloak-remux-min -abis=arm64-v8a
./tests/shell/build.sh
./tests/elf/run.sh
```

[Build and cache](docs/build-flow.md) · [AAR, Maven and device tests](android/README.md)

## Local media with FFmpeg 9.1

The SDK targets FFmpeg 9.1 (Gauss). `cloak-remux-min` can copy TS or local HLS
to MP4, extract AAC with `-vn -c:a copy`, and convert WebM/MKV Opus, MP3, AC3
or EAC3 to AAC. It uses native codecs and requires no external libraries.
Pass the arguments after `ffmpeg` as separate strings to `FFmpeg.execute`.

```bash
ffmpeg -i input.webm -map 0:a:0 -vn -c:a aac -b:a 128k output.m4a
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 128k output.mp4
ffmpeg -i input.ts -c copy output.mp4
ffmpeg -i input.mp4 -map 0:v:0 -c copy -bsf:v trim=start_type=pkt_index:start=0:end_type=pkt_index:end=5 first-five.mp4
```

The last example keeps the first five video packets. For a decodable
standalone clip, start at a keyframe and account for frame reordering.
Use `-bsf:v side_data=remove=displaymatrix` to discard rotation metadata.
The minimum profile has no network protocols or video encoders. For VP8,
VP9 and AV1 WebM, use the audio-only example. See the [upgrade report](docs/ffmpeg-9.1.md).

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
./build.sh -abis=arm64-v8a,x86_64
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
./build.sh -abis=arm64-v8a -android=24

# Enable an external library; it is also aggregated into libffmpeg.so
./build.sh -abis=arm64-v8a --enable-libopus

# Build all supported non-GPL external libraries
./build.sh -abis=arm64-v8a -all-free

# Select an FFmpeg version
./build.sh -abis=arm64-v8a --source-tar=9.1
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

Open **Media3 FFmpeg Player** in the Android sample for H.264 and AAC-LC software playback, local file selection and decoder comparison. See [Media3 setup and publishing](android/ffmpeg-media3/README.md).

Copy only the selected ABI libraries from `output/android/` into the application's
`jniLibs` directory. Other ABIs may contain previous builds.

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

`android/` contains a Java-only sample application and an Android Library
module. Use it to verify the API or generate an AAR containing the Java wrapper
and `libffmpeg.so`:

```bash
cd android
./gradlew -PffmpegAbis=arm64-v8a,x86_64 :ffmpeg:assembleRelease
```

The AAR is generated at:

```text
android/ffmpeg/build/outputs/aar/ffmpeg-release.aar
```

A one-shot Session scopes callbacks and cancellation to one command. Run
execute() on a worker thread. Native commands are serialized. Output capture
temporarily redirects process stdout/stderr and retains up to 1 MiB.

```java
FFmpeg.Session session = FFmpeg.createSession(args);
session.setProgressCallback((key, value) -> android.util.Log.d(key, value));
FFmpeg.Result result = session.execute();
```

## Build Entry Points

| Script | Purpose |
| --- | --- |
| `build.sh` | Main entry point for android (default), aar, static and shared |
| `ffmpeg-android-maker-cmake.sh` | Alias for `./build.sh --target=android` |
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
