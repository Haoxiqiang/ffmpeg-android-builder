package com.haoxiqiang.ffmpeg.ktx

import com.haoxiqiang.ffmpeg.FFmpeg
import com.haoxiqiang.ffmpeg.SafCommand
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/** A nonzero CLI exit still produces [Completed]. Exceptions fail the flow. */
public sealed class CommandEvent {
    public data class Log(val level: Int, val message: String) : CommandEvent()
    public data class Progress(val key: String, val value: String) : CommandEvent()
    public data class Completed(val result: FFmpeg.Result) : CommandEvent()
}

/**
 * Execute this one-shot session on IO, preserving its callbacks. Cancelling the
 * coroutine requests cancellation of this session and waits for native cleanup.
 */
public suspend fun FFmpeg.Session.await(): FFmpeg.Result = executeOnIo(::cancel, ::execute)

/** Like [FFmpeg.Session.await], including the provider and temporary-file cleanup. */
public suspend fun SafCommand.await(): FFmpeg.Result = executeOnIo(::cancel, ::execute)

private suspend fun executeOnIo(
    cancelCommand: () -> Unit,
    execute: () -> FFmpeg.Result
): FFmpeg.Result = withContext(Dispatchers.IO) {
    suspendCancellableCoroutine { continuation ->
        continuation.invokeOnCancellation { cancelCommand() }
        // Stay in the IO child until execute returns, even if cancellation arrived
        // while waiting for the Java execution lock or inside a native call.
        if (continuation.isActive) continuation.resumeWith(runCatching { execute() })
    }
}

/**
 * Cold, single-collector flow. Collection takes ownership of both callbacks
 * and runs this session once. Use a fresh session for another collection.
 * Slow collectors keep the 64 newest pending log and progress events. The
 * terminal result is sent separately after draining the retained callbacks.
 * Cancelling collection cancels the command and waits for cleanup.
 */
public fun FFmpeg.Session.events(): Flow<CommandEvent> = commandEvents(::cancel) { log, progress ->
    setLogCallback(log)
    setProgressCallback(progress)
    execute()
}

/** Same one-shot collection, cancellation and overflow rules as [FFmpeg.Session.events]. */
public fun SafCommand.events(): Flow<CommandEvent> = commandEvents(::cancel) { log, progress ->
    setLogCallback(log)
    setProgressCallback(progress)
    execute()
}

private fun commandEvents(
    cancelCommand: () -> Unit,
    execute: (FFmpeg.LogCallback, FFmpeg.ProgressCallback) -> FFmpeg.Result
): Flow<CommandEvent> {
    val collected = AtomicBoolean()
    return channelFlow {
        check(collected.compareAndSet(false, true)) { "Command flow already collected" }
        val pending = Channel<CommandEvent>(64, BufferOverflow.DROP_OLDEST)
        // Never run a collector (even an unconfined one) on a native callback thread.
        val delivery = launch(Dispatchers.Default) {
            for (event in pending) send(event)
        }
        val result = try {
            executeOnIo(cancelCommand) {
                execute(
                    FFmpeg.LogCallback { level, message ->
                        pending.trySend(CommandEvent.Log(level, message))
                    },
                    FFmpeg.ProgressCallback { key, value ->
                        pending.trySend(CommandEvent.Progress(key, value))
                    }
                )
            }
        } finally {
            pending.close()
        }
        delivery.join()
        send(CommandEvent.Completed(result))
    }.buffer(0)
}
