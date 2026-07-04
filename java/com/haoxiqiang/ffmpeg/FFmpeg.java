package com.haoxiqiang.ffmpeg;

public final class FFmpeg {
    public static final int RESULT_UNSUPPORTED = -38;

    static {
        System.loadLibrary("ffmpeg");
        System.loadLibrary("ffmpeg_jni");
    }

    private FFmpeg() {
    }

    public static native String version();

    public static native int execute(String[] args);
}
