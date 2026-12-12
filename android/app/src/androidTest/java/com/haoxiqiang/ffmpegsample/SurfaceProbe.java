package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.PixelFormat;
import android.os.Bundle;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.view.SurfaceHolder;
import android.view.SurfaceView;

import java.io.File;
import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Control for CPU playback: present solid colors without a player, codec or JNI bridge. */
final class SurfaceProbe {
    static void run(Instrumentation runner, Bundle result) throws Exception {
        Activity screen = runner.startActivitySync(new Intent(runner.getTargetContext(), Activity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        try {
            CountDownLatch ready = new CountDownLatch(1);
            SurfaceHolder[] target = new SurfaceHolder[1];
            runner.runOnMainSync(() -> {
                SurfaceView view = new SurfaceView(screen);
                SurfaceHolder holder = target[0] = view.getHolder();
                holder.setFormat(PixelFormat.RGBA_8888);
                holder.setFixedSize(320, 180);
                holder.addCallback(new SurfaceHolder.Callback() {
                    @Override public void surfaceCreated(SurfaceHolder h) {}
                    @Override public void surfaceDestroyed(SurfaceHolder h) {}
                    @Override public void surfaceChanged(SurfaceHolder h, int f, int w, int height) {
                        if (w == 320 && height == 180) ready.countDown();
                    }
                });
                screen.setContentView(view);
            });
            if (!ready.await(15, TimeUnit.SECONDS)) throw new AssertionError("Missing CPU surface");
            SurfaceHolder holder = target[0];
            for (int i = 1; i <= 130; i++) {
                Canvas canvas = holder.lockCanvas();
                if (canvas == null) throw new AssertionError("Cannot lock CPU surface");
                try {
                    canvas.drawColor((i & 1) == 0 ? 0xff004488 : 0xff008844);
                } finally {
                    holder.unlockCanvasAndPost(canvas);
                }
                SystemClock.sleep(33);
                if ((i - 10) % 40 == 0) {
                    int frames = i - 10;
                    result.putInt("surface_frames", frames);
                    result.putInt("surface_fences_" + frames, fences());
                    runner.sendStatus(1, new Bundle(result));
                }
            }
            // Three consecutive windows retaining at least half a fence per frame.
            int growth = Integer.MAX_VALUE;
            for (int i = 40; i <= 120; i += 40) {
                growth = Math.min(growth, result.getInt("surface_fences_" + i)
                        - result.getInt("surface_fences_" + (i - 40)));
            }
            result.putInt("surface_fence_growth", Math.max(0, growth));
            if (growth >= 20) throw new AssertionError("Sustained sync_file growth without playback");
        } finally {
            runner.runOnMainSync(screen::finish);
        }
    }

    static int fences() throws IOException, ErrnoException {
        File[] files = new File("/proc/self/fd").listFiles();
        if (files == null) throw new IOException("Cannot sample descriptors");
        int count = 0;
        for (File fd : files) {
            try {
                String target = Os.readlink(fd.getPath());
                if (target.equals("anon_inode:sync_file") || target.equals("anon_inode:[sync_file]")) count++;
            } catch (ErrnoException e) {
                if (e.errno != OsConstants.ENOENT) throw e;
            }
        }
        return count;
    }
}
