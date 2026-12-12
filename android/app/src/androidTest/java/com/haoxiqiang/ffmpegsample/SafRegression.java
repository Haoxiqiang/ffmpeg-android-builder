package com.haoxiqiang.ffmpegsample;

import android.annotation.TargetApi;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.FileUtils;
import android.provider.MediaStore;

import com.haoxiqiang.ffmpeg.FFmpeg;
import com.haoxiqiang.ffmpeg.SafCommand;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import static com.haoxiqiang.ffmpeg.SafCommand.Access.DIRECT;
import static com.haoxiqiang.ffmpeg.SafCommand.Access.TEMPORARY;
import static com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation.verifyFaststart;
import static com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation.verifyTracks;

/** Exercise the same media checks through seekable and streaming content URIs. */
final class SafRegression {
    private static final String ROOT = "content://" + FixtureProvider.AUTHORITY + "/";
    private static final String FRAGMENTED = "+frag_keyframe+empty_moov";

    static void run(Context context, File video, Bundle result) throws Exception {
        File directory = FixtureProvider.directory(context);
        File source = new File(directory, "source.mp4");
        File seekable = new File(directory, "seekable.mp4");
        File output = new File(directory, "output.mp4");
        String input = ROOT + "file/source.mp4";
        String target = ROOT + "file/output.mp4";
        String stream = ROOT + "pipe/seekable.mp4";
        Set<String> before = staging(context);
        try {
            try (FileInputStream in = new FileInputStream(video);
                 FileOutputStream out = new FileOutputStream(source)) {
                byte[] buffer = new byte[8192];
                int n;
                while ((n = in.read(buffer)) != -1) out.write(buffer, 0, n);
            }
            delete(output);
            delete(seekable);
            success(new SafCommand(context, args(input, target, null)), output);
            result.putInt("saf_checks", 1);

            // Front-load moov so a subsequent streaming reader need not seek.
            success(new SafCommand(context, args(input, stream, "+faststart"), DIRECT, TEMPORARY),
                    seekable);
            verifyFaststart(seekable);
            result.putInt("saf_checks", 2);
            delete(output);
            success(new SafCommand(context, args(stream, ROOT + "pipe/output.mp4", FRAGMENTED)),
                    output);
            result.putInt("saf_checks", 3);
            delete(output);
            success(new SafCommand(context, args(stream, target, null), TEMPORARY, DIRECT), output);
            result.putInt("saf_checks", 4);

            long originalSize = output.length();
            try {
                new SafCommand(context, args(input, target, "+faststart")).execute();
                throw new AssertionError("Direct faststart accepted");
            } catch (IllegalArgumentException expected) {
                check(output.length() == originalSize, "Rejected faststart truncated output");
            }
            result.putInt("saf_checks", 5);
            delete(output);
            try {
                new SafCommand(context, args(ROOT + "denied", target, null)).execute();
                throw new AssertionError("Missing provider denial");
            } catch (SecurityException expected) {
                // ContentResolver propagates the fixture's permission error.
            }
            result.putInt("saf_checks", 6);
            FFmpeg.Result truncated = new SafCommand(context,
                    args(ROOT + "short/source.mp4", target, null), DIRECT, TEMPORARY).execute();
            FixtureProvider.awaitPipes();
            check(truncated.exitCode != 0 && truncated.exitCode != FFmpeg.RESULT_CANCELLED,
                    "Truncated input reported success or cancellation");
            check(!output.exists(), "Staged failure published an output");
            result.putInt("saf_checks", 7);

            String broken = ROOT + "write-error";
            try {
                FFmpeg.Result write = new SafCommand(context, args(input, broken, FRAGMENTED)).execute();
                check(write.exitCode != 0 && write.exitCode != FFmpeg.RESULT_CANCELLED,
                        "Direct pipe write failure ignored");
            } catch (IOException expected) {
                // A reliable pipe may report the error when closed.
            }
            result.putInt("saf_checks", 8);
            try {
                new SafCommand(context, args(input, broken, null), DIRECT, TEMPORARY).execute();
                throw new AssertionError("Staged pipe write failure ignored");
            } catch (IOException expected) {
                // Publishing the successful conversion to the closed pipe must fail.
            }
            result.putInt("saf_checks", 9);
            SafCommand skipped = new SafCommand(context, args(input, target, null));
            skipped.cancel();
            check(skipped.execute().exitCode == FFmpeg.RESULT_CANCELLED && !output.exists(),
                    "Cancelled command opened the output");
            result.putInt("saf_checks", 10);
            cancelRunning(context, input, target);
            check(!output.exists(), "Cancelled staged output was published");
            result.putInt("saf_checks", 11);
            cancelStall(context, target, DIRECT);
            cancelStall(context, target, TEMPORARY);
            check(!output.exists(), "Stalled input published an output");
            result.putString("saf_stall", "PASS");
            success(new SafCommand(context, args(input, target, null)), output);
            result.putInt("saf_checks", 12);
            long bytes = source.length();
            try {
                new SafCommand(context, args(input, input, null)).execute();
                throw new AssertionError("Accepted the same document as input and output");
            } catch (IllegalArgumentException expected) {
                check(source.length() == bytes, "Rejected command truncated its input");
            }
            result.putInt("saf_checks", 13);
            if (Build.VERSION.SDK_INT >= 29) {
                result.putString("saf_media_store", "FAIL");
                mediaStore(context, video);
                result.putString("saf_media_store", "PASS");
            } else {
                result.putString("saf_media_store", "UNAVAILABLE_API_29");
            }
        } finally {
            try {
                FixtureProvider.awaitPipes();
            } finally {
                delete(source);
                delete(seekable);
                delete(output);
                check(staging(context).equals(before), "SAF temporary file leaked");
            }
        }
        result.putString("saf", "PASS");
    }

