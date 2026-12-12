package com.haoxiqiang.ffmpegsample;

import android.os.Bundle;
import android.os.Debug;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;

import com.haoxiqiang.ffmpeg.FFmpeg;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/** Long-running CLI exercises sharing the quick regression's media assertions. */
final class JniSoak {
    private final FFmpegRegressionInstrumentation runner;
    private final File video;
    private final File audio;

    JniSoak(FFmpegRegressionInstrumentation runner, File video, File audio) {
        this.runner = runner;
        this.video = video;
        this.audio = audio;
    }

    void run(Bundle result, boolean quick) throws Exception {
        run(result, quick, "mixed");
    }

    void run(Bundle result, boolean quick, String mode) throws Exception {
        boolean cancel = mode.equals("mixed") || mode.equals("jni-cancel");
        boolean commands = mode.equals("mixed") || mode.equals("jni-commands");
        if (!mode.equals("mixed")) result.putString("jni_control", mode);
        result.putInt("jni_commands", 0);
        result.putInt("jni_cancel_running", 0);
        result.putInt("jni_cancel_queued", 0);
        result.putInt("jni_cancel_released", 0);
        String[] aac = SampleMedia.opusArgs(runner.getTargetContext(), false);
        Bundle checks = new Bundle();
        ConversionRegression conversions = new ConversionRegression(runner.getTargetContext(), checks);
        File broken = new File(video.getParentFile(), "truncated.mp4");
        try (RandomAccessFile source = new RandomAccessFile(video, "r");
             RandomAccessFile truncated = new RandomAccessFile(broken, "rw")) {
            byte[] header = new byte[16];
            source.readFully(header);
            truncated.setLength(0);
            truncated.write(header);
        }
        sample(0, 0, 0);
        for (int batch = 1; batch <= (quick ? 2 : 20); batch++) {
            long start = SystemClock.elapsedRealtime();
            long maxCancel = 0;
            for (int i = 0; i < 5; i++) {
                int round = (batch - 1) * 5 + i + 1;
                result.putInt("jni_round", round);
                if (cancel) {
                    maxCancel = Math.max(maxCancel, cancelRunning(video, true));
                    result.putInt("jni_cancel_running", round);
                    result.putInt("jni_cancel_queued", round);
                    result.putInt("jni_cancel_released", round);
                }
                if (!commands) continue;

                // Ten sequential invocations per round, excluding the cancellation pair.
                // Recovery after cancellation, two AAC calls, one bad input, two remuxes,
                // three log-isolation calls and a final recovery.
                remux(checks, audio);
                conversions.transcode(aac, null);
                File target = new File(video.getParentFile(), "broken-output.mp4");
                FFmpeg.Result failed = FFmpeg.executeWithOutput(new String[]{
                        "-y", "-progress", "pipe:1", "-i", broken.getPath(), "-c", "copy", target.getPath()
                });
                check(failed.exitCode != 0 && failed.output.contains(broken.getName()),
                        "Unexpected truncated input result " + failed.exitCode);
                remux(checks, null);
                remux(checks, audio);
                check(runner.runLogCallbackTest(checks) == 0, checks.getString("log_callback"));
                remux(checks, null);
                result.putInt("jni_commands", round * 10);
            }
            // Approximate the cancellation cadence for the two faster controls.
            if (!cancel) SystemClock.sleep(Math.max(0L, 6000L - (SystemClock.elapsedRealtime() - start)));
            sample(batch, result.getInt("jni_commands"), maxCancel);
            result.putInt("jni_samples", batch + 1);
        }
    }

    private void remux(Bundle checks, File soundtrack) {
        check(runner.runRemuxTest(checks, video, soundtrack) == 0,
                checks.getString(soundtrack == null ? "remux_video" : "remux_video_audio"));
    }

