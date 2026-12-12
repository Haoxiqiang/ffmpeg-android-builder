package com.haoxiqiang.ffmpeg.media3;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.os.Bundle;
import android.os.SystemClock;

import androidx.media3.common.Format;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.decoder.DecoderInputBuffer;
import androidx.media3.decoder.VideoDecoderOutputBuffer;

import com.haoxiqiang.ffmpegsample.R;

import java.nio.ByteBuffer;
import java.util.Arrays;

/** Hold a frame across decoder teardown, as a renderer replacing its Surface can do. */
@UnstableApi
public final class VideoBufferRegression {
    private VideoBufferRegression() {}

    private static byte[] bytes(ByteBuffer buffer) {
        byte[] data = new byte[buffer.remaining()];
        buffer.get(data);
        return data;
    }

    public static void run(Context context, Bundle result, boolean useGl) throws Exception {
        if (!FfmpegLibrary.isAvailable()) throw new AssertionError("Missing Media3 bridge");
        MediaExtractor reader = new MediaExtractor();
        try (AssetFileDescriptor fd = context.getResources().openRawResourceFd(R.raw.sample_h264_aac)) {
            reader.setDataSource(fd.getFileDescriptor(), fd.getStartOffset(), fd.getLength());
            for (int i = 0; i < reader.getTrackCount(); i++) {
                MediaFormat track = reader.getTrackFormat(i);
                if (!"video/avc".equals(track.getString(MediaFormat.KEY_MIME))) continue;
                reader.selectTrack(i);
                Format format = new Format.Builder().setInitializationData(Arrays.asList(
                        bytes(track.getByteBuffer("csd-0")), bytes(track.getByteBuffer("csd-1")))).build();
                checkPool(new FfmpegVideoDecoder(format, useGl), reader, result);
                return;
            }
            throw new AssertionError("Missing AVC track");
        } finally {
            reader.release();
        }
    }

    private static void checkPool(FfmpegVideoDecoder decoder, MediaExtractor reader, Bundle result)
            throws Exception {
        VideoDecoderOutputBuffer[] frames = new VideoDecoderOutputBuffer[3];
        long deadline = SystemClock.elapsedRealtime() + 5000;
        int held = 0;
        int returned = 0;
        ByteBuffer outstanding;
        try {
            while (held < frames.length) {
                if (SystemClock.elapsedRealtime() >= deadline) throw new AssertionError("Output pool timeout");
                VideoDecoderOutputBuffer frame = decoder.dequeueOutputBuffer();
                if (frame != null) {
                    frames[held++] = frame;
                    continue;
                }
                DecoderInputBuffer input = decoder.dequeueInputBuffer();
                if (input == null) {
                    SystemClock.sleep(2);
                    continue;
                }
                input.ensureSpaceForWrite(256 * 1024);
                int size = reader.readSampleData(input.data, 0);
                if (size <= 0) throw new AssertionError("Missing AVC access unit");
                input.data.position(size);
                input.flip();
                input.timeUs = reader.getSampleTime();
                decoder.queueInputBuffer(input);
                reader.advance();
            }
            // Invalidate the worker's pending frame before returning two slots.
            decoder.flush();
            outstanding = frames[2].data;
            for (int i = 0; i < 2; i++) {
                returned += frames[i].data.capacity();
                frames[i].release();
            }
        } finally {
            decoder.release();
        }
        if (frames[0].data != null || frames[1].data != null) {
            throw new AssertionError("Returned frames retained after release");
        }
        if (frames[2].data != outstanding || !outstanding.isDirect()) {
            throw new AssertionError("Outstanding frame invalidated during release");
        }
        frames[2].release();
        int remaining = 0;
        for (VideoDecoderOutputBuffer frame : frames) {
            if (frame.data != null) remaining += frame.data.capacity();
        }
        result.putInt("media3_returned_bytes", returned);
        result.putInt("media3_retained_bytes", remaining);
        if (remaining != 0) throw new AssertionError("Retained output bytes: " + remaining);
    }
}
