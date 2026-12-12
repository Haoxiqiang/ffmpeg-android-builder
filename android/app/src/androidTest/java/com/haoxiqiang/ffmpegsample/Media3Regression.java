package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.os.Trace;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.WindowManager;

import androidx.media3.common.C;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.exoplayer.ExoPlaybackException;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.DecoderCounters;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import androidx.media3.ui.PlayerView;

import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegLibrary;

import java.io.File;
import java.io.FileOutputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Random;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;

/** Exercise actual decoder selection and presentation, not just format declarations. */
@UnstableApi
final class Media3Regression implements AnalyticsListener {
    private final Instrumentation instrumentation;
    private final boolean useGl;
    private Media3PlayerActivity screen;
    private String video, audio;
    private boolean advancing, firstFrame;
    private volatile long lastPtsMs = -1;
    private long startedMs, firstFrameMs;

    Media3Regression(Instrumentation instrumentation, boolean useGl) {
        this.useGl = useGl;
        this.instrumentation = instrumentation;
    }

    @Override public void onAudioDecoderInitialized(EventTime t, String name, long at, long ms) {
        audio = name;
    }
    @Override public void onVideoDecoderInitialized(EventTime t, String name, long at, long ms) {
        video = name;
    }
    @Override public void onRenderedFirstFrame(EventTime t, Object output, long at) {
        if (!firstFrame) firstFrameMs = SystemClock.elapsedRealtime() - startedMs;
        firstFrame = true;
    }
    @Override public void onAudioPositionAdvancing(EventTime t, long at) {
        advancing = true;
    }

    private <T> T main(Callable<T> call) throws Exception {
        FutureTask<T> task = new FutureTask<>(call);
        instrumentation.runOnMainSync(task);
        return task.get();
    }

    private interface Condition { boolean matches(ExoPlayer player); }

