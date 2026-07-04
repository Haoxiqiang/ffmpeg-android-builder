package com.haoxiqiang.ffmpeg;

public final class FFmpeg {
    public static final int RESULT_INVALID_ARGUMENT = -22;
    public static final int RESULT_OUT_OF_MEMORY = -12;

    static {
        System.loadLibrary("ffmpeg");
        try {
            System.loadLibrary("ffmpeg_jni");
        } catch (UnsatisfiedLinkError error) {
            // Cloak profiles merge the JNI bridge into libffmpeg.so.
            String message = error.getMessage();
            String lowerMessage = message == null ? "" : message.toLowerCase();
            if (!lowerMessage.contains("ffmpeg_jni") ||
                    (!lowerMessage.contains("not found") && !lowerMessage.contains("couldn't find"))) {
                throw error;
            }
        }
    }

    private FFmpeg() {
    }

    public static native String version();

    public static native int execute(String[] args);

    public static native void setLogCallback(LogCallback callback);

    public static native void setProgressCallback(ProgressCallback callback);

    public static native void cancel();

    public static Result executeWithOutput(String[] args) {
        String[] result = executeForResult(args);
        if (result == null || result.length < 2) {
            return new Result(RESULT_OUT_OF_MEMORY, "");
        }
        return new Result(Integer.parseInt(result[0]), result[1]);
    }

    private static native String[] executeForResult(String[] args);

    public interface LogCallback {
        void onLog(int level, String message);
    }

    public interface ProgressCallback {
        void onProgress(String key, String value);
    }

    public static final class Result {
        public final int exitCode;
        public final String output;

        private Result(int exitCode, String output) {
            this.exitCode = exitCode;
            this.output = output == null ? "" : output;
        }
    }
}
