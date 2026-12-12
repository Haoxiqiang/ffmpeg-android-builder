# Android SDK and sample

Open **Media3 FFmpeg Player** on the home screen to try the built-in MP4 or a local document. [Build and publish the Media3 extension](ffmpeg-media3/README.md) separately from the core SDK.

The `:ffmpeg` library owns the AAR and local Maven publication. The `:app` sample
consumes it and hosts device tests. The old `sample-java` path remains a symlink.

From this directory, set the SDK and NDK environment used by the repository
and run

```bash
./gradlew :ffmpeg:verifyAbiSplitAars :ffmpeg:publishReleasePublicationToLocalReleaseRepository
```

Gradle calls the native builder on each invocation. Its default profile is
`cloak-remux` with both ARM ABIs and API 26. `-PffmpegProfile=default` selects
all four ABIs and API 21. Override these defaults with
`-PffmpegAbis=arm64-v8a,x86_64` and `-PffmpegAndroidApi=26`. The API sets
both the native platform and the SDK and sample minimum Android versions.

When native outputs already exist, use `-PffmpegPrebuilt=true` with the same
profile, API and ABIs. Each selected library must have a matching
`output/android/<abi>/manifest.json` and SHA-256. Only the selected libraries
are staged for packaging.

The combined and split archives are under `ffmpeg/build/outputs/aar/` and
`ffmpeg/build/outputs/aar/abi/`. The local repository is `ffmpeg/build/repo/`.
The Maven coordinate is `com.haoxiqiang.ffmpeg:ffmpeg-android:0.1.0-local`.
Use the ABI name as a classifier for a single-ABI archive.

## Device regression

Select an ABI available on the device. For example,

```bash
./gradlew -PffmpegProfile=cloak-remux-min -PffmpegAbis=x86_64 \
  :app:installDebug :app:installDebugAndroidTest
adb shell am instrument -w \
  com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
```

Look for `summary=PASS`. All profiles exercise stream copying, MP4 track
readability, faststart, session cancellation and 100 subsequent executions.
All profiles also exercise local HLS, TS, Matroska, WebM, native AAC encoding,
packet trimming and rotation removal. The minimal profile skips WAV-specific
tests. Run `./tools/verify/media-fixtures.sh` from the repository root with
host FFmpeg 9.1 and libopus, libmp3lame and libx265 to regenerate the extra
fixtures. These encoders are only used for fixture generation.

The offline fixtures contain one second of solid red video and silence.
Recreate them from `app/src/androidTest/assets/` with

```bash
ffmpeg -f lavfi -i color=c=red:size=64x64:rate=10 -frames:v 10 -c:v libx264 \
  -profile:v baseline -pix_fmt yuv420p -threads 1 -bitexact video.mp4
ffmpeg -f lavfi -i anullsrc=r=44100:cl=mono -t 1 -c:a aac -bitexact audio.m4a
```
