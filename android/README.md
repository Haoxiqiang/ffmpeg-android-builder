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

## Device regression

The sample links the Media3 bridge, which needs FFmpeg headers. Export them
alongside the native library. Replace `x86_64` in both commands to match your device.

```bash
./build.sh --profile=cloak-remux-min -abis=x86_64 --export-static
./android/gradlew -p android -PffmpegPrebuilt=true -PffmpegProfile=cloak-remux-min \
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
