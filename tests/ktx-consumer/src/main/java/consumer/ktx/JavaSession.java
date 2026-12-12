package consumer.ktx;

import com.haoxiqiang.ffmpeg.FFmpeg;

final class JavaSession {
    static FFmpeg.Session version() {
        return FFmpeg.createSession(new String[]{"-version"});
    }
}
