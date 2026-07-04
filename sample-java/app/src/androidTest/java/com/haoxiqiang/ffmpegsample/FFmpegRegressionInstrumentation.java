package com.haoxiqiang.ffmpegsample;

import android.app.Instrumentation;
import android.os.Bundle;

import com.haoxiqiang.ffmpeg.FFmpeg;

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

    private String snippet(String value) {
        String compact = value.replace('\n', ' ').replace('\r', ' ').trim();
        if (compact.length() <= 240) {
            return compact;
        }
        return compact.substring(0, 240);
    }
}