    private void await(String step, Condition condition) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 15000;
        do {
            if (main(() -> {
                ExoPlayer player = screen.getPlayer();
                if (condition.matches(player)) return true;
                if (player != null && player.getPlayerError() != null) throw player.getPlayerError();
                return false;
            })) return;
            SystemClock.sleep(40);
        } while (SystemClock.elapsedRealtime() < deadline);
        String state = main(() -> {
            ExoPlayer p = screen.getPlayer();
            if (p == null) return "no player";
            DecoderCounters v = p.getVideoDecoderCounters();
            DecoderCounters a = p.getAudioDecoderCounters();
            return screen.videoDecoderName() + " state=" + p.getPlaybackState()
                    + " playing=" + p.isPlaying() + " position=" + p.getCurrentPosition()
                    + " video=" + (v == null ? -1 : v.renderedOutputBufferCount)
                    + " audio=" + (a == null ? -1 : a.renderedOutputBufferCount);
        });
        throw new AssertionError(step + " timed out: " + state + ", PTS " + lastPtsMs);
    }

    private static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    private void launch() {
        Intent intent = new Intent(instrumentation.getTargetContext(), Media3PlayerActivity.class)
                .putExtra("autoFallback", true).putExtra("useGl", useGl).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        screen = (Media3PlayerActivity) instrumentation.startActivitySync(intent);
    }

    private void startSample(Bundle result) throws Exception {
        startClip(result, Uri.parse("android.resource://" + screen.getPackageName()
                + "/" + R.raw.sample_h264_aac));
        result.putLong("media3_first_frame_ms", firstFrameMs);
    }

    void playClip(Bundle result, String id, File clip, long durationMs) throws Exception {
        launch();
        try {
            startClip(result, Uri.fromFile(clip));
            await(id + " EOS", p -> p.getPlaybackState() == Player.STATE_ENDED);
            String key = "clip_" + id.replace('-', '_');
            result.putLong(key + "_first_frame_ms", firstFrameMs);
            result.putLong(key + "_final_pts_ms", lastPtsMs);
            result.putInt(key + "_drops", main(() -> screen.getPlayer()
                    .getVideoDecoderCounters().droppedBufferCount));
            result.putInt(key + "_keyframe_skips", main(() -> screen.getPlayer()
                    .getVideoDecoderCounters().droppedToKeyframeCount));
            check(lastPtsMs >= durationMs - 150,
                    "Missing final frames for " + id + ", last PTS " + lastPtsMs + "/" + durationMs);
        } finally {
            instrumentation.runOnMainSync(screen::finish);
            instrumentation.waitForIdleSync();
        }
    }

    private void startClip(Bundle result, Uri uri) throws Exception {
        main(() -> {
            ExoPlayer p = screen.getPlayer();
            p.stop();
            video = audio = null;
            firstFrame = advancing = false;
            lastPtsMs = -1;
            p.addAnalyticsListener(this);
            p.setVideoFrameMetadataListener((us, release, format, mediaFormat) -> lastPtsMs = us / 1000);
            startedMs = SystemClock.elapsedRealtime();
            screen.playUri(uri);
            return null;
        });
        await("dual decode", p -> p.isPlaying() && firstFrame && advancing
                && video != null && audio != null && lastPtsMs > 2000);
        check(video.startsWith("ffmpeg") && video.endsWith("-h264")
                && audio.startsWith("ffmpeg") && audio.endsWith("-aac"), video + "/" + audio);
        result.putString("media3_decoders", video + " + " + audio);
    }

    private void pause() throws Exception {
        // Wait for the playback thread to stop the audio clock.
        main(() -> {
            ExoPlayer player = screen.getPlayer();
            player.pause();
            return player.createMessage((type, payload) -> {}).send();
        }).blockUntilDelivered(5000);
    }

    private void seek(int target) throws Exception {
        main(() -> {
            lastPtsMs = -1;
            screen.getPlayer().seekTo(target);
            return null;
        });
        await("seek " + target, p -> p.getPlaybackState() == Player.STATE_READY
                && Math.abs(lastPtsMs - target) < 100);
    }

    private static long p95(ArrayList<Long> values) {
        Collections.sort(values);
        return values.get((values.size() * 95 - 1) / 100);
    }

    void soak(Bundle result, boolean quick, File traceClip) throws Exception {
        launch();
        try {
            main(() -> {
                screen.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                PlayerView view = screen.findViewById(R.id.player_view);
                SurfaceView surface = (SurfaceView) view.getVideoSurfaceView();
                surface.getHolder().addCallback(new SurfaceHolder.Callback() {
                    @Override public void surfaceCreated(SurfaceHolder holder) { created++; }
                    @Override public void surfaceDestroyed(SurfaceHolder holder) { destroyed++; }
                    @Override public void surfaceChanged(SurfaceHolder holder, int f, int w, int h) {}
                });
                return null;
            });
            for (int i = 1; i <= (quick ? 2 : 100); i++) {
                cyclePlayer(i);
                result.putLong("media3_player_cycles", i);
                result.putLong("media3_lifecycle_cycles", i);
                result.putLong("media3_surface_cycles", i);
                if (i % 10 == 0) instrumentation.sendStatus(1, new Bundle(result));
            }
            startSample(result);
            pause();
            Random random = new Random(20261212L);
            ArrayList<Long> seeks = new ArrayList<>();
            for (int i = 1; i <= (quick ? 4 : 500); i++) {
                int target;
                do {
                    target = 500 + random.nextInt(19000);
                } while (Math.abs(target - lastPtsMs) < 250);
                long start = SystemClock.elapsedRealtime();
                seek(target);
                seeks.add(SystemClock.elapsedRealtime() - start);
                result.putLong("media3_seek_count", i);
                if (i % 50 == 0) instrumentation.sendStatus(1, new Bundle(result));
            }
            result.putLong("media3_seek_p95_ms", p95(seeks));
            // Keep the random seeks on the 20 s sample. Matrix clips last only 4 s.
            if (traceClip != null) {
                startClip(result, Uri.fromFile(traceClip));
                result.putString("media3_trace_clip", traceClip.getName());
                result.putInt("media3_rotation", main(() -> screen.getPlayer().getVideoFormat().rotationDegrees));
            }
            playContinuously(result, quick ? 30000 : 7200000);
            result.putString("media3_soak", "PASS");
        } finally {
            instrumentation.runOnMainSync(screen::finish);
        }
    }

    private int created, destroyed;

    private static boolean rendering(ExoPlayer player) {
        return player != null && player.isPlaying() && player.getVideoDecoderCounters() != null
                && player.getVideoDecoderCounters().renderedOutputBufferCount >= 2
                && player.getAudioDecoderCounters() != null
                && player.getAudioDecoderCounters().renderedOutputBufferCount > 0;
    }

    // Cover the player with an opaque activity. The sample releases its player in
    // onStop and creates a new one on return. Check the actual Surface callbacks too.
    private void cyclePlayer(int iteration) throws Exception {
        await("before stop " + iteration, Media3Regression::rendering);
        ExoPlayer previous = main(() -> {
            ExoPlayer p = screen.getPlayer();
            if (p.getCurrentPosition() > 10000) p.seekTo(0);
            created = destroyed = 0;
            return p;
        });
        Instrumentation.ActivityMonitor monitor = instrumentation.addMonitor(
                MainActivity.class.getName(), null, false);
        Activity cover = null;
        try {
            main(() -> {
                screen.startActivity(new Intent(screen, MainActivity.class));
                return null;
            });
            cover = monitor.waitForActivityWithTimeout(15000);
            check(cover != null, "Cannot cover player " + iteration);
            await("release " + iteration, p -> p == null && destroyed > 0);
            main(() -> { created = 0; return null; });
        } finally {
            instrumentation.removeMonitor(monitor);
            if (cover != null) instrumentation.runOnMainSync(cover::finish);
        }
        await("resume " + iteration, p -> p != previous && created > 0 && rendering(p));
    }

    private void playContinuously(Bundle result, long durationMs) throws Exception {
        main(() -> {
            ExoPlayer player = screen.getPlayer();
            player.setRepeatMode(Player.REPEAT_MODE_ONE);
            player.seekTo(0);
            player.play();
            return null;
        });
        await("loop start", p -> p.isPlaying() && p.getCurrentPosition() >= 2000
                && p.getDuration() > 0);
        Trace.beginSection("ffmpeg.playbackWindow");
        try {
            measurePlayback(result, durationMs);
        } finally {
            Trace.endSection();
        }
    }

    private void measurePlayback(Bundle result, long durationMs) throws Exception {
        // AnalyticsListener batches drops. Count decoder buffers only after warmup.
        DecoderCounters counters = main(() -> screen.getPlayer().getVideoDecoderCounters());
        check(counters != null, "Missing loop decoder counters");
        counters.ensureUpdated();
        int renderedStart = counters.renderedOutputBufferCount;
        int droppedStart = counters.droppedBufferCount;
        int skipsStart = counters.droppedToKeyframeCount;
        long start = SystemClock.elapsedRealtime();
        long videoAt = start, clockAt = start, previousPts = -1, played = 0;
        long position = main(() -> screen.getPlayer().getCurrentPosition());
        long nextReport = 30000, nextSample = 0;
        long cpuStart = android.os.Process.getElapsedCpuTime();
        int lastFd = -1, growing = 0, boundarySamples = 0;
        ArrayList<Long> offsets = new ArrayList<>();
        while (played < durationMs || SystemClock.elapsedRealtime() - start < durationMs) {
            SystemClock.sleep(250);
            long[] sample = main(() -> {
                ExoPlayer p = screen.getPlayer();
                if (p.getPlayerError() != null) throw p.getPlayerError();
                check(p.getVideoDecoderCounters() == counters, "Loop decoder counters replaced");
                counters.ensureUpdated();
                return new long[]{lastPtsMs, p.getCurrentPosition(), p.getDuration(),
                        counters.renderedOutputBufferCount - renderedStart,
                        counters.droppedBufferCount - droppedStart,
                        counters.droppedToKeyframeCount - skipsStart};
            });
            long now = SystemClock.elapsedRealtime();
            check(now - videoAt < 5000 && now - clockAt < 5000, "Playback stalled at " + played);
            long delta = sample[1] - position;
            if (delta < -sample[2] / 2) delta += sample[2];
            if (delta > 0) {
                clockAt = now;
                played += delta;
                position = sample[1];
            }
            if (sample[0] != previousPts) {
                videoAt = now;
                previousPts = sample[0];
                // When Media3 queues the next period, pending frames can be timestamped
                // relative to its start. Only translate negative PTS near the current tail.
                long pts = sample[0];
                long duration = sample[2];
                if (pts < 0 && pts >= -duration / 2 && sample[1] >= duration / 2) {
                    if (boundarySamples++ == 0) {
                        result.putLong("media3_boundary_pts_ms", pts);
                        result.putLong("media3_boundary_position_ms", sample[1]);
                    }
                    pts += duration;
                }
                offsets.add(Math.abs(pts - sample[1]));
            }
            if (now - start >= nextSample) {
                String[] files = new File("/proc/self/fd").list();
                String[] tasks = new File("/proc/self/task").list();
                check(files != null && tasks != null, "Cannot sample playback process");
                int count = files.length;
                int fences = SurfaceProbe.fences();
                if (lastFd < 0) {
                    result.putInt("media3_fd_start", count);
                    result.putInt("media3_fences_start", fences);
                }
                result.putInt("media3_fences", fences);
                result.putInt("media3_fd", count);
                result.putInt("media3_fd_peak", Math.max(count, result.getInt("media3_fd_peak")));
                result.putInt("media3_threads", tasks.length);
                result.putLong("media3_native_bytes", android.os.Debug.getNativeHeapAllocatedSize());
                result.putLong("media3_cpu_ms", android.os.Process.getElapsedCpuTime() - cpuStart);
                // Detect a per-frame fence leak before the process exhausts its FD limit.
                growing = lastFd >= 0 && count - lastFd >= 30 ? growing + 1 : 0;
                check(growing < 3, "Sustained FD growth during playback: " + count);
                lastFd = count;
                nextSample += 5000;
            }
            result.putLong("media3_playback_ms", played);
            result.putLong("media3_rendered_frames", sample[3]);
            result.putLong("media3_dropped_frames", sample[4]);
            result.putLong("media3_keyframe_skips", sample[5]);
            if (played >= nextReport) {
                instrumentation.sendStatus(1, new Bundle(result));
                nextReport += 30000;
            }
        }
        check(offsets.size() >= durationMs / 1000, "Insufficient video frames");
        result.putInt("media3_boundary_samples", boundarySamples);
        long drift = p95(offsets);
        result.putLong("media3_clock_p95_ms", drift);
        check(drift <= 100, "Video/clock drift " + drift + "ms");
    }

    // Inject the error at the listener boundary, then require actual FFmpeg output.
    private void checkFallback(Bundle result) throws Exception {
        pause();
        ExoPlayer original = main(() -> screen.getPlayer());
        long position = main(original::getCurrentPosition);
        String decoder = main(screen::videoDecoderName);
        check(!decoder.startsWith("ffmpeg") && !decoder.equals("—"), "Expected system decoder");
        result.putString("media3_system_decoder", decoder);
        ExoPlaybackException error = main(() -> ExoPlaybackException.createForRenderer(
                new IllegalStateException("test decoder failure"), "MediaCodecVideoRenderer",
                0, original.getVideoFormat(), C.FORMAT_HANDLED, false,
                PlaybackException.ERROR_CODE_DECODING_FAILED));
        main(() -> {
            check(screen.onPlaybackFailure(original, error), "Expected recovery");
            check(!screen.onPlaybackFailure(original, error), "Duplicate recovery");
            return null;
        });
        await("software retry", p -> p != null && p != original
                && p.getPlaybackState() == Player.STATE_READY && p.getVideoDecoderCounters() != null
                && p.getVideoDecoderCounters().renderedOutputBufferCount > 0);
        main(() -> {
            ExoPlayer p = screen.getPlayer();
            check(!p.getPlayWhenReady() && Math.abs(p.getCurrentPosition() - position) < 150,
                    "Retry lost pause or position");
            check(screen.effectiveMode() == DecoderMode.PREFER_FFMPEG
                    && !screen.onPlaybackFailure(original, error)
                    && !screen.onPlaybackFailure(p, error), "Repeated retry");
            check(screen.videoDecoderName().startsWith("ffmpeg"), "Retry decoder " + screen.videoDecoderName());
            result.putString("media3_retry_decoder", screen.videoDecoderName());
            p.play();
            return null;
        });
        await("retry decode", p -> p.isPlaying() && p.getCurrentPosition() > position + 200);
    }

    void run(Bundle result) throws Exception {
        check(FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H264)
                && FfmpegLibrary.supportsFormat(MimeTypes.AUDIO_AAC)
                && !FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H265), "Decoder capabilities");
        launch();
        try {
            startSample(result);

            // Sample rendered video PTS against ExoPlayer's audio-backed clock.
            ArrayList<Long> offsets = new ArrayList<>();
            long previous = -1;
            for (int i = 0; i < 80; i++) {
                long[] sample = main(() -> new long[]{lastPtsMs, screen.getPlayer().getCurrentPosition()});
                check(sample[0] >= previous, "Out of order video PTS");
                if (sample[0] != previous) offsets.add(Math.abs(sample[0] - sample[1]));
                previous = sample[0];
                SystemClock.sleep(60);
            }
            check(offsets.size() >= 10, "Insufficient video frames");
            long p95 = p95(offsets);
            result.putLong("media3_clock_p95_ms", p95);

            pause();
            long paused = main(() -> screen.getPlayer().getCurrentPosition());
            SystemClock.sleep(200);
            check(main(() -> Math.abs(screen.getPlayer().getCurrentPosition() - paused) < 100), "Pause");
            for (int target : new int[]{11500, 2400, 18200}) {
                seek(target);
            }
            main(() -> { screen.getPlayer().play(); return null; });
            await("EOS", p -> p.getPlaybackState() == Player.STATE_ENDED);
            check(lastPtsMs >= 19960, "Missing B frames at EOS: " + lastPtsMs);
            result.putLong("media3_final_pts_ms", lastPtsMs);

            main(() -> {
                screen.getPlayer().seekTo(3000);
                screen.getPlayer().play();
                return null;
            });
            await("restart", p -> p.isPlaying() && lastPtsMs >= 3200 && lastPtsMs < 6000);
            for (DecoderMode mode : DecoderMode.values()) {
                long position = main(() -> {
                    long at = screen.getPlayer().getCurrentPosition();
                    screen.setDecoderMode(mode);
                    return at;
                });
                await("switch " + mode, p -> p.isPlaying() && p.getCurrentPosition() > position + 250
                        && p.getVideoDecoderCounters() != null
                        && p.getVideoDecoderCounters().renderedOutputBufferCount > 0
                        && p.getAudioDecoderCounters() != null
                        && p.getAudioDecoderCounters().renderedOutputBufferCount > 0);
                if (mode == DecoderMode.PREFER_SYSTEM) checkFallback(result);
            }
            File unsupported = SampleMedia.ensureInputWav(screen);
            main(() -> { screen.playUri(Uri.fromFile(unsupported)); return null; });
            await("unsupported PCM", p -> p.getCurrentTracks().containsType(C.TRACK_TYPE_AUDIO)
                    && !p.getCurrentTracks().isTypeSelected(C.TRACK_TYPE_AUDIO));
            File corrupt = new File(screen.getCacheDir(), "broken.mp4");
            try (FileOutputStream stream = new FileOutputStream(corrupt)) {
                stream.write(new byte[64]);
            }
            main(() -> { screen.playUri(Uri.fromFile(corrupt)); return null; });
            await("bad file", p -> p.getPlayerError() != null);
            check(p95 <= 100, "Video/clock drift " + p95 + "ms");
            result.putString("media3", "PASS");
        } finally {
            instrumentation.runOnMainSync(screen::finish);
        }
    }
}
