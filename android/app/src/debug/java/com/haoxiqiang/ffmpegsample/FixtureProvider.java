package com.haoxiqiang.ffmpegsample;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Same-process content URIs for exercising the SDK through a real ContentResolver. */
public final class FixtureProvider extends ContentProvider {
    public static final String AUTHORITY = "com.haoxiqiang.ffmpegsample.fixtures";
    private static final ConcurrentLinkedQueue<FutureTask<Void>> workers = new ConcurrentLinkedQueue<>();
    private static Stall stall;

    /** Keep the writer open after the reader consumes the probe. No EOF until close(). */
    public static final class Stall implements AutoCloseable {
        private final InputStream monitor;
        private final OutputStream writer;
        private final ParcelFileDescriptor reader;

        public Stall() throws IOException {
            ParcelFileDescriptor[] ends = ParcelFileDescriptor.createReliablePipe();
            reader = ends[0];
            monitor = new ParcelFileDescriptor.AutoCloseInputStream(reader);
            writer = new ParcelFileDescriptor.AutoCloseOutputStream(ends[1]);
            try {
                writer.write(new byte[16]);
                if (monitor.available() != 16) throw new IOException("Cannot monitor pipe");
                synchronized (Stall.class) {
                    if (stall != null) throw new IOException("Stall already armed");
                    stall = this;
                }
            } catch (IOException e) {
                close();
                throw e;
            }
        }

        private static synchronized ParcelFileDescriptor open() throws IOException {
            if (stall == null) throw new IOException("No stall armed");
            return ParcelFileDescriptor.dup(stall.reader.getFileDescriptor());
        }

        public void awaitRead() throws IOException, InterruptedException {
            long deadline = SystemClock.elapsedRealtime() + 5000;
            while (monitor.available() != 0) {
                if (SystemClock.elapsedRealtime() >= deadline) throw new IOException("Pipe not read");
                Thread.sleep(10);
            }
        }

        @Override public void close() throws IOException {
            synchronized (Stall.class) {
                if (stall == this) stall = null;
            }
            try {
                writer.close();
            } finally {
                monitor.close();
            }
        }
    }

    public static File directory(Context context) throws IOException {
        File dir = new File(context.getCacheDir().getCanonicalFile(), "saf-fixtures");
        if (!dir.equals(dir.getCanonicalFile()) || (!dir.mkdirs() && !dir.isDirectory())) {
            throw new IOException("Invalid fixture directory");
        }
        return dir;
    }

    /** Wait after closing the client descriptors, before reading pipe output or deleting fixtures. */
    public static void awaitPipes() throws IOException, InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        IOException failure = null;
        FutureTask<Void> task;
        while ((task = workers.peek()) != null) {
            try {
                task.get(deadline - System.nanoTime(), TimeUnit.NANOSECONDS);
            } catch (ExecutionException e) {
                if (failure == null) failure = new IOException("Fixture pipe failed", e.getCause());
                else failure.addSuppressed(e.getCause());
            } catch (TimeoutException e) {
                throw new IOException("Fixture pipe still open after 10 seconds", e);
            }
            workers.remove(task);
        }
        if (failure != null) throw failure;
    }

    @Override public boolean onCreate() { return true; }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        List<String> parts = uri.getPathSegments();
        if (!AUTHORITY.equals(uri.getAuthority()) || parts.isEmpty() || parts.size() > 2) {
            throw new FileNotFoundException("Invalid fixture URI");
        }
        String kind = parts.get(0);
        if ("denied".equals(kind)) throw new SecurityException("Fixture permission denied");
        boolean read = "r".equals(mode);
        int flags = ParcelFileDescriptor.parseMode(mode);
        try {
            if ("stall".equals(kind) && read) return Stall.open();
            if ("write-error".equals(kind) && !read) {
                ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createReliablePipe();
                try {
                    pipe[0].closeWithError("Fixture rejected write");
                } catch (IOException e) {
                    pipe[1].close();
                    throw e;
                }
                return pipe[1];
            }
            File file = null;
            if (parts.size() == 2) {
                String name = parts.get(1);
                if (!name.matches("[a-zA-Z0-9_-][a-zA-Z0-9_.-]*")) {
                    throw new FileNotFoundException("Invalid fixture filename");
                }
                file = new File(directory(getContext()), name);
                if (!file.equals(file.getCanonicalFile())) throw new FileNotFoundException("Fixture symlink");
            }
            if ("file".equals(kind) && file != null) return ParcelFileDescriptor.open(file, flags);
            if ("pipe".equals(kind) && file != null) return pipe(file, read, false);
            if ("short".equals(kind) && read) return pipe(file, true, true);
            throw new FileNotFoundException("Unsupported fixture URI or mode");
        } catch (IOException e) {
            throw (FileNotFoundException) new FileNotFoundException(uri.toString()).initCause(e);
        }
    }

    private static ParcelFileDescriptor pipe(File file, boolean read, boolean shortRead) throws IOException {
        ParcelFileDescriptor[] ends = ParcelFileDescriptor.createReliablePipe();
        ParcelFileDescriptor peer = ends[read ? 1 : 0];
        FutureTask<Void> worker = new FutureTask<>(() -> {
            try (ParcelFileDescriptor owned = peer) {
                if (read) {
                    try (OutputStream output = new ParcelFileDescriptor.AutoCloseOutputStream(owned)) {
                        try (InputStream input = file == null ? new ByteArrayInputStream(new byte[16])
                                : new FileInputStream(file)) {
                            copy(input, output, shortRead);
                        } catch (IOException e) {
                            owned.closeWithError("Fixture read failed");
                            throw e;
                        }
                    }
                } else {
                    try (InputStream input = new ParcelFileDescriptor.AutoCloseInputStream(owned)) {
                        try (OutputStream output = new FileOutputStream(file)) {
                            copy(input, output, false);
                        } catch (IOException e) {
                            owned.closeWithError("Fixture write failed");
                            throw e;
                        }
                    }
                }
            }
            return null;
        });
        new Thread(worker, "saf-fixture").start();
        workers.add(worker);
        return ends[read ? 0 : 1];
    }

    private static void copy(InputStream input, OutputStream output, boolean shortRead) throws IOException {
        byte[] buffer = new byte[8192];
        long remaining = shortRead ? 16 : Long.MAX_VALUE;
        while (remaining > 0) {
            int n = input.read(buffer, 0, (int) Math.min(remaining, buffer.length));
            if (n == -1) break;
            output.write(buffer, 0, n);
            remaining -= n;
        }
    }

    @Override public String getType(Uri uri) { return "application/octet-stream"; }
    @Override public Cursor query(Uri uri, String[] fields, String where, String[] args, String sort) {
        return null;
    }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String where, String[] args) {
        throw new UnsupportedOperationException();
    }
    @Override public int delete(Uri uri, String where, String[] args) {
        throw new UnsupportedOperationException();
    }
}
