package com.haoxiqiang.ffmpegsample;

import android.content.Context;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;

final class SampleMedia {
    private static final int SAMPLE_RATE = 8000;
    private static final int DURATION_SECONDS = 1;

    private SampleMedia() {
    }

    static File inputWav(Context context) {
        return new File(context.getFilesDir(), "ffmpeg-sample-input.wav");
    }

    static File outputWav(Context context) {
        return new File(context.getCacheDir(), "ffmpeg-sample-output.wav");
    }

    static File ensureInputWav(Context context) throws IOException {
        File input = inputWav(context);
        if (input.isFile() && input.length() > 44) {
            return input;
        }

        File parent = input.getParentFile();
        if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
            throw new IOException("Unable to create directory: " + parent);
        }

        writeToneWav(input);
        return input;
    }

    static String[] opusArgs(Context context, boolean video) throws IOException {
        File input = new File(context.getCacheDir(), video ? "opus.mkv" : "tone.webm");
        try (InputStream asset = context.getAssets().open(input.getName());
             FileOutputStream file = new FileOutputStream(input)) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = asset.read(buffer)) != -1) file.write(buffer, 0, count);
        }
        return aacArgs(input, new File(context.getCacheDir(), video ? "opus.mp4" : "tone.m4a"), video);
    }

    static String[] aacArgs(File input, File output, boolean video) {
        ArrayList<String> args = new ArrayList<>();
        Collections.addAll(args, "-y", "-xerror", "-progress", "pipe:1", "-i", input.getPath());
        if (video) Collections.addAll(args, "-map", "0:v:0", "-c:v", "copy");
        Collections.addAll(args, "-map", "0:a:0", "-c:a", "aac",
                "-b:a", "128k", "-ar", "44100", "-ac", "2", output.getPath());
        return args.toArray(new String[0]);
    }

    static String probeCommand(Context context) throws IOException {
        return joinCommand(probeArgs(context));
    }

    static String transcodeCommand(Context context) throws IOException {
        return joinCommand(transcodeArgs(context));
    }

    static String[] probeArgs(Context context) throws IOException {
        File input = ensureInputWav(context);
        return new String[]{"-hide_banner", "-i", input.getAbsolutePath(), "-f", "null", "-"};
    }

    static String[] transcodeArgs(Context context) throws IOException {
        File input = ensureInputWav(context);
        File output = outputWav(context);
        if (output.isFile() && !output.delete()) {
            throw new IOException("Unable to replace output file: " + output);
        }
        return new String[]{"-y", "-hide_banner", "-progress", "pipe:1", "-i", input.getAbsolutePath(),
                "-af", "volume=0.5", "-c:a", "pcm_s16le", output.getAbsolutePath()};
    }

    private static void writeToneWav(File file) throws IOException {
        int sampleCount = SAMPLE_RATE * DURATION_SECONDS;
        int dataSize = sampleCount * 2;
        int byteRate = SAMPLE_RATE * 2;

        try (FileOutputStream outputStream = new FileOutputStream(file)) {
            writeAscii(outputStream, "RIFF");
            writeIntLe(outputStream, 36 + dataSize);
            writeAscii(outputStream, "WAVE");
            writeAscii(outputStream, "fmt ");
            writeIntLe(outputStream, 16);
            writeShortLe(outputStream, 1);
            writeShortLe(outputStream, 1);
            writeIntLe(outputStream, SAMPLE_RATE);
            writeIntLe(outputStream, byteRate);
            writeShortLe(outputStream, 2);
            writeShortLe(outputStream, 16);
            writeAscii(outputStream, "data");
            writeIntLe(outputStream, dataSize);

            for (int index = 0; index < sampleCount; index++) {
                double phase = 2.0 * Math.PI * 440.0 * index / SAMPLE_RATE;
                short sample = (short) (Math.sin(phase) * 12000.0);
                writeShortLe(outputStream, sample);
            }
        }
    }

    private static String shellQuote(String value) {
        return "'" + value.replace("'", "'\\''") + "'";
    }

    static String joinCommand(String[] args) {
        StringBuilder command = new StringBuilder();
        for (String arg : args) {
            if (command.length() > 0) {
                command.append(' ');
            }
            command.append(shellQuote(arg));
        }
        return command.toString();
    }

    private static void writeAscii(FileOutputStream outputStream, String value) throws IOException {
        outputStream.write(value.getBytes("US-ASCII"));
    }

    private static void writeIntLe(FileOutputStream outputStream, int value) throws IOException {
        outputStream.write(value & 0xff);
        outputStream.write((value >> 8) & 0xff);
        outputStream.write((value >> 16) & 0xff);
        outputStream.write((value >> 24) & 0xff);
    }

    private static void writeShortLe(FileOutputStream outputStream, int value) throws IOException {
        outputStream.write(value & 0xff);
        outputStream.write((value >> 8) & 0xff);
    }
}
