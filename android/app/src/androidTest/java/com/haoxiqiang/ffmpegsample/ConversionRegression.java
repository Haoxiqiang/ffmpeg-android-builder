package com.haoxiqiang.ffmpegsample;

import android.content.Context;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMetadataRetriever;
import android.os.Bundle;
import android.os.SystemClock;

import com.haoxiqiang.ffmpeg.FFmpeg;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

/** Exercise the same local conversions on every profile, including cloak-remux-min. */
final class ConversionRegression {
    interface Asset { File copy(String name) throws IOException; }

    private final Context context;
    private final Bundle result;

    ConversionRegression(Context context, Bundle result) {
        this.context = context;
        this.result = result;
    }

    private File file(String name) {
        return new File(context.getCacheDir(), name);
    }

    void run(File video, Asset asset) throws Exception {
        // Fail after opening the progress output. The next session must still
        // be able to open its own progress pipe and complete the conversion.
        FFmpeg.Result failed = FFmpeg.executeWithOutput(new String[]{
                "-loglevel", "error", "-progress", "pipe:1", "-i",
                file("missing-directory/input.webm").getPath(), file("unused.m4a").getPath()});
        check(failed.exitCode != 0 && failed.output.contains("input.webm"), "missing input");
        transcode(SampleMedia.opusArgs(context, false), null);
        result.putString("retry_after_failure", "PASS");
        File mp4 = transcode(SampleMedia.opusArgs(context, true), "video/avc");
        List<ByteBuffer> original = packets(video, "video/avc");
        check(original.size() == 10 && original.equals(packets(mp4, "video/avc")), "H.264 copy");
        File extracted = execute("-y", "-i", mp4.getPath(), "-map", "0:a:0", "-c:a", "copy",
                file("extracted.m4a").getPath());
        check(packets(mp4, "audio/mp4a-latm").equals(packets(extracted, "audio/mp4a-latm")),
                "AAC extraction");
        for (String name : new String[]{"tone.mp3", "tone.ac3", "tone.eac3"}) {
            transcode(SampleMedia.aacArgs(asset.copy(name), file(name + ".m4a"), false), null);
        }
        File hevc = asset.copy("hevc.mkv");
        File copied = transcode(SampleMedia.aacArgs(hevc, file("hevc.mp4"), true), "video/hevc");
        check(packets(hevc, "video/hevc").equals(packets(copied, "video/hevc")), "HEVC copy");

        File segment = asset.copy("clip0.ts");
        asset.copy("clip1.ts");
        for (File input : new File[]{segment, asset.copy("clip.m3u8")}) {
            File output = execute("-y", "-i", input.getPath(), "-c", "copy",
                    file(input.getName() + ".mp4").getPath());
            int seconds = input.equals(segment) ? 1 : 2;
            check(packets(output, "video/avc").size() == seconds * 10, "TS frame count");
            check(packets(output, "audio/mp4a-latm").size() >= seconds * 40, "TS audio");
        }

        File trimmed = execute("-y", "-i", video.getPath(), "-c", "copy", "-bsf:v",
                "trim=start_type=pkt_index:start=0:end_type=pkt_index:end=5",
                file("trim.mp4").getPath());
        check(original.subList(0, 5).equals(packets(trimmed, "video/avc")), "trim packet range");
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(trimmed.getPath());
            check(retriever.getFrameAtTime(400000, MediaMetadataRetriever.OPTION_CLOSEST) != null,
                    "trim decode");
            File rotated = asset.copy("rotated.mp4");
            retriever.setDataSource(rotated.getPath());
            String rotation = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION);
            check("90".equals(rotation) || "270".equals(rotation), "missing input rotation");
            File upright = execute("-y", "-i", rotated.getPath(), "-c", "copy",
                    "-bsf:v", "side_data=remove=displaymatrix", file("upright.mp4").getPath());
            retriever.setDataSource(upright.getPath());
            check("0".equals(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION))
                    && original.equals(packets(upright, "video/avc")), "display matrix removal");
        } finally {
            retriever.release();
        }
    }

    private File transcode(String[] args, String videoMime) throws IOException {
        AtomicInteger progress = new AtomicInteger();
        FFmpeg.Session session = FFmpeg.createSession(args);
        session.setProgressCallback((key, value) -> {
            if ("progress".equals(key) && "end".equals(value)) progress.incrementAndGet();
        });
        long started = SystemClock.elapsedRealtime();
        FFmpeg.Result run = session.execute();
        File output = new File(args[args.length - 1]);
        result.putLong(output.getName() + "_ms", SystemClock.elapsedRealtime() - started);
        check(run.exitCode == 0 && progress.get() == 1, Arrays.toString(args) + " " + run.output);
        verifyAudio(output, videoMime);
        // Force a full AAC decode. The minimum build has no null muxer or PCM encoder.
        File decoded = execute("-y", "-xerror", "-progress", "pipe:1", "-i", output.getPath(), "-map", "0:a:0",
                "-c:a", "aac", file("decoded.m4a").getPath());
        verifyAudio(decoded, null);
        check(progress.get() == 1, "progress callback leaked");
        return output;
    }

    private static void verifyAudio(File file, String videoMime) throws IOException {
        MediaExtractor reader = new MediaExtractor();
        try {
            reader.setDataSource(file.getPath());
            check(reader.getTrackCount() == (videoMime == null ? 1 : 2), file + " track count");
            if (videoMime != null) {
                check(videoMime.equals(reader.getTrackFormat(0).getString(MediaFormat.KEY_MIME)),
                        file + " video codec");
            }
            MediaFormat audio = reader.getTrackFormat(reader.getTrackCount() - 1);
            check("audio/mp4a-latm".equals(audio.getString(MediaFormat.KEY_MIME))
                    && audio.getInteger(MediaFormat.KEY_SAMPLE_RATE) == 44100
                    && audio.getInteger(MediaFormat.KEY_CHANNEL_COUNT) == 2
                    && Math.abs(audio.getLong(MediaFormat.KEY_DURATION) - 1000000L) < 150000L,
                    file + " " + audio);
        } finally {
            reader.release();
        }
    }

    // Compare compressed access units, independent of container headers and timestamps.
    private static List<ByteBuffer> packets(File file, String mime) throws IOException {
        MediaExtractor reader = new MediaExtractor();
        try {
            reader.setDataSource(file.getPath());
            for (int i = 0; i < reader.getTrackCount(); i++) {
                if (mime.equals(reader.getTrackFormat(i).getString(MediaFormat.KEY_MIME))) {
                    reader.selectTrack(i);
                    break;
                }
            }
            List<ByteBuffer> samples = new ArrayList<>();
            do {
                ByteBuffer data = ByteBuffer.allocate(4096);
                int size = reader.readSampleData(data, 0);
                check(size > 0, file + " invalid " + mime + " sample");
                data.position(0);
                data.limit(size);
                samples.add(data);
            } while (reader.advance());
            return samples;
        } finally {
            reader.release();
        }
    }

    private static File execute(String... args) {
        FFmpeg.Result run = FFmpeg.executeWithOutput(args);
        check(run.exitCode == 0, Arrays.toString(args) + " " + run.output);
        return new File(args[args.length - 1]);
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
