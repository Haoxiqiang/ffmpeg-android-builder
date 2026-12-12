package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.MediaItem;
import androidx.media3.common.Player;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.ui.PlayerView;

import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegRenderersFactory;

@UnstableApi
public final class Media3PlayerActivity extends Activity {
    private static final int PICK_VIDEO = 1;
    private static final DecoderMode[] MODES = {
            DecoderMode.FFMPEG_ONLY, DecoderMode.PREFER_FFMPEG,
            DecoderMode.PREFER_SYSTEM, DecoderMode.SYSTEM_ONLY
    };

    private Uri sample;
    private Uri uri;
    private DecoderMode mode;
    private ExoPlayer player;
    private PlayerView playerView;
    private PlaybackDiagnostics diagnostics;
    private long position;
    private boolean autoplay;
    private boolean fullscreen;
    private Runnable unregisterBack;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.activity_media3_player);
        sample = Uri.parse("android.resource://" + getPackageName() + "/" + R.raw.sample_h264_aac);
        uri = state == null ? sample : Uri.parse(state.getString("uri"));
        mode = state == null ? DecoderMode.FFMPEG_ONLY : DecoderMode.valueOf(state.getString("mode"));
        position = state == null ? 0 : state.getLong("position");
        autoplay = state == null || state.getBoolean("autoplay");

        playerView = findViewById(R.id.player_view);
        playerView.setFullscreenButtonClickListener(this::setFullscreen);
        View root = (View) playerView.getParent();
        root.addOnLayoutChangeListener((v, l, t, r, b, oldL, oldT, oldR, oldB) -> resizePlayer());
        setFullscreen(state != null && state.getBoolean("fullscreen"));

        diagnostics = new PlaybackDiagnostics(this, playerView);
        findViewById(R.id.player_back).setOnClickListener(v -> finish());
        findViewById(R.id.play_sample).setOnClickListener(v -> playUri(sample));
        findViewById(R.id.open_video).setOnClickListener(v -> pickVideo());

        Spinner modes = findViewById(R.id.decoder_mode);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item,
                new String[]{"FFmpeg only", "Prefer FFmpeg", "Prefer system", "System only"});
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        modes.setAdapter(adapter);
        selectMode(mode);
        modes.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override
            public void onItemSelected(AdapterView<?> parent, View view, int index, long id) {
                setDecoderMode(MODES[index]);
            }

            @Override
            public void onNothingSelected(AdapterView<?> parent) {}
        });
    }

    private void selectMode(DecoderMode selected) {
        Spinner modes = findViewById(R.id.decoder_mode);
        for (int i = 0; i < MODES.length; i++) {
            if (MODES[i] == selected && modes.getSelectedItemPosition() != i) {
                modes.setSelection(i);
            }
        }
    }

    private void pickVideo() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("video/*")
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivityForResult(intent, PICK_VIDEO);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No document picker available", Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_VIDEO && result == RESULT_OK && data != null && data.getData() != null) {
            playUri(data.getData());
        }
    }

    ExoPlayer getPlayer() {
        return player;
    }

    void setDecoderMode(DecoderMode next) {
        if (mode == next) return;
        boolean active = player != null;
        releasePlayer();
        mode = next;
        selectMode(next);
        if (active) initializePlayer();
    }

    void playUri(Uri video) {
        uri = video;
        position = 0;
        autoplay = true;
        if (player != null) {
            // A different file may select a different Surface producer in a preference mode.
            if (mode == DecoderMode.PREFER_FFMPEG || mode == DecoderMode.PREFER_SYSTEM) {
                releasePlayer();
                position = 0;
                autoplay = true;
                initializePlayer();
            } else {
                prepareMedia();
            }
        }
    }

    private void initializePlayer() {
        if (player != null) return;
        FfmpegRenderersFactory renderers = new FfmpegRenderersFactory(this);
        renderers.setDecoderMode(mode).setUseOpenGl(getIntent().getBooleanExtra("useGl", false));
        player = new ExoPlayer.Builder(this).setRenderersFactory(renderers).build();
        player.setAudioAttributes(AudioAttributes.DEFAULT, true);
        player.setHandleAudioBecomingNoisy(true);
        player.addAnalyticsListener(diagnostics);
        playerView.setPlayer(player);
        prepareMedia();
    }

    private void prepareMedia() {
        TextView source = findViewById(R.id.video_source);
        source.setText(sample.equals(uri) ? "Sync test  ·  H.264 + AAC  ·  20 s" : uri.getLastPathSegment());
        diagnostics.begin(mode);
        player.setMediaItem(MediaItem.fromUri(uri), position);
        player.setPlayWhenReady(autoplay);
        player.prepare();
    }

    private void rememberPlayback() {
        if (player == null) return;
        position = player.getCurrentPosition();
        autoplay = player.getPlayWhenReady() && player.getPlaybackState() != Player.STATE_ENDED;
    }

    private void releasePlayer() {
        if (player == null) return;
        rememberPlayback();
        player.removeAnalyticsListener(diagnostics);
        playerView.setPlayer(null);
        player.release();
        player = null;
        // A Surface that ANativeWindow_lock connected to the CPU cannot then be
        // configured for MediaCodec. Detach before assigning a different player.
        ViewGroup parent = (ViewGroup) playerView.getParent();
        if (parent != null && playerView.isAttachedToWindow()) {
            int index = parent.indexOfChild(playerView);
            parent.removeViewAt(index);
            parent.addView(playerView, index);
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (Build.VERSION.SDK_INT > 23) initializePlayer();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (Build.VERSION.SDK_INT <= 23) initializePlayer();
    }

    @Override
    protected void onPause() {
        if (Build.VERSION.SDK_INT <= 23) releasePlayer();
        super.onPause();
    }

    @Override
    protected void onStop() {
        releasePlayer();
        super.onStop();
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        rememberPlayback();
        state.putString("uri", uri.toString());
        state.putString("mode", mode.name());
        state.putLong("position", position);
        state.putBoolean("autoplay", autoplay);
        state.putBoolean("fullscreen", fullscreen);
    }

    private void resizePlayer() {
        View parent = (View) playerView.getParent();
        if (parent.getHeight() == 0) return;
        ViewGroup.LayoutParams params = playerView.getLayoutParams();
        int height = fullscreen ? ViewGroup.LayoutParams.MATCH_PARENT
                : Math.min(parent.getWidth() * 9 / 16, parent.getHeight() / 2);
        if (params.height != height) {
            params.height = height;
            playerView.setLayoutParams(params);
        }
    }

    private void setFullscreen(boolean enabled) {
        fullscreen = enabled;
        playerView.setFullscreenButtonState(enabled);
        findViewById(R.id.player_header).setVisibility(enabled ? View.GONE : View.VISIBLE);
        findViewById(R.id.player_details).setVisibility(enabled ? View.GONE : View.VISIBLE);
        resizePlayer();
        View decor = getWindow().getDecorView();
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = getWindow().getInsetsController();
            if (controller != null) {
                controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                if (enabled) controller.hide(WindowInsets.Type.systemBars());
                else controller.show(WindowInsets.Type.systemBars());
            }
        } else {
            decor.setSystemUiVisibility(enabled
                    ? View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    : decor.getSystemUiVisibility() & View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        }
        if (Build.VERSION.SDK_INT >= 33) {
            if (enabled && unregisterBack == null) {
                android.window.OnBackInvokedCallback callback = () -> setFullscreen(false);
                getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                        android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback);
                unregisterBack = () -> getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(callback);
            } else if (!enabled && unregisterBack != null) {
                unregisterBack.run();
                unregisterBack = null;
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (fullscreen) setFullscreen(false);
        else super.onBackPressed();
    }
}
