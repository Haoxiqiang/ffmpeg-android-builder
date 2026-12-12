package com.haoxiqiang.ffmpegsample;

import android.app.Instrumentation;
import android.content.Context;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.os.Bundle;
import android.os.SystemClock;

import com.haoxiqiang.ffmpeg.FFmpeg;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileReader;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

public final class FFmpegRegressionInstrumentation extends Instrumentation {
    private static final int RESULT_OK = 0;
    private static final int RESULT_FAILED = 1;

    private boolean benchmark;

    @Override
    public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        benchmark = arguments != null && "true".equals(arguments.getString("benchmark"));
        start();
    }

    @Override
    public void onStart() {
        Bundle result = new Bundle();
        if (benchmark) {
            try {
                File video = copyAsset("video.mp4");
                File audio = copyAsset("audio.m4a");
                File target = new File(getTargetContext().getCacheDir(), "bench.mp4");
                result.putString("version", FFmpeg.version());
                measure(result, "remux", new String[]{"-y", "-i", video.getPath(), "-i",
                        audio.getPath(), "-map", "0:v", "-map", "1:a", "-c", "copy",
                        "-movflags", "+faststart", target.getPath()});
                measure(result, "aac", SampleMedia.opusArgs(getTargetContext(), false));
                reportPeakMemory(result);
                result.putString("summary", "PASS");
                finish(RESULT_OK, result);
            } catch (IOException | RuntimeException | LinkageError error) {
                result.putString("summary", "FAIL " + error);
                finish(RESULT_FAILED, result);
            }
            return;
        }
        int failures = 0;

        failures += runVersionApiTest(result);
        failures += runCommandTest(result, "command_formats",
                new String[]{"-hide_banner", "-formats"},
                "Formats:");
        failures += runCommandTest(result, "command_version",
                new String[]{"-version"},
                "ffmpeg version");
        failures += runLogCallbackTest(result);
        if (!"cloak-remux-min".equals(BuildConfig.FFMPEG_PROFILE)) {
            failures += runSampleProbeTest(result);
            failures += runSampleTranscodeTest(result);
        }
        try {
            File video = copyAsset("video.mp4");
            File audio = copyAsset("audio.m4a");
            failures += runRemuxTest(result, video, null);
            failures += runRemuxTest(result, video, audio);
            try {
                new ConversionRegression(getTargetContext(), result).run(video, this::copyAsset);
                result.putString("conversions", "PASS");
                reportPeakMemory(result);
            } catch (Exception | AssertionError error) {
                android.util.Log.e("ConversionRegression", "Conversion failed", error);
                result.putString("conversions", "FAIL " + error);
                failures++;
            }
            int cancellationFailures = runCancellationTest(result, video);
            failures += cancellationFailures;
            if (cancellationFailures == 0) {
                failures += runRepeatedSessionTest(result);
            }
        } catch (IOException | RuntimeException exception) {
            result.putString("remux_setup", "FAIL " + exception);
            failures++;
        }

        try {
            new Media3Regression(this).run(result);
        } catch (Exception | AssertionError error) {
            android.util.Log.e("Media3Regression", "Playback regression failed", error);
            result.putString("media3", "FAIL " + error);
            failures++;
        }
        result.putString("summary", failures == 0 ? "PASS" : "FAIL");
        result.putInt("failures", failures);
        finish(failures == 0 ? RESULT_OK : RESULT_FAILED, result);
    }

    // Exclude asset extraction and two warmups. Keep I/O in each measurement.
    private void measure(Bundle result, String name, String[] args) throws IOException {
        long[] elapsed = new long[11];
        long[] cpu = new long[elapsed.length];
        File output = new File(args[args.length - 1]);
        for (int i = -2; i < elapsed.length; ++i) {
            if (output.exists() && !output.delete()) throw new IOException("Cannot clear " + output);
            long startCpu = android.os.Process.getElapsedCpuTime();
            long start = System.nanoTime();
            int code = FFmpeg.execute(args);
            long nanos = System.nanoTime() - start;
            long cpuMs = android.os.Process.getElapsedCpuTime() - startCpu;
            if (code != 0 || output.length() == 0) throw new IOException(name + " exit " + code);
            if (i >= 0) {
                elapsed[i] = nanos;
                cpu[i] = cpuMs;
            }
        }
        java.util.Arrays.sort(elapsed);
        java.util.Arrays.sort(cpu);
        result.putDouble(name + "_median_ms", elapsed[elapsed.length / 2] / 1e6);
        result.putLong(name + "_median_cpu_ms", cpu[cpu.length / 2]);
    }

    // High-water mark for this process through the conversions, before playback.
    private static void reportPeakMemory(Bundle result) {
        try (BufferedReader status = new BufferedReader(new FileReader("/proc/self/status"))) {
            String line;
            while ((line = status.readLine()) != null) {
                if (line.startsWith("VmHWM:")) {
                    result.putString("peak_rss", line.substring(6).trim());
                    return;
                }
            }
        } catch (IOException | SecurityException ignored) {
            // Some devices restrict access to procfs.
        }
        result.putString("peak_rss", "unavailable");
    }

    private int runVersionApiTest(Bundle result) {
        String version = FFmpeg.version();
        if (!"9.1".equals(version)) {
            result.putString("version_api", "FAIL expected 9.1, got " + version);
            return 1;
        }

        result.putString("version_api", "PASS " + version);
        return 0;
    }

    private int runCommandTest(Bundle result, String name, String[] args, String expectedText) {
        FFmpeg.Result commandResult = FFmpeg.executeWithOutput(args);
        String output = commandResult.output == null ? "" : commandResult.output;

        if (commandResult.exitCode != 0) {
            result.putString(name, "FAIL exit=" + commandResult.exitCode + " output=" + snippet(output));
            return 1;
        }

        if (!output.contains(expectedText)) {
            result.putString(name, "FAIL missing \"" + expectedText + "\" output=" + snippet(output));
            return 1;
        }

        result.putString(name, "PASS output=" + snippet(output));
        return 0;
    }

    private int runLogCallbackTest(Bundle result) {
        AtomicInteger callbackCount = new AtomicInteger();
        FFmpeg.setLogCallback((level, message) -> {
            if (message != null && message.contains("Unrecognized option")) {
                callbackCount.incrementAndGet();
            }
        });

        try {
            FFmpeg.Result commandResult = FFmpeg.executeWithOutput(new String[]{"-definitely_not_an_option"});
            if (commandResult.exitCode == 0) {
                result.putString("log_callback", "FAIL command unexpectedly succeeded");
                return 1;
            }

            if (callbackCount.get() == 0) {
                result.putString("log_callback",
                        "FAIL callback not invoked output=" + snippet(commandResult.output));
                return 1;
            }

            int previous = callbackCount.get();
            FFmpeg.Session session = FFmpeg.createSession(new String[]{"-definitely_not_an_option"});
            AtomicInteger scoped = new AtomicInteger();
            session.setLogCallback((level, message) -> {
                if (message != null && message.contains("Unrecognized option")) {
                    scoped.incrementAndGet();
                }
            });
            if (session.execute().exitCode == 0 || callbackCount.get() != previous || scoped.get() == 0) {
                result.putString("log_callback", "FAIL session callback isolation");
                return 1;
            }
            int scopedCount = scoped.get();
            FFmpeg.executeWithOutput(new String[]{"-definitely_not_an_option"});
            if (callbackCount.get() <= previous || scoped.get() != scopedCount) {
                result.putString("log_callback", "FAIL session callback cleanup");
                return 1;
            }
            result.putString("log_callback", "PASS count=" + callbackCount.get());
            return 0;
        } finally {
            FFmpeg.setLogCallback(null);
        }
    }

    private int runSampleProbeTest(Bundle result) {
        try {
            return runCommandTest(result, "command_probe_sample",
                    SampleMedia.probeArgs(getTargetContext()),
                    "Input #0");
        } catch (IOException exception) {
            result.putString("command_probe_sample", "FAIL " + exception.getMessage());
            return 1;
        }
    }

    private int runSampleTranscodeTest(Bundle result) {
        Context context = getTargetContext();
        AtomicInteger progressCount = new AtomicInteger();
        FFmpeg.setProgressCallback((key, value) -> {
            if ("progress".equals(key)) {
                progressCount.incrementAndGet();
            }
        });

        try {
            FFmpeg.Result commandResult = FFmpeg.executeWithOutput(SampleMedia.transcodeArgs(context));
            String output = commandResult.output == null ? "" : commandResult.output;
            File outputFile = SampleMedia.outputWav(context);

            if (commandResult.exitCode != 0) {
                result.putString("command_transcode_sample",
                        "FAIL exit=" + commandResult.exitCode + " output=" + snippet(output));
                return 1;
            }

            if (!outputFile.isFile() || outputFile.length() <= 44) {
                result.putString("command_transcode_sample",
                        "FAIL missing output file=" + outputFile.getAbsolutePath());
                return 1;
            }

            if (progressCount.get() == 0) {
                result.putString("command_transcode_sample",
                        "FAIL progress callback not invoked output=" + snippet(output));
                return 1;
            }

            result.putString("command_transcode_sample",
                    "PASS outputFile=" + outputFile.length()
                            + " progress=" + progressCount.get()
                            + " output=" + snippet(output));
            return 0;
        } catch (IOException exception) {
            result.putString("command_transcode_sample", "FAIL " + exception.getMessage());
            return 1;
        } finally {
            FFmpeg.setProgressCallback(null);
        }
    }

    private File copyAsset(String name) throws IOException {
        File destination = new File(getTargetContext().getCacheDir(), name);
        try (InputStream input = getContext().getAssets().open(name);
             FileOutputStream output = new FileOutputStream(destination)) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
        }
        return destination;
    }

    private int runRemuxTest(Bundle result, File video, File audio) {
        String key = audio == null ? "remux_video" : "remux_video_audio";
        File output = new File(getTargetContext().getCacheDir(), key + ".mp4");
        String[] args = audio == null
                ? new String[]{"-i", video.getPath(), "-c", "copy", "-movflags", "+faststart",
                        "-y", output.getPath()}
                : new String[]{"-i", video.getPath(), "-i", audio.getPath(), "-map", "0:v",
                        "-map", "1:a", "-c", "copy", "-movflags", "+faststart", "-y", output.getPath()};
        try {
            if (output.exists() && !output.delete()) {
                throw new IOException("Cannot remove previous result");
            }
            long started = SystemClock.elapsedRealtime();
            FFmpeg.Result command = FFmpeg.createSession(args).execute();
            result.putLong(key + "_ms", SystemClock.elapsedRealtime() - started);
            if (command.exitCode != 0) {
                throw new IOException("exit=" + command.exitCode + " " + snippet(command.output));
            }
            verifyFaststart(output);
            verifyTracks(output, audio != null);
            result.putString(key, "PASS");
            return 0;
        } catch (IOException | RuntimeException exception) {
            result.putString(key, "FAIL " + exception);
            return 1;
        }
    }

    // Fixtures are tiny, so all top-level MP4 boxes have 32-bit sizes.
    private static void verifyFaststart(File output) throws IOException {
        try (RandomAccessFile mp4 = new RandomAccessFile(output, "r")) {
            boolean foundMoov = false;
            while (mp4.getFilePointer() < mp4.length()) {
                long position = mp4.getFilePointer();
                long size = mp4.readInt() & 0xffffffffL;
                int type = mp4.readInt();
                if (size < 8 || position + size > mp4.length()) {
                    throw new IOException("Invalid MP4 box");
                }
                if (type == 0x6d6f6f76) { // moov
                    foundMoov = true;
                } else if (type == 0x6d646174) { // mdat
                    if (!foundMoov) {
                        throw new IOException("mdat precedes moov");
                    }
                    return;
                }
                mp4.seek(position + size);
            }
            throw new IOException("Missing mdat");
        }
    }

    private static void verifyTracks(File output, boolean audio) throws IOException {
        MediaExtractor extractor = new MediaExtractor();
        try {
            extractor.setDataSource(output.getPath());
            if (extractor.getTrackCount() != (audio ? 2 : 1)) {
                throw new IOException("Unexpected track count " + extractor.getTrackCount());
            }
            ByteBuffer sample = ByteBuffer.allocate(4096);
            for (int index = 0; index < extractor.getTrackCount(); index++) {
                String expected = index == 0 ? "video/avc" : "audio/mp4a-latm";
                String mime = extractor.getTrackFormat(index).getString(MediaFormat.KEY_MIME);
                extractor.selectTrack(index);
                extractor.seekTo(0, MediaExtractor.SEEK_TO_CLOSEST_SYNC);
                sample.clear();
                if (!expected.equals(mime) || extractor.readSampleData(sample, 0) <= 0) {
                    throw new IOException("Invalid track " + index + " mime=" + mime);
                }
                extractor.unselectTrack(index);
            }
        } finally {
            extractor.release();
        }
    }

    private int runRepeatedSessionTest(Bundle result) {
        String[] args = {"-version"};
        FFmpeg.Session skipped = FFmpeg.createSession(args);
        skipped.cancel();
        if (skipped.execute().exitCode != FFmpeg.RESULT_CANCELLED) {
            result.putString("sessions", "FAIL cancellation before execution");
            return 1;
        }
        for (int index = 0; index < 100; index++) {
            FFmpeg.Result command = FFmpeg.createSession(args).execute();
            if (command.exitCode != 0 || !command.output.contains("ffmpeg version")) {
                result.putString("sessions", "FAIL repeat " + index);
                return 1;
            }
        }
        result.putString("sessions", "PASS 100");
        return 0;
    }

    private int runCancellationTest(Bundle result, File video) {
        CountDownLatch progressSeen = new CountDownLatch(1);
        AtomicReference<FFmpeg.Result> commandResult = new AtomicReference<>();
        AtomicReference<Throwable> commandError = new AtomicReference<>();
        File output = new File(getTargetContext().getCacheDir(), "cancel.mp4");
        FFmpeg.Session session = FFmpeg.createSession(new String[]{
                "-hide_banner", "-progress", "pipe:1", "-re", "-stream_loop", "30",
                "-i", video.getPath(), "-c", "copy", "-t", "30", "-y", output.getPath()
        });
        session.setProgressCallback((key, value) -> {
            if ("progress".equals(key)) {
                progressSeen.countDown();
            }
        });
        Thread commandThread = new Thread(() -> {
            try {
                commandResult.set(session.execute());
            } catch (Throwable throwable) {
                commandError.set(throwable);
            }
        }, "ffmpeg-cancel-regression");

        long startedAt = System.currentTimeMillis();
        commandThread.start();

        try {
            if (!progressSeen.await(5, TimeUnit.SECONDS)) {
                session.cancel();
                result.putString("command_cancel", "FAIL no progress callback before cancellation");
                return 1;
            }

            session.cancel();
            commandThread.join(10000);
            long durationMs = System.currentTimeMillis() - startedAt;

            if (commandThread.isAlive()) {
                result.putString("command_cancel", "FAIL command still running after cancel");
                return 1;
            }

            Throwable error = commandError.get();
            if (error != null) {
                result.putString("command_cancel", "FAIL exception=" + error.getClass().getName()
                        + ": " + error.getMessage());
                return 1;
            }

            FFmpeg.Result cancelled = commandResult.get();
            if (cancelled == null) {
                result.putString("command_cancel", "FAIL missing command result");
                return 1;
            }

            if (cancelled.exitCode == 0) {
                result.putString("command_cancel",
                        "FAIL command completed successfully instead of cancelling output="
                                + snippet(cancelled.output));
                return 1;
            }

            result.putString("command_cancel",
                    "PASS exit=" + cancelled.exitCode + " durationMs=" + durationMs
                            + " output=" + snippet(cancelled.output));
            return 0;
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            session.cancel();
            result.putString("command_cancel", "FAIL interrupted");
            return 1;
        }
    }

    private String snippet(String value) {
        String compact = value.replace('\n', ' ').replace('\r', ' ').trim();
        if (compact.length() <= 240) {
            return compact;
        }
        return compact.substring(0, 240);
    }
}
