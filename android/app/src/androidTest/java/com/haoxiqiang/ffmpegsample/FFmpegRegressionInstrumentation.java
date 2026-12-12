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
import java.util.concurrent.atomic.AtomicInteger;

public final class FFmpegRegressionInstrumentation extends Instrumentation {
    private static final int RESULT_OK = 0;
    private static final int RESULT_FAILED = 1;

    private boolean benchmark, useGl;
    private String suite, pickerFolder, traceClip;

    @Override
    public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        benchmark = arguments != null && "true".equals(arguments.getString("benchmark"));
        useGl = arguments != null && "gles".equals(arguments.getString("renderer"));
        suite = arguments == null ? null : arguments.getString("suite");
        traceClip = arguments == null ? null : arguments.getString("traceClip");
        pickerFolder = arguments == null ? null : arguments.getString("folder");
        start();
    }

    @Override
    public void onStart() {
        Bundle result = new Bundle();
        if ("profile-remux-only".equals(suite) || "profile-audio-transcode".equals(suite)
                || "profile-player".equals(suite)) {
            int code = RESULT_OK;
            try {
                if ("profile-remux-only".equals(suite)) {
                    if (runRemuxTest(result, copyAsset("video.mp4"), copyAsset("audio.m4a")) != 0) {
                        throw new AssertionError(result.getString("remux_video_audio"));
                    }
                } else if ("profile-audio-transcode".equals(suite)) {
                    Context context = getTargetContext();
                    // transcode checks the AAC track and decodes the entire output.
                    new ConversionRegression(context, result).transcode(SampleMedia.opusArgs(context, false), null);
                } else {
                    result.putString("media3_renderer", useGl ? "gles" : "cpu");
                    new Media3Regression(this, useGl).run(result);
                }
                result.putString("profile_workload", suite);
                result.putString("summary", "PASS");
            } catch (Exception | AssertionError | LinkageError error) {
                android.util.Log.e("Regression", suite + " failed", error);
                result.putString("summary", "FAIL");
                result.putString("profile_error", error.toString());
                code = RESULT_FAILED;
            }
            reportPeakMemory(result);
            finish(code, result);
            return;
        }
        if ("surface-cpu".equals(suite) || "saf-picker".equals(suite)) {
            try {
                if ("saf-picker".equals(suite)) new PickerRegression(this, pickerFolder).run(result);
                else SurfaceProbe.run(this, result);
                result.putString("summary", "PASS");
                finish(RESULT_OK, result);
            } catch (Exception | AssertionError error) {
                result.putString("summary", "FAIL " + error);
                finish(RESULT_FAILED, result);
            }
            return;
        }
        boolean control = "jni-sampling".equals(suite) || "jni-cancel".equals(suite)
                || "jni-commands".equals(suite);
        boolean jni = control || "jni-continuity".equals(suite) || "jni-soak".equals(suite) || "jni-quick".equals(suite);
        if (!benchmark && !"benchmark-long".equals(suite) && !jni) {
            result.putString("media3_renderer", useGl ? "gles" : "cpu");
        }
        if ("saf".equals(suite) || "playback-matrix".equals(suite) || jni || "playback-soak".equals(suite) || "playback-quick".equals(suite)) {
            try {
                if ("saf".equals(suite)) {
                    SafRegression.run(getTargetContext(), copyAsset("video.mp4"), result);
                } else if ("playback-matrix".equals(suite)) {
                    File manifest = copyAsset("manifest.json");
                    StringBuilder content = new StringBuilder();
                    try (BufferedReader input = new BufferedReader(new FileReader(manifest))) {
                        String line;
                        while ((line = input.readLine()) != null) content.append(line);
                    }
                    org.json.JSONArray clips = new org.json.JSONObject(content.toString()).getJSONArray("clips");
                    int errors = 0;
                    for (int i = 0; i < clips.length(); i++) {
                        org.json.JSONObject clip = clips.getJSONObject(i);
                        String id = clip.getString("id");
                        if (!id.matches("[0-9]+p[0-9]+(-[a-z0-9-]+)?")) throw new IOException("Invalid clip ID");
                        try {
                            new Media3Regression(this, useGl).playClip(result, id, copyAsset(id + ".mp4"),
                                    clip.getLong("duration_ms"));
                        } catch (AssertionError | Exception error) {
                            errors++;
                            result.putString("failed_" + id, error.toString());
                            android.util.Log.e("Regression", id, error);
                        }
                        result.putInt("media3_clips", i + 1);
                    }
                    if (errors > 0) throw new AssertionError(errors + " playback failures");
                } else if (jni) {
                    JniSoak workload = new JniSoak(this, copyAsset("video.mp4"), copyAsset("audio.m4a"));
                    if (control) {
                        workload.run(result, false, suite);
                    } else if ("jni-continuity".equals(suite)) {
                        for (int phase = 1; phase <= 2; phase++) {
                            Bundle counts = new Bundle();
                            markPhase(phase, "begin");
                            workload.run(counts, false);
                            markPhase(phase, "end");
                            for (String key : counts.keySet()) {
                                result.putInt("phase" + phase + "_" + key, counts.getInt(key));
                            }
                        }
                    } else {
                        workload.run(result, "jni-quick".equals(suite));
                    }
                } else {
                    File clip = null;
                    if (traceClip != null && !"sample".equals(traceClip)) {
                        if (!"playback-quick".equals(suite)
                                || !("720p30".equals(traceClip) || "720p30-rotate90".equals(traceClip))) {
                            throw new IOException("Invalid trace clip");
                        }
                        clip = copyAsset(traceClip + ".mp4");
                    }
                    new Media3Regression(this, useGl).soak(result, "playback-quick".equals(suite), clip);
                }
                reportPeakMemory(result);
                result.putString("summary", "PASS");
                finish(RESULT_OK, result);
            } catch (Exception | AssertionError | LinkageError error) {
                android.util.Log.e("Regression", suite + " failed", error);
                result.putString("summary", "FAIL " + error);
                finish(RESULT_FAILED, result);
            }
            return;
        }
        if (benchmark || "benchmark-long".equals(suite)) {
            try {
                File video = copyAsset("video.mp4");
                File audio = copyAsset("audio.m4a");
                File target = new File(getTargetContext().getCacheDir(), "bench.mp4");
                result.putString("version", FFmpeg.version());
                if ("benchmark-long".equals(suite)) {
                    measureLong(result, target);
                } else {
                    measure(result, "remux", new String[]{"-y", "-i", video.getPath(), "-i",
                        audio.getPath(), "-map", "0:v", "-map", "1:a", "-c", "copy",
                        "-movflags", "+faststart", target.getPath()});
                    measure(result, "aac", SampleMedia.opusArgs(getTargetContext(), false));
                }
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
            try {
                SafRegression.run(getTargetContext(), video, result);
            } catch (Exception | AssertionError | LinkageError error) {
                android.util.Log.e("Regression", "SAF failed", error);
                result.putString("saf", "FAIL " + error);
                failures++;
            }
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
            com.haoxiqiang.ffmpeg.media3.VideoBufferRegression.run(getTargetContext(), result, useGl);
            com.haoxiqiang.ffmpeg.media3.YuvRegression.run(this, result, useGl);
            new Media3Regression(this, useGl).run(result);
        } catch (Exception | AssertionError error) {
            android.util.Log.e("Media3Regression", "Playback regression failed", error);
            result.putString("media3", "FAIL " + error);
            failures++;
        }
        result.putString("summary", failures == 0 ? "PASS" : "FAIL");
        result.putInt("failures", failures);
        finish(failures == 0 ? RESULT_OK : RESULT_FAILED, result);
    }

    private void markPhase(int phase, String event) {
        Bundle status = new Bundle();
        status.putString("jni_phase", phase + ":" + event + ":" + android.os.Process.myPid()
                + ":" + SystemClock.elapsedRealtime());
        sendStatus(1, status);
    }

    private void measureLong(Bundle result, File target) throws IOException {
        File clip = new File(getTargetContext().getCacheDir(), "sync.mp4");
        try (InputStream source = getTargetContext().getResources().openRawResource(R.raw.sample_h264_aac);
             FileOutputStream stream = new FileOutputStream(clip)) {
            byte[] buffer = new byte[65536];
            int size;
            while ((size = source.read(buffer)) != -1) stream.write(buffer, 0, size);
        }
        measure(result, "remux60", new String[]{"-y", "-stream_loop", "2", "-i",
                clip.getPath(), "-c", "copy", "-movflags", "+faststart", target.getPath()});
        String[] audio = SampleMedia.opusArgs(getTargetContext(), false);
        java.util.List<String> args = new java.util.ArrayList<>(java.util.Arrays.asList(audio));
        args.addAll(args.indexOf("-i"), java.util.Arrays.asList("-stream_loop", "59"));
        measure(result, "aac60", args.toArray(new String[0]));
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
        result.putString(name + "_samples_ns", java.util.Arrays.toString(elapsed));
        result.putString(name + "_samples_cpu_ms", java.util.Arrays.toString(cpu));
        java.util.Arrays.sort(elapsed);
        java.util.Arrays.sort(cpu);
        result.putDouble(name + "_median_ms", elapsed[elapsed.length / 2] / 1e6);
        result.putLong(name + "_median_cpu_ms", cpu[cpu.length / 2]);
    }

    // High-water mark for this process up to the reporting point.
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

    int runLogCallbackTest(Bundle result) {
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

    int runRemuxTest(Bundle result, File video, File audio) {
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
    static void verifyFaststart(File output) throws IOException {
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

    static void verifyTracks(File output, boolean audio) throws IOException {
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
        try {
            long elapsed = JniSoak.cancelRunning(video, false);
            result.putString("command_cancel", "PASS cancelMs=" + elapsed);
            return 0;
        } catch (Exception | AssertionError error) {
            result.putString("command_cancel", "FAIL " + error);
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
