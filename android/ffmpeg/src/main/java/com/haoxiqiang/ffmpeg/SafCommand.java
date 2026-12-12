package com.haoxiqiang.ffmpeg;

import android.content.ContentResolver;
import android.content.Context;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.OperationCanceledException;
import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * One-shot synchronous command for a single content URI input and output.
 * Supply trusted CLI options and an explicit output format. Use a new output document:
 * a direct write can truncate it even if conversion fails. Run on a worker thread.
 */
public final class SafCommand {
    public enum Access { DIRECT, TEMPORARY }

    private final ContentResolver resolver;
    private final File cache;
    private final String[] args;
    private final int inputIndex;
    private final Uri input, output;
    private final Access inputAccess, outputAccess;
    private final CancellationSignal signal = new CancellationSignal();
    private FFmpeg.ProgressCallback progress;
    private FFmpeg.LogCallback log;
    private FFmpeg.Session session;
    private boolean submitted;

    public SafCommand(Context context, String[] args) {
        this(context, args, Access.DIRECT, Access.DIRECT);
    }

    public SafCommand(Context context, String[] arguments, Access inputAccess, Access outputAccess) {
        if (inputAccess == null || outputAccess == null || arguments == null || arguments.length < 5) {
            throw new IllegalArgumentException("Expected -i content://... -f format content://...");
        }
        this.inputAccess = inputAccess;
        this.outputAccess = outputAccess;
        args = arguments.clone();
        int index = -1;
        boolean format = false;
        for (int i = 0; i < args.length - 1; i++) {
            String option = args[i];
            if (option == null) throw new IllegalArgumentException("Null argument");
            if (option.equals("-i")) {
                if (index != -1) throw new IllegalArgumentException("Only one input is supported");
                index = i;
            }
            if (option.equals("-f") && index >= 0 && i + 2 < args.length) format = true;
            if (option.equals("-fd") || option.equals("-n")) {
                throw new IllegalArgumentException("Incompatible document option " + option);
            }
            if (outputAccess == Access.DIRECT && option.startsWith("-movflags")) {
                // A second pass reopens fd: without the provider descriptor and can silently
                // corrupt an otherwise successful MP4. Permit only known streaming flags.
                if (!option.equals("-movflags") || args[i + 1] == null || !args[i + 1].matches(
                        "\\+?(frag_keyframe|empty_moov|default_base_moof|omit_tfhd_offset)"
                        + "(\\+(frag_keyframe|empty_moov|default_base_moof|omit_tfhd_offset))*")) {
                    throw new IllegalArgumentException("Use TEMPORARY output for these movflags");
                }
            }
        }
        if (index < 0 || !format) throw new IllegalArgumentException("Expected one input and output -f");
        inputIndex = index;
        input = document(args[index + 1]);
        output = document(args[args.length - 1]);
        if (input.equals(output)) throw new IllegalArgumentException("Use a separate destination");
        resolver = context.getContentResolver();
        cache = context.getCacheDir();
    }

    private static Uri document(String value) {
        if (value == null) throw new IllegalArgumentException("Missing document URI");
        Uri uri = Uri.parse(value);
        if (!"content".equals(uri.getScheme()) || uri.getAuthority() == null) {
            throw new IllegalArgumentException("Expected a content URI");
        }
        return uri;
    }

    private void checkNew() {
        if (submitted) throw new IllegalStateException("Command already submitted");
    }

    public synchronized void setProgressCallback(FFmpeg.ProgressCallback callback) {
        checkNew();
        progress = callback;
    }

    public synchronized void setLogCallback(FFmpeg.LogCallback callback) {
        checkNew();
        log = callback;
    }

    public void cancel() {
        signal.cancel();
        synchronized (this) {
            if (session != null) session.cancel();
        }
    }

    public FFmpeg.Result execute() throws IOException {
        Object lock = FFmpeg.executionLock();
        synchronized (this) {
            checkNew();
            submitted = true;
        }
        // Opening a provider in write mode may truncate the document. Defer opening
        // until the previous CLI command has returned, including on queued cancellation.
        synchronized (lock) {
            try {
                signal.throwIfCanceled();
                return convert();
            } catch (OperationCanceledException error) {
                if (!signal.isCanceled()) throw error;
                return new FFmpeg.Result(FFmpeg.RESULT_CANCELLED, "");
            } finally {
                synchronized (this) {
                    session = null;
                    progress = null;
                    log = null;
                }
            }
        }
    }

