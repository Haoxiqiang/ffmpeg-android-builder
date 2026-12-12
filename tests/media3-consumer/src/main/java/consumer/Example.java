package consumer;

import android.content.Context;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.ExoPlayer;
import com.haoxiqiang.ffmpeg.FFmpeg;
import com.haoxiqiang.ffmpeg.media3.DecoderMode;
import com.haoxiqiang.ffmpeg.media3.FfmpegRenderersFactory;

@UnstableApi
final class Example {
    static ExoPlayer create(Context context) {
        android.util.Log.d("Media3", FFmpeg.version());
        return new ExoPlayer.Builder(context)
                .setRenderersFactory(new FfmpegRenderersFactory(context)
                        .setDecoderMode(DecoderMode.FFMPEG_ONLY))
                .build();
    }
}
