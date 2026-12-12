package com.haoxiqiang.ffmpegsample;

import android.app.Instrumentation;
import android.content.Context;
import android.os.Bundle;

import com.haoxiqiang.ffmpeg.FFmpeg;

import java.io.File;
import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

public final class FFmpegRegressionInstrumentation extends Instrumentation {
    private static final int RESULT_OK = 0;
    private static final int RESULT_FAILED = 1;

    @Override
    public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    @Override
    public void onStart() {
        Bundle result = new Bundle();
        int failures = 0;

        failures += runVersionApiTest(result);
        failures += runCommandTest(result, "command_formats",
                new String[]{"-hide_banner", "-formats"},
                "Formats:");
        failures += runCommandTest(result, "command_version",
                new String[]{"-version"},
                "ffmpeg version");
        failures += runLogCallbackTest(result);
        failures += runSampleProbeTest(result);
        failures += runSampleTranscodeTest(result);
        failures += runCancellationTest(result);

        result.putString("summary", failures == 0 ? "PASS" : "FAIL");
        result.putInt("failures", failures);
        finish(failures == 0 ? RESULT_OK : RESULT_FAILED, result);
    }

    private int runVersionApiTest(Bundle result) {
        String version = FFmpeg.version();
        if (version == null || version.trim().isEmpty()) {
            result.putString("version_api", "FAIL empty version");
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

    private int runCancellationTest(Bundle result) {
        CountDownLatch progressSeen = new CountDownLatch(1);
        AtomicReference<FFmpeg.Result> commandResult = new AtomicReference<>();
        AtomicReference<Throwable> commandError = new AtomicReference<>();

        FFmpeg.setProgressCallback((key, value) -> {
            if ("progress".equals(key)) {
                progressSeen.countDown();
            }
        });

        Thread commandThread = new Thread(() -> {
            try {
                commandResult.set(FFmpeg.executeWithOutput(new String[]{
                        "-hide_banner",
                        "-progress", "pipe:1",
                        "-f", "lavfi",
                        "-re",
                        "-i", "anullsrc=r=8000:cl=mono",
                        "-t", "30",
                        "-f", "null",
                        "-"
                }));
            } catch (Throwable throwable) {
                commandError.set(throwable);
            }
        }, "ffmpeg-cancel-regression");

        long startedAt = System.currentTimeMillis();
        commandThread.start();

        try {
            if (!progressSeen.await(5, TimeUnit.SECONDS)) {
                FFmpeg.cancel();
                result.putString("command_cancel", "FAIL no progress callback before cancellation");
                return 1;
            }

            FFmpeg.cancel();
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
            FFmpeg.cancel();
            result.putString("command_cancel", "FAIL interrupted");
            return 1;
        } finally {
            FFmpeg.setProgressCallback(null);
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
