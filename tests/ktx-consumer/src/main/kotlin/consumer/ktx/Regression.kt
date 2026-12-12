package consumer.ktx

import android.app.Instrumentation
import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import com.haoxiqiang.ffmpeg.FFmpeg
import com.haoxiqiang.ffmpeg.SafCommand
import com.haoxiqiang.ffmpeg.SafCommand.Access
import com.haoxiqiang.ffmpeg.ktx.CommandEvent
import com.haoxiqiang.ffmpeg.ktx.await
import com.haoxiqiang.ffmpeg.ktx.events
import java.io.File
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout

class Regression : Instrumentation() {
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        start()
    }

    override fun onStart() {
        val result = Bundle()
        try {
            runBlocking { withTimeout(60000) { exercise() } }
            result.putString("summary", "PASS")
            finish(0, result)
        } catch (error: Throwable) {
            android.util.Log.e("KtxRegression", "Failed", error)
            result.putString("summary", "FAIL $error")
            finish(1, result)
        }
    }

    private suspend fun exercise() = coroutineScope {
        check(JavaSession.version().await().exitCode == 0)
        val failed = FFmpeg.createSession(arrayOf("-invalid_ktx_option")).events()
        val events = failed.toList()
        check(events.any { it is CommandEvent.Log && it.message.contains("invalid_ktx_option") })
        check((events.last() as CommandEvent.Completed).result.exitCode != 0)
        check(runCatching { failed.toList() }.exceptionOrNull() is IllegalStateException)

        val file = File(targetContext.cacheDir, "input.mp4")
        targetContext.assets.open("video.mp4").use { input ->
            file.outputStream().use { input.copyTo(it) }
        }
        val out = File(targetContext.cacheDir, "output.mp4")
        val streaming = arrayOf("-y", "-progress", "pipe:1", "-re", "-stream_loop", "30",
            "-i", file.path, "-c", "copy", out.path)
        val active = FFmpeg.createSession(streaming)
        val started = CompletableDeferred<Unit>()
        active.setProgressCallback { key, value ->
            if (key == "progress" && value == "continue") started.complete(Unit)
        }
        val running = launch { active.await() }
        started.await()
        val queued = launch(start = CoroutineStart.UNDISPATCHED) { JavaSession.version().await() }
        queued.cancel()
        check(running.isActive)
        withTimeout(5000) {
            running.cancelAndJoin()
            queued.join()
        }
        check(queued.isCancelled && running.isCancelled)
        withTimeout(5000) {
            FFmpeg.createSession(streaming).events().first {
                it is CommandEvent.Progress && it.value == "continue"
            }
        }
        check(JavaSession.version().await().exitCode == 0)
        check(out.delete())

        fun document(loop: Boolean): SafCommand {
            val args = mutableListOf("-progress", "pipe:1")
            if (loop) args += listOf("-re", "-stream_loop", "30")
            args += listOf("-i", "content://consumer.ktx.files/input.mp4", "-c", "copy",
                "-f", "mp4", "content://consumer.ktx.files/output.mp4")
            return SafCommand(targetContext, args.toTypedArray(), Access.DIRECT, Access.TEMPORARY)
        }
        withTimeout(5000) {
            document(true).events().first { it is CommandEvent.Progress && it.value == "continue" }
        }
        check(!out.exists())
        check(targetContext.cacheDir.list()!!.none { it.startsWith("ffmpeg-saf-") })
        check(document(false).await().exitCode == 0 && out.length() > 0)
        val complete = document(false).events().toList()
        check(complete.any { it is CommandEvent.Progress })
        check((complete.last() as CommandEvent.Completed).result.exitCode == 0)
    }
}

class Documents : ContentProvider() {
    override fun onCreate() = true
    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val name = if (mode == "r") "input.mp4" else "output.mp4"
        require(uri.path == "/$name")
        return ParcelFileDescriptor.open(File(context!!.cacheDir, name), ParcelFileDescriptor.parseMode(mode))
    }
    override fun getType(uri: Uri) = "video/mp4"
    override fun query(uri: Uri, fields: Array<String>?, where: String?, args: Array<String>?,
                       sort: String?): Cursor? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun update(uri: Uri, values: ContentValues?, where: String?, args: Array<String>?) = 0
    override fun delete(uri: Uri, where: String?, args: Array<String>?) = 0
}
