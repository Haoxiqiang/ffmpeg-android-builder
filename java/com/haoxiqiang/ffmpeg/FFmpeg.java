package com.haoxiqiang.ffmpeg;

public final class FFmpeg {
    public static final int RESULT_INVALID_ARGUMENT = -22;
    public static final int RESULT_OUT_OF_MEMORY = -12;
    public static final int RESULT_CANCELLED = -125;

    // The FFmpeg CLI owns process-wide state. Only one invocation may use it.
    private static final Object EXECUTION = new Object();
    private static final Object STATE = new Object();
    private static final ThreadLocal<Boolean> IN_CALLBACK = new ThreadLocal<>();
    private static Session running;
    private static volatile LogCallback defaultLog;
    private static volatile ProgressCallback defaultProgress;

    static {
        System.loadLibrary("ffmpeg");
    }

    private FFmpeg() {
    }

    public static native String version();

    public static int execute(String[] args) {
        return new Session(args, true).run(false).exitCode;
    }

    public static void setLogCallback(LogCallback callback) {
        defaultLog = callback;
    }

    public static void setProgressCallback(ProgressCallback callback) {
        defaultProgress = callback;
    }

    /** Cancels the current command. Prefer Session.cancel() for scoped cancellation. */
    public static void cancel() {
        synchronized (STATE) {
            if (running != null) {
                running.cancel();
            }
        }
    }

    public static Result executeWithOutput(String[] args) {
        return new Session(args, true).execute();
    }

    public static Session createSession(String[] args) {
        return new Session(args, false);
    }

    static native int makeNonBlocking(int fd);

    static Object executionLock() {
        if (Boolean.TRUE.equals(IN_CALLBACK.get())) {
            throw new IllegalStateException("Cannot execute FFmpeg inside a callback");
        }
        return EXECUTION;
    }

    private static native void prepareCommand();
    private static native void cancelCommand();
    private static native void registerLogCallback(LogCallback callback);
    private static native void registerProgressCallback(ProgressCallback callback);
    private static native int executeCommand(String[] args);
    private static native String[] executeForResult(String[] args);

    /** One-shot synchronous command. Callbacks can run on native worker threads. */
    public static final class Session {
        private final String[] args;
        private final boolean legacy;
        private LogCallback log;
        private ProgressCallback progress;
        private boolean started;
        private boolean cancelled;

        private Session(String[] args, boolean legacy) {
            this.args = args == null ? null : args.clone();
            this.legacy = legacy;
        }

        private void checkNew() {
            if (started) {
                throw new IllegalStateException("Session already submitted");
            }
        }

        public void setLogCallback(LogCallback callback) {
            synchronized (STATE) {
                checkNew();
                log = callback;
            }
        }

        public void setProgressCallback(ProgressCallback callback) {
            synchronized (STATE) {
                checkNew();
                progress = callback;
            }
        }

        /** Also works before execution or while waiting for a previous command. */
        public void cancel() {
            synchronized (STATE) {
                if (!cancelled && running == this) {
                    cancelCommand();
                }
                cancelled = true;
            }
        }

        public Result execute() {
            return run(true);
        }

        private void onLog(int level, String message) {
            LogCallback callback = legacy ? defaultLog : log;
            if (callback != null) {
                IN_CALLBACK.set(true);
                try {
                    callback.onLog(level, message);
                } finally {
                    IN_CALLBACK.remove();
                }
            }
        }

        private void onProgress(String key, String value) {
            ProgressCallback callback = legacy ? defaultProgress : progress;
            if (callback != null) {
                IN_CALLBACK.set(true);
                try {
                    callback.onProgress(key, value);
                } finally {
                    IN_CALLBACK.remove();
                }
            }
        }

        private Result run(boolean capture) {
            Object lock = executionLock();
            synchronized (STATE) {
                checkNew();
                started = true;
            }
            synchronized (lock) {
                try {
                    synchronized (STATE) {
                        if (cancelled) {
                            return new Result(RESULT_CANCELLED, "");
                        }
                        prepareCommand();
                        running = this;
                    }
                    if (legacy || log != null) {
                        registerLogCallback(this::onLog);
                    }
                    if (capture && (legacy || progress != null)) {
                        registerProgressCallback(this::onProgress);
                    }
                    if (!capture) {
                        return new Result(executeCommand(args), "");
                    }
                    String[] result = executeForResult(args);
                    if (result == null || result.length < 2) {
                        return new Result(RESULT_OUT_OF_MEMORY, "");
                    }
                    return new Result(Integer.parseInt(result[0]), result[1]);
                } finally {
                    synchronized (STATE) {
                        running = null;
                        log = null;
                        progress = null;
                    }
                    registerLogCallback(null);
                    registerProgressCallback(null);
                }
            }
        }
    }

    public interface LogCallback {
        void onLog(int level, String message);
    }

    public interface ProgressCallback {
        void onProgress(String key, String value);
    }

    public static final class Result {
        public final int exitCode;
        /** UTF-8 text, limited to the first 1 MiB of combined logs and output. */
        public final String output;

        Result(int exitCode, String output) {
            this.exitCode = exitCode;
            this.output = output == null ? "" : output;
        }
    }
}