    private FFmpeg.Result convert() throws IOException {
        try (Endpoint source = new Endpoint(inputAccess, input, true);
             Endpoint target = new Endpoint(outputAccess, output, false)) {
            List<String> command = new ArrayList<>();
            command.add("-y");
            List<String> options = Arrays.asList(args);
            command.addAll(options.subList(0, inputIndex));
            source.append(command);
            command.addAll(options.subList(inputIndex + 2, args.length - 1));
            target.append(command);
            FFmpeg.Session current = FFmpeg.createSession(command.toArray(new String[0]));
            synchronized (this) {
                signal.throwIfCanceled();
                current.setLogCallback(log);
                current.setProgressCallback(progress);
                session = current;
            }
            FFmpeg.Result result = current.execute();
            if (signal.isCanceled()) return new FFmpeg.Result(FFmpeg.RESULT_CANCELLED, result.output);
            if (result.exitCode == 0) {
                source.checkError();
                target.finish();
            }
            return result;
        }
    }

    private ParcelFileDescriptor open(Uri uri, boolean read) throws IOException {
        signal.throwIfCanceled();
        ParcelFileDescriptor fd = resolver.openFileDescriptor(uri, read ? "r" : "wt", signal);
        if (fd == null) throw new IOException("Provider returned no descriptor");
        try {
            if (fd.getFd() < 3) throw new IOException("Invalid document descriptor");
            if (!OsConstants.S_ISREG(Os.fstat(fd.getFileDescriptor()).st_mode)) {
                int error = FFmpeg.makeNonBlocking(fd.getFd());
                if (error != 0) throw new ErrnoException("fcntl", error);
            }
            return fd;
        } catch (ErrnoException | IOException error) {
            fd.close();
            throw new IOException("Cannot prepare document descriptor", error);
        }
    }

    private final class Endpoint implements AutoCloseable {
        private final boolean read;
        private final File temporary;
        private final ParcelFileDescriptor descriptor;

        Endpoint(Access access, Uri uri, boolean read) throws IOException {
            this.read = read;
            signal.throwIfCanceled();
            if (access == Access.DIRECT) {
                temporary = null;
                descriptor = open(uri, read);
            } else {
                descriptor = null;
                temporary = File.createTempFile("ffmpeg-saf-", ".tmp", cache);
                if (read) {
                    try (ParcelFileDescriptor source = open(uri, true);
                         ParcelFileDescriptor file = ParcelFileDescriptor.open(temporary,
                                 ParcelFileDescriptor.MODE_WRITE_ONLY)) {
                        copy(source, file);
                    } catch (IOException | RuntimeException error) {
                        close();
                        throw error;
                    }
                }
            }
        }

        void append(List<String> command) {
            if (descriptor != null) {
                command.add("-fd");
                command.add(Integer.toString(descriptor.getFd()));
            }
            if (read) command.add("-i");
            command.add(temporary == null ? "fd:" : temporary.getPath());
        }

        void checkError() throws IOException {
            if (descriptor != null) descriptor.checkError();
        }

        void finish() throws IOException {
            if (temporary == null) {
                checkError();
                return;
            }
            try (ParcelFileDescriptor file = ParcelFileDescriptor.open(temporary,
                    ParcelFileDescriptor.MODE_READ_ONLY);
                 ParcelFileDescriptor destination = open(output, false)) {
                copy(file, destination);
            }
        }

        @Override public void close() throws IOException {
            if (descriptor != null) descriptor.close();
            if (temporary != null && !temporary.delete() && temporary.exists()) {
                throw new IOException("Cannot remove staging file " + temporary);
            }
        }
    }

    private void copy(ParcelFileDescriptor from, ParcelFileDescriptor to) throws IOException {
        FileDescriptor source = from.getFileDescriptor();
        FileDescriptor target = to.getFileDescriptor();
        byte[] bytes = new byte[65536];
        int offset = 0, count = 0;
        while (true) {
            signal.throwIfCanceled();
            boolean reading = offset == count;
            try {
                if (reading) {
                    count = Os.read(source, bytes, 0, bytes.length);
                    offset = 0;
                    if (count == 0) break;
                } else {
                    offset += Os.write(target, bytes, offset, count - offset);
                }
            } catch (ErrnoException error) {
                if (error.errno != OsConstants.EAGAIN) throw new IOException(error);
                StructPollfd wait = new StructPollfd();
                wait.fd = reading ? source : target;
                wait.events = (short) (reading ? OsConstants.POLLIN : OsConstants.POLLOUT);
                try {
                    Os.poll(new StructPollfd[]{wait}, 100);
                } catch (ErrnoException failure) {
                    throw new IOException(failure);
                }
            }
        }
        from.checkError();
        to.checkError();
    }
}
