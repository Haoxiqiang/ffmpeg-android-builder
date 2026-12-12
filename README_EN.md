# FFmpeg Android CMake Maker

[简体中文](README.md) · English

Build FFmpeg 9.1, its CLI and JNI bridge into one `libffmpeg.so` per ABI. The AAR bundles the Java API with the native libraries. For H.264 and AAC-LC playback in ExoPlayer, see the [Media3 extension](android/ffmpeg-media3/README.md).

## Build an arm64 AAR

Run these commands from the repository root to build the small profile for local remuxing and audio conversion. It requires Android API 26.

Install Android SDK Platform 36, the NDK, JDK 17 or 21, CMake 3.22+, Python 3, `shasum`, `pkg-config`, `curl` and `tar`. Use absolute paths without spaces. See the [Dockerfile](tools/docker/Dockerfile) for Linux dependencies.

```bash
export ANDROID_SDK_HOME="$HOME/Library/Android/sdk"
export ANDROID_NDK_HOME="$ANDROID_SDK_HOME/ndk/28.2.13676358"

./build.sh --target=aar --profile=cloak-remux-min -abis=arm64-v8a
```

Adjust the macOS SDK path and NDK revision to match your installation. Copy `android/ffmpeg/build/outputs/aar/ffmpeg-release.aar` to your application's `app/libs/` directory. Add the dependency in `app/build.gradle.kts`.

```kotlin
dependencies {
    implementation(files("libs/ffmpeg-release.aar"))
}
```

## Choose a build profile

| `--profile` | Use case | Default API / ABIs | arm64 library |
| --- | --- | --- | ---: |
| `default` | General transcoding with FFmpeg's default components | 21 / all four | 21.2 MiB |
| `cloak-remux` | Optimize for size with `--enable-small` and retain common codecs | 26 / both ARM | 15.1 MiB |
| `cloak-remux-min` | Local TS or HLS to MP4 and audio to AAC. No network protocols or video encoders | 26 / both ARM | 4.1 MiB |

Sizes refer to one `.so` from the [9.1 build matrix](docs/ffmpeg-9.1.md#matrix-results). The ARM ABIs are `armeabi-v7a` and `arm64-v8a`. The full set also includes `x86` and `x86_64`.

**The shell defaults to `default`. Direct Gradle builds default to `cloak-remux`.** Use `-android=26` to set the minimum API and `-abis=arm64-v8a,x86_64` to target an arm64 phone and an x86_64 emulator.

### Output files

| Product | Option for `./build.sh` | Output |
| --- | --- | --- |
| One JNI library and its manifest | `--target=android` (default) | `output/android/<abi>/` |
| Java API and JNI libraries | `--target=aar` | `android/ffmpeg/build/outputs/aar/ffmpeg-release.aar` |
| FFmpeg static libraries and headers | `--target=static` | `output/static/{lib,include}/<abi>/` |
| Separate FFmpeg shared libraries and headers | `--target=shared` | `output/{lib,include}/<abi>/` |

For manual integration, copy `libffmpeg.so` to `app/src/main/jniLibs/<abi>/` for each ABI you just built. Other directories may contain older builds. Update [FFmpeg.java](java/com/haoxiqiang/ffmpeg/FFmpeg.java) and the [R8 rules](android/ffmpeg/consumer-rules.pro) with the native libraries.

## Call FFmpeg from Android

Run commands on a worker thread. Pass each argument as a separate string and omit the executable name. This example converts the first audio track of a WebM file to AAC. Set `outputPath` to a writable `.m4a` path.

```java
import com.haoxiqiang.ffmpeg.FFmpeg;

// Inside a method running on a worker thread
String[] args = {
    "-i", inputPath, "-map", "0:a:0", "-vn",
    "-c:a", "aac", "-b:a", "128k", outputPath
};
FFmpeg.Result result = FFmpeg.executeWithOutput(args);
if (result.exitCode != 0) {
    android.util.Log.e("FFmpeg", result.output);
}
```

- Use `FFmpeg.execute(args)` for just the exit code and `FFmpeg.version()` for the version.
- For progress or cancellation, create a one-shot session with `FFmpeg.createSession(args)`, register a callback with `session.setProgressCallback(...)` and call `session.execute()`. Call `session.cancel()` from another thread to cancel only that session.
- Commands run serially within the process. Output capture temporarily redirects process-wide stdout and stderr and retains up to 1 MiB.

## Local media with FFmpeg 9.1

```bash
# Remux compatible streams from TS to MP4
ffmpeg -i input.ts -c copy output.mp4

# Copy the video from MKV and convert the audio to AAC
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 128k output.mp4

# Keep the first five video packets
ffmpeg -i input.mp4 -map 0:v:0 -c copy -bsf:v trim=start_type=pkt_index:start=0:end_type=pkt_index:end=5 first-five.mp4
```

For a standalone clip, start at a keyframe and account for frame reordering. Use `-bsf:v side_data=remove=displaymatrix` to discard rotation metadata.

## Build and release

- [Build options and caching](docs/build-flow.md) · Use `--abi-jobs=2 --jobs=8` for parallel builds. Add `--export-static` to export static libraries and headers alongside Android or AAR builds.
- [External libraries](docs/external-libraries.md) · Enable libopus with `--enable-libopus`. The minimum profile already decodes Opus natively. Enabling libx264 or libx265 sets `--enable-gpl`.
- [Android sample, split AARs and Maven publishing](android/README.md) · [Documentation index](docs/README.md)

Based on [Javernaut/ffmpeg-android-maker](https://github.com/Javernaut/ffmpeg-android-maker). The build scripts retain the [MIT license](LICENSE.txt). Check the licenses of FFmpeg and the selected external libraries before distribution.
