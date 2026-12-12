# Android SDK and sample

Run from the repository root with [SDK and NDK paths set](../docs/build-flow.md).
For ExoPlayer, follow the [Media3 extension guide](ffmpeg-media3/README.md).

## Build the core AAR

```bash
./android/gradlew -p android :ffmpeg:verifyAbiSplitAars
```

| Gradle property | Effect |
| --- | --- |
| `-PffmpegProfile=cloak-remux` | Gradle default. Both ARM ABIs, API 26. `cloak-remux-min` uses the same defaults. |
| `-PffmpegProfile=default` | All four ABIs, API 21. Matches the `build.sh` default. |
| `-PffmpegAbis=arm64-v8a,x86_64` | Package only the listed ABIs. |
| `-PffmpegAndroidApi=26` | Set the native API and the SDK and sample `minSdk`. |
| `-PffmpegPrebuilt=true` | Skip the native build. Each selected `output/android/<abi>/` needs a matching `libffmpeg.so` and `manifest.json`. Gradle checks the profile, API, source and SHA-256. |

Outputs under `android/ffmpeg/build/outputs/aar/`

- `ffmpeg-release.aar` bundles all selected ABIs.
- `abi/ffmpeg-release-<abi>.aar` contains one ABI.

## Publish to local Maven

```bash
./android/gradlew -p android :ffmpeg:publishReleasePublicationToLocalReleaseRepository
```

This verifies both variants and writes them to `android/ffmpeg/build/repo/`.
Use `com.haoxiqiang.ffmpeg:ffmpeg-android:0.1.0-local` for the combined AAR.
Append an ABI classifier such as `:arm64-v8a` for one architecture.

## Optional Kotlin extensions

[ffmpeg-ktx](ffmpeg-ktx/README.md) adds `Session.await()`, `SafCommand.await()`
and one-shot event flows. Enable it with `-PffmpegKtx=true` when publishing.
Java-only consumers keep the same dependencies.

## Storage Access Framework

Use `SafCommand` on a worker thread with one readable input and a new writable
output from the system document picker. Keep both URI grants until it returns.
The command requires one `-i` and an explicit output format.

```java
SafCommand command = new SafCommand(context, new String[] {
    "-i", source.toString(), "-c", "copy", "-f", "mp4", destination.toString()
});
FFmpeg.Result result = command.execute();
```

The default opens provider descriptors directly. A failed direct write can
leave a partial file. Never reuse the input document as the output, including
through a different URI. Use trusted options and check the exit code. Provider
errors may throw `IOException` or `SecurityException`.

- For a pipe output, use a streaming muxer or fragmented MP4 with
  `-movflags +frag_keyframe+empty_moov`.
- For a non-seekable input that needs random access, choose `TEMPORARY` for input.
- For ordinary MP4 on a pipe, or options that reopen the output such as
  `+faststart`, choose `TEMPORARY` for output. This mode copies to the provider
  only after successful conversion. The final copy is not atomic.

```java
SafCommand command = new SafCommand(context, new String[] {
    "-i", source.toString(), "-c", "copy", "-movflags", "+faststart",
    "-f", "mp4", destination.toString()
}, SafCommand.Access.DIRECT, SafCommand.Access.TEMPORARY);
```

Temporary files use the app cache and are deleted on return. Each command runs
once. Set log and progress callbacks before submission. Call `command.cancel()`
from another thread to stop the operation. A queued command waits for the
current session to leave the CLI lock before returning `FFmpeg.RESULT_CANCELLED`.
Rebuild old minimum-profile binaries to include the fd protocol and the JNI
helper for cancellable pipe I/O.

## Device regression

Replace `x86_64` with your device ABI. Gradle builds the core and the Media3
bridge in one invocation. For prebuilt headers, see [Media3 packaging](ffmpeg-media3/README.md#publish-the-extension-and-core-sdk).

```bash
./android/gradlew -p android -PffmpegProfile=cloak-remux-min \
  -PffmpegAbis=x86_64 :app:assembleDebug :app:assembleDebugAndroidTest
./tools/verify/device.sh
```

The script installs both APKs through `adb` and requires `summary=PASS`.
Tests cover MP4 tracks and faststart, stream copy, local HLS, TS, Matroska,
WebM, AAC encoding, packet trimming, rotation removal, session cancellation,
100 repeat executions and [Media3 playback](ffmpeg-media3/README.md#verify-playback).
The minimal profile skips WAV tests.

## Regenerate test media

Tests use the bundled clips. To regenerate them, install host FFmpeg 9.1
with libx264, libopus, libmp3lame and libx265.

```bash
(
  cd android/app/src/androidTest/assets || exit 1
  ffmpeg -y -f lavfi -i color=c=red:size=64x64:rate=10 -frames:v 10 -c:v libx264 \
    -profile:v baseline -pix_fmt yuv420p -threads 1 -bitexact video.mp4
  ffmpeg -y -f lavfi -i anullsrc=r=44100:cl=mono -t 1 -c:a aac -bitexact audio.m4a
)
./tools/verify/media-fixtures.sh
```
