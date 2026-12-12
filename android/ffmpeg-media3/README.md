# FFmpeg playback for Media3

For local MP4 playback, each player owns its FFmpeg decoders. Media3 handles
extraction, buffering, timing, seeking and audio output.

| Input | Output |
| --- | --- |
| H.264, 8-bit SDR | Android Surface |
| AAC-LC, mono or stereo | 16-bit PCM |

The extension does not support DRM, HDR, HEVC or network playback.

## Publish the extension and core SDK

Run from the repository root with the [SDK and NDK configured](../../docs/build-flow.md),
CMake 3.22+ and Ninja on `PATH`. This example targets ARM64 and API 26.

```bash
./android/gradlew -p android -PffmpegProfile=cloak-remux-min \
  -PffmpegAbis=arm64-v8a :ffmpeg-media3:publishReleasePublicationToLocalReleaseRepository
```

Gradle builds the core first and reads `build/ffmpeg-static/<abi>/include/` directly.
With `-PffmpegPrebuilt=true` it reuses local headers only if the native cache
key matches the manifest. To transfer a prebuilt SDK, add `--export-static` to
`build.sh` and copy `output/static/include/<abi>/` with `output/android/<abi>/`.
Match the [Gradle settings](../README.md#build-the-core-aar) to the native build.
If the NDK moved, pass `-PffmpegNdkHome=/path/to/ndk` with the same revision.

Publishing verifies both AARs and replaces their `0.1.0-local` artifacts in
`android/ffmpeg/build/repo/`. The core supplies `libffmpeg.so`, the extension
supplies `libffmpeg_media3.so`. Keep both artifacts and their notices together.
The audio decoder adapts [AndroidX Media3 1.8.0](https://github.com/androidx/media/tree/1.8.0/libraries/decoder_ffmpeg).

## Add playback to an app

Enable AndroidX. Add the local repository to `settings.gradle`.

```groovy
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
        maven { url = uri("/path/to/ffmpeg-android-builder/android/ffmpeg/build/repo") }
    }
}
```

In the app's `build.gradle`, use the Maven dependency to pull in ExoPlayer,
Media3 Decoder and the core SDK. Keep Media3 at 1.8.0 because the renderers use unstable APIs.

```groovy
dependencies {
    implementation "com.haoxiqiang.ffmpeg:ffmpeg-media3:0.1.0-local"
    implementation "androidx.media3:media3-ui:1.8.0" // for PlayerView
}
```

Create the player in an Activity with a `PlayerView` and a readable local `Uri`.

```java
import androidx.media3.common.MediaItem;
import androidx.media3.exoplayer.ExoPlayer;
import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegRenderersFactory;

FfmpegRenderersFactory factory = new FfmpegRenderersFactory(this)
        .setDecoderMode(DecoderMode.FFMPEG_ONLY);
ExoPlayer player = new ExoPlayer.Builder(this).setRenderersFactory(factory).build();
playerView.setPlayer(player);
player.setMediaItem(MediaItem.fromUri(uri));
player.prepare();
player.play();
```

| `DecoderMode` | Initial selection per audio or video track |
| --- | --- |
| `PREFER_FFMPEG` (factory default) | Use FFmpeg if supported, otherwise the platform |
| `PREFER_SYSTEM` | Use the platform if supported, otherwise FFmpeg |
| `FFMPEG_ONLY` (sample default) | FFmpeg only |
| `SYSTEM_ONLY` | Platform only |

Decoder failures during playback do not trigger a retry. Media3 handles text
and metadata as usual. Detach the view and release the player on exit. When
switching between CPU and MediaCodec output, recreate the Surface before attaching
the next player. See [Media3PlayerActivity](../app/src/main/java/com/haoxiqiang/ffmpegsample/Media3PlayerActivity.java).

## Verify playback

After building the core from source, run `./tests/shell/media3-headers.sh arm64-v8a`
to check local and exported headers, including missing and mismatched versions.

After publishing, check that an app depending only on the extension packages
exactly the two expected native libraries per ABI.

```bash
./android/gradlew -p tests/media3-consumer -Pabis=arm64-v8a -Papi=26 verifyPlaybackApk
```

Run the [device tests](../README.md#device-regression) with the same ABI.
They check decoder names, audio progress, first and last frames, timestamp
order, seeking, pause recovery, mode switches and errors. After two seconds
of warm-up, the 95th percentile of video timestamp drift against the player
clock must stay within 100 ms. This excludes speaker and display latency.

In **Media3 FFmpeg Player**, the [20-second sync clip](../fixture.md) should
show `ffmpeg9.1-h264` and `ffmpeg9.1-aac`. Compare the dial flashes with the
beeps, or use **Open video** to pick a file without broad storage access.

## Surface output and recovery

The factory uses CPU conversion and Surface copies by default. Call
`factory.setUseOpenGl(true)` before creating the player to upload I420 planes
to GLES 2.0 instead. This path handles 8-bit 4:2:0 video with BT.601 or BT.709
coefficients and full or limited range. It still uses software decoding. A
GLES initialization or draw failure is reported to the player.

The sample Activity accepts the boolean intent extra `autoFallback`. With
**Prefer system** selected, a MediaCodec video initialization or decoding
error on supported clear AVC triggers one retry with **Prefer FFmpeg**.
The Activity replaces the Surface and restores the playback position and
play/pause state. Opening another item resets the retry allowance.

## Measure frame stages

Capture the sample with Android System Tracing or Perfetto, enabling app
tracing for `com.haoxiqiang.ffmpegsample`. Use the same clip, device and
renderer settings for each repetition. Inspect the trace with this query.

```sql
SELECT name, count(*) AS calls, round(avg(dur)/1e6, 3) AS mean_ms,
       round(max(dur)/1e6, 3) AS max_ms
FROM slice
WHERE name GLOB 'ffmpeg.*' AND dur >= 0
GROUP BY name ORDER BY name
```

AVC decoding spans `send` and `receive`. A receive call may produce no frame.
`waitForBuffer` measures decoder backpressure. Compare `convertRGBA` and
`postRGBA` with `copyI420` and `presentGLES`. Presentation includes any wait
for the Surface. `decodeAAC` runs on a separate worker. These intervals can
overlap and cannot be added to obtain end-to-end frame latency.
