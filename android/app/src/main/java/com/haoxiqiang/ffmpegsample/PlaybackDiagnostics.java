package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.os.SystemClock;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MediaLibraryInfo;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.Tracks;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.DecoderReuseEvaluation;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import androidx.media3.ui.PlayerView;

import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegLibrary;

import java.util.Locale;

@UnstableApi
final class PlaybackDiagnostics implements AnalyticsListener {
    private final PlayerView view;
    private final TextView status, log, videoDecoder, audioDecoder, video, audio, firstFrame, dropped;
    private long started;
    private int drops;
    private boolean rendered;
    private DecoderMode mode;
    private String warning;

    PlaybackDiagnostics(Activity activity, PlayerView view) {
        this.view = view;
        status = activity.findViewById(R.id.playback_status);
        log = activity.findViewById(R.id.playback_log);
        LinearLayout panel = activity.findViewById(R.id.diagnostics);
        videoDecoder = addRow(panel, "Video decoder");
        audioDecoder = addRow(panel, "Audio decoder");
        video = addRow(panel, "Video");
        audio = addRow(panel, "Audio");
        firstFrame = addRow(panel, "First frame");
        dropped = addRow(panel, "Dropped frames");
        addRow(panel, "FFmpeg").setText(FfmpegLibrary.isAvailable() ? FfmpegLibrary.getVersion() : "Unavailable");
        addRow(panel, "Media3").setText(MediaLibraryInfo.VERSION);
        activity.findViewById(R.id.copy_playback).setOnClickListener(v -> {
            ClipboardManager clipboard = (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
            clipboard.setPrimaryClip(ClipData.newPlainText("Media3 playback", log.getText()));
        });
    }

    private static TextView addRow(LinearLayout panel, String title) {
        Context context = panel.getContext();
        LinearLayout row = new LinearLayout(context);
        int gap = Math.round(context.getResources().getDisplayMetrics().density * 9);
        row.setPadding(0, gap, 0, 0);
        TextView label = new TextView(context);
        label.setText(title);
        label.setTextColor(0xff586661);
        row.addView(label, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 2));
        TextView value = new TextView(context);
        value.setGravity(Gravity.END);
        value.setTextColor(0xff18211f);
        row.addView(value, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 3));
        panel.addView(row);
        return value;
    }

    String videoDecoderName() {
        return videoDecoder.getText().toString();
    }

    void begin(DecoderMode selected) {
        mode = selected;
        started = SystemClock.elapsedRealtime();
        drops = 0;
        rendered = false;
        warning = null;
        view.setCustomErrorMessage(null);
        for (TextView field : new TextView[]{videoDecoder, audioDecoder, video, audio, firstFrame}) {
            field.setText("—");
        }
        dropped.setText("0");
        log.setText("");
        record("Preparing " + selected);
        status.setText("Preparing");
    }

    private void record(String message) {
        String text = log.getText() + message + "\n";
        log.setText(text.substring(Math.max(0, text.length() - 4096)));
    }

    @Override
    public void onTracksChanged(EventTime time, Tracks tracks) {
        if (mode != DecoderMode.FFMPEG_ONLY || tracks.isEmpty()) return;
        boolean noAudio = tracks.containsType(C.TRACK_TYPE_AUDIO) && !tracks.isTypeSelected(C.TRACK_TYPE_AUDIO);
        boolean noVideo = tracks.containsType(C.TRACK_TYPE_VIDEO) && !tracks.isTypeSelected(C.TRACK_TYPE_VIDEO);
        if (noAudio) audioDecoder.setText("Unsupported");
        if (noVideo) videoDecoder.setText("Unsupported");
        if (noAudio || noVideo) {
            String track = noAudio && noVideo ? "audio and video" : noAudio ? "audio" : "video";
            warning = "Unsupported " + track + " in FFmpeg only. Try Prefer system.";
            record(warning);
            view.setCustomErrorMessage(warning);
            status.setText("Unsupported");
        }
    }

    @Override
    public void onPlaybackStateChanged(EventTime time, int state) {
        if (warning != null) return;
        if (state == Player.STATE_BUFFERING) status.setText("Buffering");
        if (state == Player.STATE_READY) status.setText(view.getPlayer() != null
                && view.getPlayer().isPlaying() ? "Playing" : "Paused");
        if (state == Player.STATE_ENDED) {
            status.setText("Ended");
            record("Playback ended");
        }
    }

    @Override
    public void onIsPlayingChanged(EventTime time, boolean playing) {
        view.setKeepScreenOn(playing);
        if (warning == null && view.getPlayer() != null
                && view.getPlayer().getPlaybackState() == Player.STATE_READY) {
            status.setText(playing ? "Playing" : "Paused");
        }
    }

    @Override
    public void onVideoDecoderInitialized(EventTime time, String name, long timestampMs, long durationMs) {
        videoDecoder.setText(name);
        record("Video: " + name + " (" + durationMs + " ms)");
    }

    @Override
    public void onAudioDecoderInitialized(EventTime time, String name, long timestampMs, long durationMs) {
        audioDecoder.setText(name);
        record("Audio: " + name + " (" + durationMs + " ms)");
    }

    @Override
    public void onVideoInputFormatChanged(EventTime time, Format format, DecoderReuseEvaluation reuse) {
        String size = format.width > 0 && format.height > 0
                ? format.width + " × " + format.height : format.sampleMimeType;
        video.setText(format.frameRate > 0
                ? String.format(Locale.US, "%s · %.1f fps", size, format.frameRate) : size);
    }

    @Override
    public void onAudioInputFormatChanged(EventTime time, Format format, DecoderReuseEvaluation reuse) {
        audio.setText(format.sampleRate > 0 && format.channelCount > 0
                ? format.sampleRate + " Hz · " + format.channelCount + " ch" : format.sampleMimeType);
    }

    @Override
    public void onRenderedFirstFrame(EventTime time, Object output, long renderTimeMs) {
        if (rendered) return;
        rendered = true;
        long elapsed = Math.max(0, renderTimeMs - started);
        firstFrame.setText(elapsed + " ms");
        record("First frame in " + elapsed + " ms");
    }

    @Override
    public void onDroppedVideoFrames(EventTime time, int count, long elapsedMs) {
        drops += count;
        dropped.setText(Integer.toString(drops));
    }

    @Override
    public void onPlayerError(EventTime time, PlaybackException error) {
        warning = error.getErrorCodeName();
        status.setText("Error");
        view.setCustomErrorMessage(warning);
        record(warning + " " + error.getMessage());
        if (error.getCause() != null) record(error.getCause().toString());
    }
}
