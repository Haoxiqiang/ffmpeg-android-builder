# FFmpeg Kotlin extensions

Publish the optional Android library from the repository root. It depends on
the matching core AAR and kotlinx-coroutines-core. It adds no native libraries.

```bash
./android/gradlew -p android -PffmpegKtx=true -PffmpegProfile=cloak-remux-min \
  -PffmpegAbis=arm64-v8a :ffmpeg-ktx:publishReleasePublicationToLocalReleaseRepository
```

Add `android/ffmpeg/build/repo` as a Maven repository in the consuming project,
then declare `implementation("com.haoxiqiang.ffmpeg:ffmpeg-ktx:0.1.0-local")`.
The standard two-module release ZIP does not include this optional publication.

```kotlin
import com.haoxiqiang.ffmpeg.FFmpeg
import com.haoxiqiang.ffmpeg.ktx.CommandEvent
import com.haoxiqiang.ffmpeg.ktx.await
import com.haoxiqiang.ffmpeg.ktx.events

suspend fun inspect(args: Array<String>) {
    val version = FFmpeg.createSession(arrayOf("-version")).await()
    check(version.exitCode == 0)
    FFmpeg.createSession(args).events().collect { event ->
        when (event) {
            is CommandEvent.Progress -> println("${event.key}=${event.value}")
            is CommandEvent.Log -> println(event.message)
            is CommandEvent.Completed -> check(event.result.exitCode == 0)
        }
    }
}
```

Each session or [SAF command](../README.md#storage-access-framework) runs once.
Use `await()` to keep existing callbacks or collect `events()` to replace them.
A slow collector keeps the newest 64 pending log and progress callbacks.
The completion event follows the retained callbacks, including on nonzero exit.
Provider and command exceptions propagate to the caller.

Cancelling the coroutine or stopping collection requests command cancellation
and waits for cleanup. Commands waiting for the global CLI lock can only return
after the active session exits. Use a fresh command for each retry.

## Verify the published artifact

```bash
./android/gradlew -p tests/ktx-consumer -Papi=26 -Pabis=arm64-v8a verifyKtxApk
python3 tools/verify/run.py run --suite ktx --profile cloak-remux-min --abi arm64-v8a --serial emulator-5554
```

Match the published ABI list and minimum API. For a versioned publication,
pass the same `-PffmpegSdkVersion` to both Gradle commands. The consumer
checks the resolved versions of the core and extension before device testing. The test application consumes
only the Maven extension and exercises both Java and Kotlin callers.
