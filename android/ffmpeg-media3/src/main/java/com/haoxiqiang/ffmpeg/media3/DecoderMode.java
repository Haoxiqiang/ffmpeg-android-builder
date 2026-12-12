package com.haoxiqiang.ffmpeg.media3;

/** Selection order for supported tracks. Preferences do not retry playback after a decoder error. */
public enum DecoderMode {
    SYSTEM_ONLY,
    PREFER_SYSTEM,
    PREFER_FFMPEG,
    FFMPEG_ONLY
}
