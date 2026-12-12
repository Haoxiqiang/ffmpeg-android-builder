package com.haoxiqiang.ffmpeg.media3;

import android.annotation.TargetApi;
import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.PixelCopy;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.ViewGroup;

import androidx.media3.common.Format;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.decoder.VideoDecoderOutputBuffer;

import com.haoxiqiang.ffmpegsample.MainActivity;

import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Check the actual window buffer after CPU or GLES presentation, independently of demux and decode. */
@UnstableApi
public final class YuvRegression {
    private static final int WIDTH = 128, HEIGHT = 96;
    // Top left, top right, bottom left, bottom right. Neutral levels discriminate
    // range; the two chromatic patches discriminate matrix and U/V ordering.
    private static final int[][] YUV = {
            {16, 235, 116, 144}, {128, 128, 188, 70}, {128, 128, 168, 166}
    };
    private static final int[][] RGB = {
            {0x000000, 0xffffff, 0xb43ced, 0xd28d20}, // 601 limited
            {0x101010, 0xebebeb, 0xac43de, 0xc58929}, // 601 full
            {0x000000, 0xffffff, 0xbc52f3, 0xd98d1b}, // 709 limited
            {0x101010, 0xebebeb, 0xb356e3, 0xcc8924}  // 709 full
    };
    private static final int[][] ORDER = {
            {0, 1, 2, 3}, {2, 0, 3, 1}, {3, 2, 1, 0}, {1, 3, 0, 2}
    };

    private YuvRegression() {}

    public static void run(Instrumentation instrumentation, Bundle result, boolean useGl)
            throws Exception {
        String prefix = useGl ? "gles_" : "cpu_";
        if (Build.VERSION.SDK_INT < 24) {
            result.putString(prefix + "pixels", "UNAVAILABLE_API_24");
            return;
        }
        Intent intent = new Intent(instrumentation.getTargetContext(), MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Activity screen = instrumentation.startActivitySync(intent);
        try {
            CountDownLatch ready = new CountDownLatch(1);
            AtomicReference<Surface> target = new AtomicReference<>();
            instrumentation.runOnMainSync(() -> {
                SurfaceView view = new SurfaceView(screen);
                SurfaceHolder holder = view.getHolder();
                holder.setFormat(PixelFormat.RGBA_8888);
                holder.setFixedSize(WIDTH, HEIGHT);
                holder.addCallback(new SurfaceHolder.Callback() {
                    @Override public void surfaceCreated(SurfaceHolder h) {}
                    @Override public void surfaceDestroyed(SurfaceHolder h) { target.set(null); }
                    @Override public void surfaceChanged(SurfaceHolder h, int format, int w, int height) {
                        if (w == WIDTH && height == HEIGHT) {
                            target.set(h.getSurface());
                            ready.countDown();
                        }
                    }
                });
                screen.addContentView(view, new ViewGroup.LayoutParams(WIDTH, HEIGHT));
            });
            if (!ready.await(5, TimeUnit.SECONDS) || target.get() == null) {
                throw new AssertionError("No Surface for pixel test");
            }
            verify(target.get(), result, useGl, prefix);
        } finally {
            instrumentation.runOnMainSync(screen::finish);
            instrumentation.waitForIdleSync();
        }
    }

    private static ByteBuffer pattern(int width, int height) {
        int cw = (width + 1) / 2, ch = (height + 1) / 2;
        ByteBuffer data = ByteBuffer.allocateDirect(width * height + 2 * cw * ch);
        for (int plane = 0; plane < 3; plane++) {
            int w = plane == 0 ? width : cw;
            int h = plane == 0 ? height : ch;
            for (int y = 0; y < h; y++) {
                for (int x = 0; x < w; x++) {
                    int patch = (y < h / 2 ? 0 : 2) + (x < w / 2 ? 0 : 1);
                    data.put((byte) YUV[plane][patch]);
                }
            }
        }
        data.flip();
        return data;
    }

    private static void drawRgba(Surface surface, int w, int h, int turn, int[] colors)
            throws FfmpegDecoderException {
        int stride = (w * 4 + 63) & ~63;
        ByteBuffer data = ByteBuffer.allocateDirect(stride * h);
        for (int y = 0; y < h; y++) {
            data.position(y * stride);
            for (int x = 0; x < w; x++) {
                int rgb = colors[(y < h / 2 ? 0 : 2) + (x < w / 2 ? 0 : 1)];
                data.put((byte) (rgb >> 16)).put((byte) (rgb >> 8)).put((byte) rgb).put((byte) 255);
            }
        }
        VideoDecoderOutputBuffer output = new VideoDecoderOutputBuffer(buffer -> {});
        output.data = data;
        output.format = new Format.Builder().setRotationDegrees(turn * 90).build();
        boolean swap = turn % 2 != 0;
        output.initForPrivateFrame(swap ? h : w, swap ? w : h);
        FfmpegVideoDecoder.render(output, surface);
    }

    @TargetApi(24)
    private static void verify(Surface surface, Bundle result, boolean useGl, String prefix)
            throws Exception {
        if (!useGl && !FfmpegLibrary.isAvailable()) throw new AssertionError("Missing Media3 bridge");
        YuvSurface renderer = useGl ? new YuvSurface() : null;
        Handler handler = new Handler(Looper.getMainLooper());
        Bitmap bitmap = Bitmap.createBitmap(WIDTH, HEIGHT, Bitmap.Config.ARGB_8888);
        int frames = 0, maxError = 0;
        try {
            for (int color = 0; color < RGB.length; color++) {
                // Exercise changing texture storage and odd chroma dimensions.
                int w = 64 + color, h = 48 + color;
                ByteBuffer pixels = useGl ? pattern(w, h) : null;
                for (int turn = 0; turn < ORDER.length; turn++) {
                    if (useGl) {
                        renderer.draw(surface, pixels, w, h, turn * 90, color < 2 ? 5 : 1, color % 2 == 1);
                    } else {
                        drawRgba(surface, w, h, turn, RGB[color]);
                    }
                    CountDownLatch copied = new CountDownLatch(1);
                    int[] status = new int[1];
                    PixelCopy.request(surface, bitmap, code -> {
                        status[0] = code;
                        copied.countDown();
                    }, handler);
                    if (!copied.await(5, TimeUnit.SECONDS)) throw new AssertionError("PixelCopy timeout");
                    if (status[0] != PixelCopy.SUCCESS) throw new AssertionError("PixelCopy " + status[0]);
                    for (int patch = 0; patch < 4; patch++) {
                        int x = WIDTH * (patch % 2 == 0 ? 1 : 3) / 4;
                        int y = HEIGHT * (patch < 2 ? 1 : 3) / 4;
                        int measured = bitmap.getPixel(x, y);
                        int expected = RGB[color][ORDER[turn][patch]];
                        for (int shift = 0; shift <= 16; shift += 8) {
                            int delta = Math.abs(((measured >> shift) & 255) - ((expected >> shift) & 255));
                            if (delta > 4) {
                                throw new AssertionError("Color " + color + ", rotation " + turn * 90
                                        + ", patch " + patch + ": expected " + Integer.toHexString(expected)
                                        + ", got " + Integer.toHexString(measured));
                            }
                            maxError = Math.max(maxError, delta);
                        }
                    }
                    result.putInt(prefix + "pixel_frames", ++frames);
                    result.putInt(prefix + "pixel_checks", frames * 4);
                    result.putInt(prefix + "pixel_max_error", maxError);
                }
            }
            result.putString(prefix + "pixels", "PASS");
        } finally {
            if (renderer != null) renderer.release();
            bitmap.recycle();
        }
    }
}
