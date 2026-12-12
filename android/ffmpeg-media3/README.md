# Media3 FFmpeg playback

The sample's **Media3 FFmpeg Player** opens a [20-second sync clip](../fixture.md).
Use **Open video** for a local document. Playback starts in **FFmpeg only**.
The diagnostics report the actual decoder names from ExoPlayer. For the built-in
clip, expect `ffmpeg8.1.2-h264` and `ffmpeg8.1.2-aac` with FFmpeg 8.1.2.
The file picker uses Android's Storage Access Framework without broad storage access.

## Build and publish

From the repository root, configure the Android SDK and NDK as described in
[the build guide](../../docs/build-flow.md). Install CMake 3.22+ and Ninja
on PATH. The Gradle build runs the core SDK build, then links the JNI bridge
using the same NDK, ABI, native API and generated FFmpeg headers.

```sh
./android/gradlew -p android -PffmpegProfile=cloak-remux-min -PffmpegAbis=arm64-v8a \
  :ffmpeg-media3:publishReleasePublicationToLocalReleaseRepository \
  :app:assembleDebug :app:assembleDebugAndroidTest
```

The publication task verifies both AARs, then writes them into the same local
repository at `android/ffmpeg/build/repo/`. The default Gradle profile is
`cloak-remux` (API 26, both ARM ABIs). Use `-PffmpegProfile=default` for the
API 21 configuration. With `-PffmpegPrebuilt=true`, keep the matching
`output/static/include/<abi>` trees in addition to the core binaries and
manifests. Use `-PffmpegNdkHome` to point to the same revision elsewhere.

## Use from an Android app

Enable AndroidX. Configure Google Maven, Maven Central and the local repository
in settings.gradle. Keep the two local artifacts from the same build together.
The example coordinate is for local testing and is overwritten on each publication.

```groovy
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
        maven { url = uri("/path/to/ffmpeg-android-maker/android/ffmpeg/build/repo") }
    }
}
```

```groovy
dependencies {
    implementation "com.haoxiqiang.ffmpeg:ffmpeg-media3:0.1.0-local"
    implementation "androidx.media3:media3-ui:1.8.0" // only for PlayerView
}
```

The published extension transitively supplies ExoPlayer, Media3 Decoder and
`ffmpeg-android`. Copying just the bridge AAR loses those dependencies.
Keep Media3 artifacts at 1.8.0 because the renderers use unstable APIs.

```java
import androidx.media3.common.MediaItem;
import androidx.media3.exoplayer.ExoPlayer;
import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegRenderersFactory;

// In an Activity. playerView is a Media3 PlayerView and uri a readable local Uri.
FfmpegRenderersFactory factory = new FfmpegRenderersFactory(this)
        .setDecoderMode(DecoderMode.FFMPEG_ONLY);
ExoPlayer player = new ExoPlayer.Builder(this).setRenderersFactory(factory).build();
playerView.setPlayer(player);
player.setMediaItem(MediaItem.fromUri(uri));
player.prepare();
player.play();
```

Detach PlayerView and release the player when leaving the screen. When switching
between CPU and MediaCodec output, recreate the Surface before attaching a new
player. The sample demonstrates lifecycle, seek position and mode restoration.

| DecoderMode | Track selection |
| --- | --- |
| FFMPEG_ONLY | Only FFmpeg audio and video renderers |
| PREFER_FFMPEG | FFmpeg first, platform for unsupported tracks (factory default) |
| PREFER_SYSTEM | Platform first, FFmpeg for unsupported tracks |
| SYSTEM_ONLY | Only platform audio and video renderers |

Preference controls initial selection per track. It does not retry midstream
decoder failures. Text and metadata renderers follow Media3 defaults.

## Scope and verification

Media3 extracts MP4 samples and owns buffering, timing, seek and audio output.
The extension decodes clear H.264 8-bit SDR to an Android Surface and AAC-LC
mono/stereo to 16-bit PCM. It does not provide DRM, HDR, HEVC or network
playback support. Each player owns its codec contexts and never invokes the CLI.
The core SDK owns libffmpeg.so. The extension only packages libffmpeg_media3.so.
Retain both artifacts' notices and check the chosen FFmpeg configuration before
redistribution. The adapted audio source is from
[AndroidX Media3 1.8.0](https://github.com/androidx/media/tree/1.8.0/libraries/decoder_ffmpeg).

After the build above, verify the independent consumer and run device checks
with adb on PATH and a matching emulator selected.

```sh
./android/gradlew -p tests/media3-consumer -Pabis=arm64-v8a -Papi=26 verifyPlaybackApk
./tools/verify/device.sh
```

The independent APK only declares the published extension. Its check compares
all packaged native entries against the two expected libraries per ABI. Device
tests require both decoder names, advancing audio, first frame, ordered video
timestamps, seek and pause recovery, delayed final frame, switching and errors.
The sync check samples video PTS against the audio-backed player clock after
two seconds of warm-up, with a 100 ms P95 limit. It does not measure physical
speaker or panel latency. Use the flashing dial and beeps for a manual check.
