# Cloak Agent Handoff

This note is for agents that will later update the Cloak repository to consume
the FFmpeg package produced here.

Source context:

- `/Users/haoxiqiang/workspace/cloak/docs/engineering/ffmpeg-report.md`
- [docs/cloak-integration-plan.md](/Users/haoxiqiang/workspace/ffmpeg-android-maker/docs/cloak-integration-plan.md)

## Goal

Support Cloak's existing remux workflow without preserving FFmpegKit API or
packaging compatibility.

The required command shape is:

```text
-i <videoPath>
[-i <audioPath> -map 0:v -map 1:a]
-c copy
-movflags +faststart
-y
<outputMp4Path>
```

Current build profiles:

- `--profile=cloak-remux`: broader Cloak-oriented profile
- `--profile=cloak-remux-min`: minimum-size profile for the remux path

## What Exists Already

The package produced here already provides the pieces Cloak needs to build its
own integration:

- ARM-only defaults for `armeabi-v7a` and `arm64-v8a`
- Android API level `26` defaults for Cloak profiles
- Java entry point `com.haoxiqiang.ffmpeg.FFmpeg`
- synchronous command execution through `FFmpeg.execute(...)`
- synchronous command execution with captured output through
  `FFmpeg.executeWithOutput(...)`
- log callback registration through `FFmpeg.setLogCallback(...)`
- progress callback registration through `FFmpeg.setProgressCallback(...)`
- cancellation through `FFmpeg.cancel()`
- consumer ProGuard rules in the Android library module

The native packaging shape is intentionally different from FFmpegKit:

- `libffmpeg.so` is the main runtime library
- Cloak profiles merge the JNI bridge into `libffmpeg.so`
- there is no FFmpegKit-compatible `libffmpegkit.so`
- there are no split `libav*.so` runtime dependencies in the CMake output

## Non-Goals

Agents working on Cloak should treat the following as intentional non-goals for
this repository:

- do not implement an FFmpegKit-compatible async API
- do not implement an FFmpegKit-compatible statistics/session model
- do not implement FFmpegKit packaging compatibility
- do not block Cloak migration on `file://` path compatibility work here
- do not block Cloak migration on recreating FFmpegKit AAR metadata shape

## Why Those Items Are Not Required

### Async compatibility layer

Not required here because Cloak can run the synchronous Java API on its own
executor, coroutine dispatcher, or background thread. Moving that wrapper into
this repository would add API surface without reducing integration risk.

### Statistics compatibility layer

Not required here because the remux workflow only needs:

- exit code for success/failure
- destination file existence
- destination file length after completion

FFmpegKit's typed statistics object is convenient but not necessary for Cloak's
current production path.

### Path compatibility work

Not required here because path handling is ultimately a Cloak call-site
responsibility. Agents updating Cloak should choose the path format that works
with the new wrapper instead of assuming FFmpegKit path quirks remain valid.

### FFmpegKit metadata parity

Not required here because Cloak is not expected to keep consuming a
drop-in-compatible FFmpegKit artifact. The integration target is a Cloak-owned
adapter over a different Java package and a different native packaging shape.

## Downstream Contract

Agents updating Cloak should assume only this stable contract:

- the Java API entry point is `com.haoxiqiang.ffmpeg.FFmpeg`
- command arguments follow FFmpeg CLI semantics
- success is exit code `0`
- command output can be read from `FFmpeg.Result.output`
- output file size should be read from the destination file after completion
- log and progress callbacks are optional observability hooks, not correctness
  signals
- only `armeabi-v7a` and `arm64-v8a` are guaranteed by the Cloak-oriented
  profiles unless a different build command is chosen explicitly

## Recommended Cloak-Side Shape

When a later agent updates Cloak, it should:

1. depend on the produced AAR instead of FFmpegKit
2. add a small Cloak-owned adapter around `FFmpeg.executeWithOutput(...)`
3. run that adapter off the main thread
4. map exit code `0` to success
5. read the destination file length after completion
6. keep any additional statistics/progress handling optional

## Current Validation Boundary

This repository currently validates buildability and native packaging for the
Cloak profiles. It does not provide a guarantee that all historical FFmpegKit
behaviors are preserved.

For Cloak migration, treat these as separate concerns:

- this repository owns FFmpeg build shape and native packaging
- Cloak owns its Java threading model, path conventions, and UX behavior