    static long cancelRunning(File video, boolean testQueue) throws Exception {
        File output = new File(video.getParentFile(), "cancel.mp4");
        FFmpeg.Session running = FFmpeg.createSession(new String[]{
                "-hide_banner", "-progress", "pipe:1", "-re", "-stream_loop", "30",
                "-i", video.getPath(), "-c", "copy", "-t", "30", "-y", output.getPath()
        });
        CountDownLatch started = new CountDownLatch(1);
        CountDownLatch continued = new CountDownLatch(1);
        AtomicBoolean queuedCancelled = new AtomicBoolean();
        running.setProgressCallback((key, value) -> {
            if ("progress".equals(key) && "continue".equals(value)) {
                if (queuedCancelled.get()) continued.countDown();
                started.countDown();
            }
        });
        FutureTask<FFmpeg.Result> active = new FutureTask<>(running::execute);
        Thread worker = new Thread(active, "jni-active");
        Thread queuedThread = null;
        long elapsed;
        worker.start();
        try {
            check(started.await(5, TimeUnit.SECONDS), "Missing progress before cancel");
            check(!active.isDone() && outputOpen(output), "Missing open output before cancel");
            if (testQueue) {
                FFmpeg.Session waiting = FFmpeg.createSession(new String[]{"-version"});
                AtomicInteger callbacks = new AtomicInteger();
                waiting.setLogCallback((level, message) -> callbacks.incrementAndGet());
                waiting.setProgressCallback((key, value) -> callbacks.incrementAndGet());
                FutureTask<FFmpeg.Result> queued = new FutureTask<>(waiting::execute);
                queuedThread = new Thread(queued, "jni-queued");
                queuedThread.start();
                try {
                    long deadline = SystemClock.elapsedRealtime() + 5000;
                    while (queuedThread.getState() != Thread.State.BLOCKED && !queued.isDone()
                            && SystemClock.elapsedRealtime() < deadline) {
                        Thread.sleep(5);
                    }
                    check(queuedThread.getState() == Thread.State.BLOCKED, "Session did not queue");
                    waiting.cancel();
                    waiting.cancel();
                    queuedCancelled.set(true);
                    check(continued.await(5, TimeUnit.SECONDS) && !active.isDone(),
                            "Queued cancellation affected running command");
                    elapsed = stop(running, active);
                    FFmpeg.Result skipped = queued.get(5, TimeUnit.SECONDS);
                    check(skipped.exitCode == FFmpeg.RESULT_CANCELLED && skipped.output.isEmpty()
                            && callbacks.get() == 0, "Cancelled session executed or received callbacks");
                } finally {
                    waiting.cancel();
                }
            } else {
                elapsed = stop(running, active);
            }
        } finally {
            running.cancel();
            worker.join(10000);
            if (queuedThread != null) queuedThread.join(5000);
        }
        check(!worker.isAlive(), "Active worker still running after cancel");
        check(queuedThread == null || !queuedThread.isAlive(), "Queued worker still running after cancel");
        check(!outputOpen(output), "Output descriptor leaked after cancel");
        return elapsed;
    }

    private static boolean outputOpen(File output) throws Exception {
        String path = output.getCanonicalPath();
        File[] descriptors = new File("/proc/self/fd").listFiles();
        if (descriptors == null) throw new IOException("Cannot read /proc/self/fd");
        for (File fd : descriptors) {
            try {
                String target = Os.readlink(fd.getPath());
                if (path.equals(target) || (path + " (deleted)").equals(target)) return true;
            } catch (ErrnoException e) {
                // The directory descriptor itself closes before we read its link.
                if (e.errno != OsConstants.ENOENT) throw e;
            }
        }
        return false;
    }

    private static long stop(FFmpeg.Session running, FutureTask<FFmpeg.Result> active) throws Exception {
        long start = SystemClock.elapsedRealtime();
        running.cancel();
        running.cancel();
        int code = active.get(10, TimeUnit.SECONDS).exitCode;
        // FFmpeg 9.1 returns 255 when the CLI received an interrupt during transcode.
        check(code == 255, "Expected interrupted transcode, exit=" + code);
        return SystemClock.elapsedRealtime() - start;
    }

    private void sample(int batch, int commands, long cancelMax) throws Exception {
        JSONObject sample = new JSONObject()
                .put("batch", batch)
                .put("commands", commands)
                .put("native_heap_bytes", Debug.getNativeHeapAllocatedSize())
                .put("rss_kb", rssKb())
                .put("fds", countEntries("/proc/self/fd"))
                .put("threads", countEntries("/proc/self/task"))
                .put("cancel_max_ms", cancelMax);
        Bundle status = new Bundle();
        status.putString("jni_sample", sample.toString());
        runner.sendStatus(1, status);
    }

    private static int countEntries(String path) throws IOException {
        String[] entries = new File(path).list();
        if (entries == null) throw new IOException("Cannot read " + path);
        return entries.length;
    }

    private static long rssKb() throws IOException {
        // Avoid allocating a charset decoder and a regex matcher on every heap sample.
        try (BufferedInputStream status = new BufferedInputStream(new FileInputStream("/proc/self/status"))) {
            StringBuilder line = new StringBuilder();
            for (int b; (b = status.read()) != -1; ) {
                if (b != '\n') {
                    line.append((char) b);
                    continue;
                }
                if (line.indexOf("VmRSS:") == 0) {
                    String value = line.substring(6).trim();
                    if (!value.endsWith(" kB")) throw new IOException("Unexpected VmRSS unit");
                    return Long.parseLong(value.substring(0, value.length() - 3).trim());
                }
                line.setLength(0);
            }
        }
        throw new IOException("Missing VmRSS");
    }

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }
}
