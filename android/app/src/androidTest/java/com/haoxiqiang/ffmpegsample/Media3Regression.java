package com.haoxiqiang.ffmpegsample;

import android.app.Instrumentation;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;

import androidx.media3.common.C;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.Player;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.analytics.AnalyticsListener;

import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegLibrary;

import java.io.File;
import java.io.FileOutputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;

/** Exercise actual decoder selection and presentation, not just format declarations. */
@UnstableApi
final class Media3Regression implements AnalyticsListener {
    private final Instrumentation instrumentation;
    private Media3PlayerActivity screen;
    private String video, audio;
    private boolean advancing, firstFrame;
    private volatile long lastPtsMs = -1;

    Media3Regression(Instrumentation instrumentation) {
        this.instrumentation = instrumentation;
    }

    @Override public void onAudioDecoderInitialized(EventTime t, String name, long at, long ms) {
        audio = name;
    }
    @Override public void onVideoDecoderInitialized(EventTime t, String name, long at, long ms) {
        video = name;
    }
    @Override public void onRenderedFirstFrame(EventTime t, Object output, long at) {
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
                if (player.getPlayerError() != null) throw player.getPlayerError();
                return false;
            })) return;
            SystemClock.sleep(40);
        } while (SystemClock.elapsedRealtime() < deadline);
        throw new AssertionError(step + " timed out: " + video + "/" + audio + ", PTS " + lastPtsMs);
    }

    private static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    void run(Bundle result) throws Exception {
        check(FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H264)
                && FfmpegLibrary.supportsFormat(MimeTypes.AUDIO_AAC)
                && !FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H265), "Decoder capabilities");
        Intent intent = new Intent(instrumentation.getTargetContext(), Media3PlayerActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        screen = (Media3PlayerActivity) instrumentation.startActivitySync(intent);
        try {
            main(() -> {
                ExoPlayer p = screen.getPlayer();
                p.stop();
                p.addAnalyticsListener(this);
                p.setVideoFrameMetadataListener((us, release, format, mediaFormat) -> lastPtsMs = us / 1000);
                screen.playUri(Uri.parse("android.resource://" + screen.getPackageName()
                        + "/" + R.raw.sample_h264_aac));
                return null;
            });
            await("dual decode", p -> p.isPlaying() && firstFrame && advancing
                    && video != null && audio != null && lastPtsMs > 2000);
            check(video.startsWith("ffmpeg") && video.endsWith("-h264")
                    && audio.startsWith("ffmpeg") && audio.endsWith("-aac"), video + "/" + audio);
            result.putString("media3_decoders", video + " + " + audio);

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
            Collections.sort(offsets);
            check(offsets.size() >= 10, "Insufficient video frames");
            long p95 = offsets.get((offsets.size() * 95 - 1) / 100);
            result.putLong("media3_clock_p95_ms", p95);


            // pause() updates playWhenReady immediately but the audio clock stops on
            // the playback thread. Wait until that thread has processed the request.
            main(() -> {
                ExoPlayer player = screen.getPlayer();
                player.pause();
                return player.createMessage((type, payload) -> {}).send();
            }).blockUntilDelivered(5000);
            long paused = main(() -> screen.getPlayer().getCurrentPosition());
            SystemClock.sleep(200);
            check(main(() -> Math.abs(screen.getPlayer().getCurrentPosition() - paused) < 100), "Pause");
            for (int target : new int[]{11500, 2400, 18200}) {
                main(() -> { screen.getPlayer().seekTo(target); return null; });
                await("seek " + target, p -> p.getPlaybackState() == Player.STATE_READY
                        && Math.abs(lastPtsMs - target) < 100);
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
            for (DecoderMode mode : new DecoderMode[]{DecoderMode.SYSTEM_ONLY, DecoderMode.FFMPEG_ONLY}) {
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
