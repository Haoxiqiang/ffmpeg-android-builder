package com.haoxiqiang.ffmpeg.media3;

import android.content.Context;
import android.os.Handler;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.Renderer;
import androidx.media3.exoplayer.audio.AudioRendererEventListener;
import androidx.media3.exoplayer.audio.AudioSink;
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector;
import androidx.media3.exoplayer.video.VideoRendererEventListener;
import java.util.ArrayList;
import java.util.Objects;

/** Explicit renderer selection without depending on ExoPlayer's optional extension class names. */
@UnstableApi
public final class FfmpegRenderersFactory extends DefaultRenderersFactory {
    private boolean useGl;
    private DecoderMode mode = DecoderMode.PREFER_FFMPEG;

    public FfmpegRenderersFactory(Context context) {
        super(context);
    }

    /** Opt in to GLES 2.0 presentation of 8-bit 4:2:0 software-decoded video. */
    public FfmpegRenderersFactory setUseOpenGl(boolean enabled) {
        useGl = enabled;
        return this;
    }

    /** Configure before building the player. Only audio and video renderers are affected. */
    public FfmpegRenderersFactory setDecoderMode(DecoderMode mode) {
        this.mode = Objects.requireNonNull(mode);
        return this;
    }

    @Override
    protected void buildVideoRenderers(Context context, int extensionMode, MediaCodecSelector selector,
            boolean fallback, Handler handler, VideoRendererEventListener listener,
            long joiningTimeMs, ArrayList<Renderer> out) {
        int first = out.size();
        if (mode != DecoderMode.FFMPEG_ONLY) {
            super.buildVideoRenderers(context, EXTENSION_RENDERER_MODE_OFF, selector, fallback,
                    handler, listener, joiningTimeMs, out);
        }
        if (mode != DecoderMode.SYSTEM_ONLY) {
            out.add(mode == DecoderMode.PREFER_SYSTEM ? out.size() : first,
                    new FfmpegVideoRenderer(joiningTimeMs, handler, listener, 50, useGl));
        }
    }

    @Override
    protected void buildAudioRenderers(Context context, int extensionMode, MediaCodecSelector selector,
            boolean fallback, AudioSink sink, Handler handler, AudioRendererEventListener listener,
            ArrayList<Renderer> out) {
        int first = out.size();
        if (mode != DecoderMode.FFMPEG_ONLY) {
            super.buildAudioRenderers(context, EXTENSION_RENDERER_MODE_OFF, selector, fallback,
                    sink, handler, listener, out);
        }
        if (mode != DecoderMode.SYSTEM_ONLY) {
            out.add(mode == DecoderMode.PREFER_SYSTEM ? out.size() : first,
                    new FfmpegAudioRenderer(handler, listener, sink));
        }
    }
}
