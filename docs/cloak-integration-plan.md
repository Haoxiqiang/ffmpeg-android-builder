# Cloak Integration Plan

This note tracks how the CMake/AAR output can replace Cloak's current
FFmpegKit dependency without preserving FFmpegKit's JNI implementation.

Source report:

```text
/Users/haoxiqiang/workspace/cloak/docs/engineering/ffmpeg-report.md
```

Agent-oriented handoff:

```text
docs/cloak-agent-handoff.md
```

## Current Cloak Requirement

Cloak currently uses `ffmpeg-kit-v6.0.LTS.aar` for one production path:

```text
cloak-android/app/src/main/java/net/quetta/browser/export/CommonMp4Merger.java
```

The command shape is:

```text
-i <videoPath>
[-i <audioPath> -map 0:v -map 1:a]
-c copy
-movflags +faststart
-y
<outputMp4Path>
```

This is a remux workflow. It does not require GPL codecs or external encoder
libraries. The important FFmpeg capabilities are:

- local file input and output
- MPEG-TS/HLS-exported stream demuxing
- MP4/MOV muxing with `+faststart`
- stream copy of common HLS codecs such as H.264/H.265 and AAC
- async completion, log, and progress/statistics delivery at the Java layer

## Friendly Build Profile

Use the Cloak-oriented profile:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh --profile=cloak-remux
```

Profile behavior:

- Defaults to Cloak's currently shipped Android ABI scope:
  `armeabi-v7a,arm64-v8a`.
- Defaults Android API level to `26`, matching the current FFmpegKit AAR
  manifest.
- Keeps GPL disabled and does not enable external codec libraries.
- Adds FFmpegKit-adjacent configure flags that are compatible with the current
  CMake/JNI wrapper:
  - `--disable-autodetect`
  - `--enable-small`
  - `--enable-version3`
  - `--disable-doc`
  - `--disable-htmlpages`
  - `--disable-indev=android_camera`

Explicit command-line arguments still override profile defaults:

```bash
./ffmpeg-android-maker-cmake.sh --profile=cloak-remux -abis=arm64-v8a -android=28
```

## Minimal Remux Profile

Use the minimal profile when binary size is more important than broad FFmpeg
feature coverage:

```bash
ANDROID_SDK_HOME=/Users/haoxiqiang/Library/Android/sdk \
ANDROID_NDK_HOME=/Users/haoxiqiang/Library/Android/sdk/ndk/27.0.12077973 \
./ffmpeg-android-maker-cmake.sh --profile=cloak-remux-min
```

The minimal profile starts from the friendly profile defaults, then adds
`--disable-everything` and explicitly enables the following local media components:

- protocols: `file`, `pipe`
- demuxers: `aac`, `ac3`, `eac3`, `h264`, `hevc`, `hls`, `m4v`, `matroska`, `mov`, `mp3`,
  `mpegts`
- muxers: `ipod`, `mov`, `mp4`
- parsers: `aac`, `ac3`, `h264`, `hevc`, `mpegaudio`, `opus`
- decoders: `aac`, `ac3`, `eac3`, `h264`, `hevc`, `mp3`, `opus`
- bitstream filters: `aac_adtstoasc`, `h264_mp4toannexb`,
  `hevc_mp4toannexb`, `trim`, `side_data`
- encoder: native `aac`
- audio: `swresample`, `aresample`, `aformat`, `anull`, `atrim`

This profile is intended to support Cloak's copy-remux command shape:

```text
-i <videoPath> [-i <audioPath> -map 0:v -map 1:a] -c copy -movflags +faststart -y <outputMp4Path>
```

FFmpeg selects additional CLI filters automatically, including crop, format,
rotate and transpose. Network protocols, video encoding and lavfi input stay
disabled. See [9.1 examples](../README_EN.md#local-media-with-ffmpeg-91).

## Intentional Differences from FFmpegKit

The current replacement output is not an FFmpegKit-compatible drop-in:

- Native packaging is a single `libffmpeg.so` for Cloak profiles, not split
  `libav*.so` plus `libffmpegkit.so`.
- Java APIs live under `com.haoxiqiang.ffmpeg.FFmpeg`; Cloak should later add a
  small project-local adapter for its export flow instead of depending on
  `com.arthenica.ffmpegkit`.
- `--disable-programs` is not enabled in the profile yet. The JNI wrapper
  compiles selected `fftools` sources into the Cloak profile's `libffmpeg.so`,
  and the current build still relies on generated `fftools` resources from the
  static FFmpeg build directory. We should only add `--disable-programs` after
  the wrapper no longer depends on those generated files.
- `--enable-lto`, `--enable-jni`, and `--enable-v4l2-m2m` are not profile
  defaults. They are not required for Cloak's remux path and can be evaluated
  later if binary size or hardware acceleration needs justify them.
- FFmpegKit reported `--disable-postproc`, but FFmpeg 9.1's configure help no
  longer exposes that switch in this source tree. The profile omits it and the
  CMake package still does not ship a `libpostproc.so`.

## Cloak Migration Plan

1. Build and publish a local LGPL-only AAR from this repository with
   `--profile=cloak-remux`.
2. In Cloak, replace the direct FFmpegKit AAR/JAR dependency with the new AAR in
   `third_party/android_deps`.
3. Replace `CommonMp4Merger`'s direct `FFmpegKit.executeWithArgumentsAsync(...)`
   call with a Cloak-owned adapter that:
   - runs `FFmpeg.executeWithOutput(...)` on a background executor;
   - maps exit code `0` to success;
   - logs native callback output in dev mode;
   - reports output size from the destination file length after completion.
4. Remove FFmpegKit-specific ProGuard rules and keep the new wrapper package:

   ```proguard
   -keep class com.haoxiqiang.ffmpeg.FFmpeg { *; }
   -keep class com.haoxiqiang.ffmpeg.FFmpeg$Result { *; }
   -keep class com.haoxiqiang.ffmpeg.FFmpeg$LogCallback { *; }
   -keep class com.haoxiqiang.ffmpeg.FFmpeg$ProgressCallback { *; }
   ```

5. Validate on device/emulator with representative HLS exports:
   - single video track
   - separate video and audio tracks
   - `file://` output path and plain absolute output path
   - failure path for incompatible or corrupt TS input

## Open Follow-Ups

- Decide whether Cloak still wants ARM-only release artifacts or also wants an
  `x86_64` debug/emulator AAR.
- Decide whether the published artifact should be an all-ABI AAR, ABI-split
  AARs, or both.
- Add a focused remux instrumentation sample once a Cloak-compatible test media
  fixture exists.
- Revisit `--disable-programs` after the JNI bridge no longer needs generated
  `fftools` resources from the FFmpeg program build.
