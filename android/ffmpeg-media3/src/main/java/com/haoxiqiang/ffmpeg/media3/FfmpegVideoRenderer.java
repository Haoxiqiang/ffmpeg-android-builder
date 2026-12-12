package com.haoxiqiang.ffmpeg.media3;

import android.media.MediaCodecInfo.CodecProfileLevel;
import android.os.Handler;
import android.os.Trace;
import android.util.Pair;
import android.view.Surface;
import androidx.media3.common.C;
import androidx.media3.common.ColorInfo;
import androidx.media3.common.Format;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.util.CodecSpecificDataUtil;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.decoder.CryptoConfig;
import androidx.media3.decoder.VideoDecoderOutputBuffer;
import androidx.media3.exoplayer.ExoPlaybackException;
import androidx.media3.exoplayer.RendererCapabilities;
import androidx.media3.exoplayer.video.DecoderVideoRenderer;
import androidx.media3.exoplayer.video.VideoRendererEventListener;

/** Software AVC renderer for Media3 Surface outputs. Media3 owns playback timing and drops. */
@UnstableApi
public final class FfmpegVideoRenderer extends DecoderVideoRenderer {
    private FfmpegVideoDecoder active;
    private final YuvSurface yuv;

    public FfmpegVideoRenderer(long allowedJoiningTimeMs, Handler eventHandler,
            VideoRendererEventListener eventListener, int maxDroppedFramesToNotify) {
        this(allowedJoiningTimeMs, eventHandler, eventListener, maxDroppedFramesToNotify, false);
    }

    FfmpegVideoRenderer(long allowedJoiningTimeMs, Handler eventHandler,
            VideoRendererEventListener eventListener, int maxDroppedFramesToNotify, boolean useGl) {
        super(allowedJoiningTimeMs, eventHandler, eventListener, maxDroppedFramesToNotify);
        yuv = useGl ? new YuvSurface() : null;
    }

    @Override
    public String getName() {
        return "FfmpegVideoRenderer";
    }

    @Override
    public int supportsFormat(Format format) {
        if (!MimeTypes.isVideo(format.sampleMimeType)) {
            return RendererCapabilities.create(C.FORMAT_UNSUPPORTED_TYPE);
        }
        if (format.drmInitData != null || format.cryptoType != C.CRYPTO_TYPE_NONE) {
            return RendererCapabilities.create(C.FORMAT_UNSUPPORTED_DRM);
        }
        if (!MimeTypes.VIDEO_H264.equals(format.sampleMimeType)
                || hasUnsupportedProfile(format)
                || ColorInfo.isTransferHdr(format.colorInfo)
                || (format.colorInfo != null && (format.colorInfo.lumaBitdepth > 8
                        || format.colorInfo.chromaBitdepth > 8))
                || !FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H264)) {
            return RendererCapabilities.create(C.FORMAT_UNSUPPORTED_SUBTYPE);
        }
        return RendererCapabilities.create(C.FORMAT_HANDLED, ADAPTIVE_NOT_SUPPORTED,
                TUNNELING_NOT_SUPPORTED);
    }

    private static boolean hasUnsupportedProfile(Format format) {
        Pair<Integer, Integer> profile = CodecSpecificDataUtil.getCodecProfileAndLevel(format);
        // Some extractors omit profile information. The native decoder also checks decoded depth.
        return profile != null && (profile.first == CodecProfileLevel.AVCProfileHigh10
                || profile.first == CodecProfileLevel.AVCProfileHigh422
                || profile.first == CodecProfileLevel.AVCProfileHigh444);
    }

    @Override
    protected FfmpegVideoDecoder createDecoder(Format format, CryptoConfig crypto)
            throws FfmpegDecoderException {
        if (crypto != null || !FfmpegLibrary.isAvailable()) {
            throw new FfmpegDecoderException("FFmpeg AVC requires clear video and a loaded library");
        }
        active = new FfmpegVideoDecoder(format, yuv != null);
        return active;
    }

    @Override
    public void handleMessage(int type, Object message) throws ExoPlaybackException {
        // SurfaceView may reuse the Java Surface after destroying its native window.
        if (type == MSG_SET_VIDEO_OUTPUT && yuv != null) yuv.release();
        super.handleMessage(type, message);
    }

    @Override
    protected void releaseDecoder() {
        active = null;
        try {
            super.releaseDecoder();
        } finally {
            if (yuv != null) yuv.release();
        }
    }

    @Override
    protected void updateDroppedBufferCounters(int inputCount, int decoderCount) {
        // Media3 can discard multiple buffers when jumping to a keyframe.
        Trace.beginSection("ffmpeg.drop:" + inputCount + ":" + decoderCount);
        try {
            super.updateDroppedBufferCounters(inputCount, decoderCount);
        } finally {
            Trace.endSection();
        }
    }

    @Override
    protected boolean shouldDropOutputBuffer(long earlyUs, long elapsedRealtimeUs) {
        // No subsequent picture will replace the last one on a slow Surface.
        return super.shouldDropOutputBuffer(earlyUs, elapsedRealtimeUs)
                && (active == null || !active.presentingFinalFrame());
    }

    @Override
    protected void setDecoderOutputMode(int outputMode) {
        // Always produce surface frames, including while a replacement surface is pending.
    }

    @Override
    protected void renderOutputBufferToSurface(VideoDecoderOutputBuffer buffer, Surface surface)
            throws FfmpegDecoderException {
        Trace.beginSection(yuv == null ? "ffmpeg.postRGBA" : "ffmpeg.presentGLES");
        try {
            if (yuv == null) {
                FfmpegVideoDecoder.render(buffer, surface);
            } else if (surface.isValid()) {
                int rotation = buffer.format.rotationDegrees;
                boolean transpose = rotation == 90 || rotation == 270;
                yuv.draw(surface, buffer.data, transpose ? buffer.height : buffer.width,
                        transpose ? buffer.width : buffer.height, rotation,
                        (int) (buffer.decoderPrivate >> 1), (buffer.decoderPrivate & 1) != 0);
            }
        } finally {
            Trace.endSection();
            buffer.release();
        }
    }
}