    @TargetApi(29)
    private static Uri pendingVideo(ContentResolver resolver, String name) throws IOException {
        ContentValues values = new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        values.put(MediaStore.MediaColumns.MIME_TYPE, "video/mp4");
        values.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),
                values);
        if (uri == null) throw new IOException("Cannot insert pending video " + name);
        return uri;
    }

    @TargetApi(29)
    private static void mediaStore(Context context, File video) throws IOException {
        ContentResolver resolver = context.getContentResolver();
        String prefix = "ffmpeg-saf-test-" + UUID.randomUUID();
        Uri input = pendingVideo(resolver, prefix + "-input.mp4");
        try {
            try (FileInputStream source = new FileInputStream(video);
                 OutputStream destination = resolver.openOutputStream(input, "wt")) {
                check(destination != null, "Missing MediaStore input stream");
                check(FileUtils.copy(source, destination) == video.length(), "Short MediaStore input");
            }
            Uri output = pendingVideo(resolver, prefix + "-output.mp4");
            try {
                FFmpeg.Result remux = new SafCommand(context,
                        args(input.toString(), output.toString(), null)).execute();
                check(remux.exitCode == 0, "MediaStore remux failed: " + remux.output);
                MediaExtractor extractor = new MediaExtractor();
                try {
                    extractor.setDataSource(context, output, null);
                    check(extractor.getTrackCount() == 1, "Unexpected MediaStore track count");
                    check("video/avc".equals(extractor.getTrackFormat(0).getString(MediaFormat.KEY_MIME)),
                            "Unexpected MediaStore video codec");
                    extractor.selectTrack(0);
                    check(extractor.readSampleData(ByteBuffer.allocate(4096), 0) > 0,
                            "Empty MediaStore video track");
                } finally {
                    extractor.release();
                }
            } finally {
                check(resolver.delete(output, null, null) == 1, "Cannot remove pending output");
            }
        } finally {
            check(resolver.delete(input, null, null) == 1, "Cannot remove pending input");
        }
    }

    private static void cancelStall(Context context, String target, SafCommand.Access input)
            throws Exception {
        SafCommand command = new SafCommand(context, args(ROOT + "stall", target, null),
                input, TEMPORARY);
        FutureTask<FFmpeg.Result> task = new FutureTask<>(command::execute);
        Thread worker = new Thread(task, "saf-stall");
        try (FixtureProvider.Stall stall = new FixtureProvider.Stall()) {
            worker.start();
            stall.awaitRead();
            check(!task.isDone(), input + " stalled input unexpectedly completed");
            command.cancel();
            // The command must return before the provider sends EOF.
            check(task.get(5, TimeUnit.SECONDS).exitCode == FFmpeg.RESULT_CANCELLED,
                    input + " stalled input did not report cancellation");
        } finally {
            command.cancel();
            worker.join(10000);
            check(!worker.isAlive(), input + " stalled command did not exit");
        }
    }

    private static void cancelRunning(Context context, String input, String target) throws Exception {
        SafCommand command = new SafCommand(context, new String[]{
                "-y", "-progress", "pipe:1", "-re", "-stream_loop", "30", "-i", input,
                "-c", "copy", "-f", "mp4", target
        }, DIRECT, TEMPORARY);
        CountDownLatch started = new CountDownLatch(1);
        command.setProgressCallback((key, value) -> {
            if ("progress".equals(key) && "continue".equals(value)) started.countDown();
        });
        FutureTask<FFmpeg.Result> task = new FutureTask<>(command::execute);
        Thread worker = new Thread(task, "saf-cancel");
        worker.start();
        try {
            check(started.await(5, TimeUnit.SECONDS) && !task.isDone(), "Missing SAF progress");
            SafCommand queued = new SafCommand(context, args(input, target, null));
            FutureTask<FFmpeg.Result> waiting = new FutureTask<>(queued::execute);
            Thread pending = new Thread(waiting, "saf-queued");
            pending.start();
            try {
                long deadline = android.os.SystemClock.elapsedRealtime() + 5000;
                while (pending.getState() != Thread.State.BLOCKED
                        && android.os.SystemClock.elapsedRealtime() < deadline) Thread.sleep(5);
                check(pending.getState() == Thread.State.BLOCKED, "Second SAF command did not wait");
                queued.cancel();
                command.cancel();
                command.cancel();
                check(task.get(10, TimeUnit.SECONDS).exitCode == FFmpeg.RESULT_CANCELLED,
                        "Running SAF command did not report cancellation");
                check(waiting.get(5, TimeUnit.SECONDS).exitCode == FFmpeg.RESULT_CANCELLED,
                        "Queued SAF command was not cancelled");
            } finally {
                queued.cancel();
                command.cancel();
                pending.join(10000);
            }
        } finally {
            command.cancel();
            worker.join(10000);
            check(!worker.isAlive(), "SAF command did not exit");
        }
    }

    private static String[] args(String input, String output, String flags) {
        ArrayList<String> args = new ArrayList<>(Arrays.asList("-y", "-i", input, "-c", "copy"));
        if (flags != null) Collections.addAll(args, "-movflags", flags);
        Collections.addAll(args, "-f", "mp4", output);
        return args.toArray(new String[0]);
    }

    private static void success(SafCommand command, File file) throws Exception {
        FFmpeg.Result result = command.execute();
        FixtureProvider.awaitPipes();
        check(result.exitCode == 0, "SAF remux failed: " + result.exitCode + " " + result.output);
        verifyTracks(file, false);
    }

    private static Set<String> staging(Context context) throws IOException {
        String[] names = context.getCacheDir().list((dir, name) -> name.startsWith("ffmpeg-saf-"));
        if (names == null) throw new IOException("Cannot inspect SAF staging");
        return new HashSet<>(Arrays.asList(names));
    }

    private static void delete(File file) throws IOException {
        if (file.exists() && !file.delete()) throw new IOException("Cannot delete " + file);
    }

    private static void check(boolean success, String reason) {
        if (!success) throw new AssertionError(reason);
    }
}
