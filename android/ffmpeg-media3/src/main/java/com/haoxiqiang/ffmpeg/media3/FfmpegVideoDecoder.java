package com.haoxiqiang.ffmpeg.media3;

import android.os.Trace;
import android.view.Surface;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.decoder.Decoder;
import androidx.media3.decoder.DecoderInputBuffer;
import androidx.media3.decoder.VideoDecoderOutputBuffer;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.ArrayDeque;

/**
 * Drains zero or more decoded pictures per access unit, including delayed B frames at EOS.
 * The worker exclusively owns the codec. Frame buffers circulate independently of packets.
 */
@UnstableApi
final class FfmpegVideoDecoder implements
        Decoder<DecoderInputBuffer, VideoDecoderOutputBuffer, FfmpegDecoderException> {
    private static final int NEED_INPUT = 0;
    private static final int END_OF_STREAM = 2;

    private final ArrayDeque<DecoderInputBuffer> freeInputs = new ArrayDeque<>();
    private final ArrayDeque<DecoderInputBuffer> inputs = new ArrayDeque<>();
    private final ArrayDeque<VideoDecoderOutputBuffer> freeOutputs = new ArrayDeque<>();
    private final ArrayDeque<VideoDecoderOutputBuffer> outputs = new ArrayDeque<>();
    private final long[] frameInfo = new long[5]; // PTS (us), width, height, matrix, full range.
    private final boolean yuv;
    private final Format format;
    private final long context;
    private final Thread worker;

    // All queue operations, generation changes and failure notifications use this monitor.
    private DecoderInputBuffer borrowed;
    private FfmpegDecoderException failure;
    private long outputStartUs;
    private long generation;
    private boolean released;
    private int skipped;
    private long highestPts = Long.MIN_VALUE;
    private boolean eosQueued;
    private long currentPts = C.TIME_UNSET;

    FfmpegVideoDecoder(Format format, boolean yuv) throws FfmpegDecoderException {
        this.yuv = yuv;
        this.format = format;
        for (int i = 0; i < 8; i++) {
            freeInputs.add(new DecoderInputBuffer(DecoderInputBuffer.BUFFER_REPLACEMENT_MODE_DIRECT));
        }
        for (int i = 0; i < 3; i++) {
            freeOutputs.add(new VideoDecoderOutputBuffer(this::recycleOutput));
        }
        // MP4's Media3 extractor provides start-code-prefixed SPS/PPS and Annex B samples.
        ByteArrayOutputStream csd = new ByteArrayOutputStream();
        for (byte[] data : format.initializationData) {
            csd.write(data, 0, data.length);
        }
        worker = new Thread(this::run, "FFmpeg-AVC");
        context = nativeCreate(csd.toByteArray());
        if (context == 0) {
            throw new FfmpegDecoderException("Unable to open FFmpeg H.264 decoder");
        }
        try {
            worker.start();
        } catch (RuntimeException | Error error) {
            nativeDestroy(context);
            throw error;
        }
    }

    @Override
    public String getName() {
        return "ffmpeg" + FfmpegLibrary.getVersion() + "-h264";
    }

    @Override
    public synchronized void setOutputStartTimeUs(long timeUs) {
        outputStartUs = timeUs;
    }

    private void checkState() throws FfmpegDecoderException {
        if (failure != null) throw failure;
        if (released) throw new IllegalStateException("Decoder released");
    }

    @Override
    public synchronized DecoderInputBuffer dequeueInputBuffer() throws FfmpegDecoderException {
        checkState();
        if (borrowed != null) throw new IllegalStateException("Input already dequeued");
        borrowed = freeInputs.pollFirst();
        return borrowed;
    }

    @Override
    public synchronized void queueInputBuffer(DecoderInputBuffer input) throws FfmpegDecoderException {
        checkState();
        if (input == null || borrowed != input) throw new IllegalStateException("Invalid input");
        if (input.isEndOfStream()) eosQueued = true;
        else highestPts = Math.max(highestPts, input.timeUs);
        inputs.addLast(input);
        borrowed = null;
        notifyAll();
    }

    @Override
    public synchronized VideoDecoderOutputBuffer dequeueOutputBuffer() throws FfmpegDecoderException {
        checkState();
        VideoDecoderOutputBuffer next = outputs.pollFirst();
        if (next != null) currentPts = next.timeUs;
        return next;
    }

    // Decode order differs from presentation order for B frames.
    synchronized boolean presentingFinalFrame() {
        return eosQueued && currentPts == highestPts;
    }

    private synchronized void recycleOutput(VideoDecoderOutputBuffer output) {
        if (released) {
            output.data = null;
            return;
        }
        // DecoderVideoRenderer still reads timeUs just after release. Clear on checkout.
        freeOutputs.addLast(output);
        notifyAll();
    }

    private synchronized void recycleInput(DecoderInputBuffer input) {
        input.clear();
        freeInputs.addLast(input);
    }

    @Override
    public synchronized void flush() {
        generation++;
        highestPts = Long.MIN_VALUE;
        currentPts = C.TIME_UNSET;
        eosQueued = false;
        skipped = 0;
        if (borrowed != null) {
            recycleInput(borrowed);
            borrowed = null;
        }
        while (!inputs.isEmpty()) recycleInput(inputs.removeFirst());
        while (!outputs.isEmpty()) recycleOutput(outputs.removeFirst());
        notifyAll();
    }

    @Override
    public void release() {
        synchronized (this) {
            released = true;
            notifyAll();
        }
        boolean interrupted = false;
        while (worker.isAlive()) {
            try {
                worker.join();
            } catch (InterruptedException e) {
                interrupted = true;
            }
        }
        // A renderer holding one output retains this decoder through its release callback.
        // Drop the rest of the pool only after the worker stops touching direct buffers.
        synchronized (this) {
            borrowed = null;
            inputs.clear();
            freeInputs.clear();
            while (!outputs.isEmpty()) outputs.removeFirst().data = null;
            while (!freeOutputs.isEmpty()) freeOutputs.removeFirst().data = null;
        }
        if (interrupted) Thread.currentThread().interrupt();
    }

    private void run() {
        long lastGeneration = 0;
        try {
            while (true) {
                DecoderInputBuffer input;
                long current;
                long startUs;
                synchronized (this) {
                    while (!released && inputs.isEmpty()) wait();
                    if (released) return;
                    input = inputs.removeFirst();
                    current = generation;
                    startUs = outputStartUs;
                }
                if (lastGeneration != current) {
                    nativeFlush(context);
                    lastGeneration = current;
                }
                boolean eos = input.isEndOfStream();
                ByteBuffer data = eos ? null : input.data;
                if (!eos && (data == null || !data.hasRemaining())) {
                    recycleInput(input);
                    continue;
                }
                // Drain to EAGAIN before every subsequent send, as required by libavcodec.
                int status;
                Trace.beginSection("ffmpeg.send");
                try {
                    status = nativeSend(context, data, eos ? 0 : data.position(),
                            eos ? 0 : data.remaining(), input.timeUs);
                } finally {
                    Trace.endSection();
                }
                recycleInput(input);
                if (status < 0) throw new FfmpegDecoderException("AVC send failed: " + status);
                drain(current, startUs);
            }
        } catch (InterruptedException | RuntimeException | OutOfMemoryError e) {
            fail(new FfmpegDecoderException("AVC worker failed", e));
        } catch (FfmpegDecoderException e) {
            fail(e);
        } finally {
            nativeDestroy(context);
        }
    }

    private synchronized void fail(FfmpegDecoderException exception) {
        failure = exception;
    }

    private void drain(long current, long startUs)
            throws InterruptedException, FfmpegDecoderException {
        while (true) {
            int result;
            Trace.beginSection("ffmpeg.receive");
            try {
                result = nativeReceive(context, frameInfo);
            } finally {
                Trace.endSection();
            }
            if (result == NEED_INPUT) return;
            if (result < 0) throw new FfmpegDecoderException("AVC receive failed: " + result);
            boolean eos = result == END_OF_STREAM;
            VideoDecoderOutputBuffer output;
            synchronized (this) {
                if (released || generation != current) return;
                if (!eos && frameInfo[0] < startUs) {
                    skipped++;
                    continue;
                }
                if (freeOutputs.isEmpty()) {
                    Trace.beginSection("ffmpeg.waitForBuffer");
                    try {
                        while (!released && generation == current && freeOutputs.isEmpty()) wait();
                    } finally {
                        Trace.endSection();
                    }
                }
                if (released || generation != current) return;
                output = freeOutputs.removeFirst();
            }
            output.clear();
            if (eos) {
                output.addFlag(C.BUFFER_FLAG_END_OF_STREAM);
            } else {
                int width = (int) frameInfo[1];
                int height = (int) frameInfo[2];
                // swscale needs padded rows. Native code validates the size before returning.
                int bytes = yuv ? width * height + 2 * ((width + 1) / 2) * ((height + 1) / 2)
                        : ((width * 4 + 63) & ~63) * height + 64;
                if (output.data == null || output.data.capacity() < bytes) {
                    output.data = ByteBuffer.allocateDirect(bytes);
                }
                int status;
                Trace.beginSection(yuv ? "ffmpeg.copyI420" : "ffmpeg.convertRGBA");
                try {
                    status = yuv ? nativeCopyYuv(context, output.data) : nativeConvert(context, output.data);
                } finally {
                    Trace.endSection();
                }
                if (status < 0) throw new FfmpegDecoderException("AVC conversion failed: " + status);
                output.init(frameInfo[0], C.VIDEO_OUTPUT_MODE_SURFACE_YUV, null);
                output.format = format;
                output.decoderPrivate = (frameInfo[3] << 1) | frameInfo[4];
                boolean transpose = format.rotationDegrees == 90 || format.rotationDegrees == 270;
                output.initForPrivateFrame(transpose ? height : width, transpose ? width : height);
            }
            synchronized (this) {
                if (released || current != generation) {
                    recycleOutput(output);
                    return;
                }
                output.skippedOutputBufferCount = skipped;
                skipped = 0;
                outputs.addLast(output);
            }
            if (eos) return;
        }
    }

    static void render(VideoDecoderOutputBuffer output, Surface surface) throws FfmpegDecoderException {
        if (!surface.isValid()) return;
        int status = nativeRender(output.data, output.width, output.height,
                output.format.rotationDegrees, surface);
        if (status != 0 && surface.isValid()) {
            throw new FfmpegDecoderException("AVC surface output failed: " + status);
        }
    }

    private static native long nativeCreate(byte[] initializationData);
    private static native int nativeSend(long context, ByteBuffer data, int offset, int size, long ptsUs);
    private static native int nativeReceive(long context, long[] frameInfo);
    private static native int nativeCopyYuv(long context, ByteBuffer pixels);
    private static native int nativeConvert(long context, ByteBuffer pixels);
    private static native int nativeRender(ByteBuffer pixels, int width, int height, int rotation,
            Surface surface);
    private static native void nativeFlush(long context);
    private static native void nativeDestroy(long context);
}
