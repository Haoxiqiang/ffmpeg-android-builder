# FFmpeg 9.1 Android upgrade

The SDK follows the [9.1 release](https://ffmpeg.org/download.html) and the
[9.1 FFTools source list](https://github.com/FFmpeg/FFmpeg/blob/n9.1/fftools/Makefile).
The CLI uses private source files. Recheck the list, generated graph resources,
signal handling and per-command defaults before changing the release. The
adapter checks libavutil 61 and compares installed headers with the selected
source and generated version. JNI checks the actual linked versions at load.
The other major versions are avcodec 63, avformat 63, avfilter 12, swscale 10
and swresample 7. Android API defaults and Maven coordinates are unchanged.

## Build and packaging checks

Local toolchain: macOS, NDK 28.2.13676358, Java 21. The local matrix uses the
same ten ABI/profile pairs as CI. CI pins a different NDK. Isolated build trees
keep the per-profile installations separate. The release tarball is the default.
Git tag and branch selectors remain available for compatible sources.

Each profile directory under `output/9.1/` contains a core AAR covering the
listed ABIs, classifier AARs, the Media3 extension, archive SHA256SUMS and
per-ABI manifests. The extension uses the core as a dependency. Manifests
include absolute paths for local diagnostics. Keep them internal when sharing
a binary. See [packaging](../android/README.md) to publish to local Maven.

## Minimum profile

The Android CLI automatically enables alphamerge, crop, format, hflip, null,
rotate, transpose, trim and vflip in addition to the audio filters. MP4 support
also selects the VP9 superframe BSF. The only encoder is AAC. File and pipe
are the only protocols. Matroska includes WebM. Opus decoding and aresample
use swresample. The native Opus decoder needs no external libopus.

After a minimum build, check the actual configure results with
`bash tests/shell/min-profile.sh arm64-v8a`. The device tests compare compressed
video samples, re-decode AAC, verify 44.1 kHz stereo and duration, check five
retained video packets and decode a frame, and check display matrix removal.
The TS and local HLS fixtures exercise AAC conversion from ADTS to MP4.
See the [CLI examples](../README_EN.md#local-media-with-ffmpeg-91).

## Matched arm64 comparison

The existing 8.1.2 release AAR contained the same library bytes as the saved
manifest (SHA-256 `b13acd5e6d6bb5292ad31ebb77dc5cf32357fda5a1eccd79e6ecf2c630ec2b2d`).
The comparison uses API 26, cloak-remux-min, NDK 28.2.13676358, libopus 1.6.1
and assembly enabled on both releases. The 9.1 build includes the expanded
profile and removes host paths from the embedded configuration.

```bash
./build.sh --target=aar --profile=cloak-remux-min -abis=arm64-v8a --enable-libopus --asm=on
```

| Artifact | 8.1.2 bytes | 9.1 bytes | Increase |
| --- | ---: | ---: | ---: |
| libffmpeg.so | 4,513,968 | 5,113,472 | 599,504 |
| Single-ABI release AAR | 2,086,951 | 2,368,695 | 281,744 |

## Matrix results

All ten builds passed ELF checks for architecture, 16 KiB LOAD alignment,
SONAME, dependency allowlist and absence of TEXTREL and runtime search paths.
The stripped libraries were checked for host paths. Every packaged core SO
matched the SHA-256 in its manifest, including the split archives.

| Profile | API | ABIs | Core AAR bytes | Media3 AAR bytes |
| --- | ---: | --- | ---: | ---: |
| default | 21 | arm64-v8a, armeabi-v7a, x86_64, x86 | 44,106,976 | 353,182 |
| cloak-remux | 26 | arm64-v8a, armeabi-v7a, x86_64 | 23,578,922 | 262,870 |
| cloak-remux-min | 26 | arm64-v8a, armeabi-v7a, x86_64 | 5,946,050 | 262,872 |

| ABI | Default SO bytes | Cloak SO bytes | Minimum SO bytes |
| --- | ---: | ---: | ---: |
| arm64-v8a | 22,239,552 | 15,882,320 | 4,325,232 |
| armeabi-v7a | 20,790,280 | 14,960,800 | 3,983,600 |
| x86_64 | 25,638,904 | 17,495,256 | 4,768,056 |
| x86 | 25,895,204 | — | — |

The separate arm64 static and shared builds succeeded. The shared output
contains seven libraries and matching headers. The relocation report is
free of TEXTREL. Shell and ELF fixtures passed, including a stale installed
header, JNI fingerprint change on source switch, ABI isolation and a host
path embedded in an otherwise valid ELF fixture. A stale 8.1.2 prebuilt
manifest failed the Gradle check as expected.

## Emulator measurements

A standalone test app consumed each of the two matched single-ABI AARs in
turn. Measurements use an arm64 Pixel 10a emulator with 16 KiB pages after
native compilation finished. Each row uses two warmups and the median of
eleven timed synchronous FFmpeg calls. RSS is the process high-water mark
from /proc/self/status through that workload, including the Android runtime.

| Workload | 8.1.2 time | 9.1 time | 8.1.2 peak RSS | 9.1 peak RSS |
| --- | ---: | ---: | ---: | ---: |
| Copy one-second H.264 and AAC fixtures to MP4 with faststart | 10.48 ms | 10.69 ms | 112,544 KiB | 114,304 KiB |
| Convert one-second WebM Opus to 128 kb/s AAC | Unsupported | 41.16 ms | — | 120,544 KiB |

These timings include opening files and writing the container. They are
sensitive to host load and do not establish a speed change on physical devices.
The original minimum profile could not perform the AAC workload.

## Android regression

All three profiles passed local Maven publication and independent APK
consumption. The first four-ABI consumer build exhausted the default JVM
heap during APK packaging. A clean run passed after setting a 2 GiB heap in
the independent consumer project.

Device tests ran on arm64 using a read-only Pixel 10a AVD, 16 KiB kernel
pages and the same 720p H.264/AAC fixture for every profile. The suites
exercise JNI loading, 9.1 version reporting, log and progress callbacks,
recovery after a missing input, cancellation, 100 repeated commands,
conversions and Media3. Other ABIs were built and packaged only.

Media3 timing varied with emulator conditions. SwiftShader runs exceeded
the 100 ms P95 limit even after lowering the display resolution. Some runs
also missed the last B frames. Using host graphics at 1080 × 2424, the
default and cloak-remux profiles passed with 27 ms and 28 ms P95 drift.
The first minimum-profile run after boot measured 280 ms and failed.
Two subsequent full runs of the same minimum APK on the warm emulator
passed, both with 28 ms P95 drift. The test threshold and video fixture
were unchanged. This verifies playback on the warm GPU-backed emulator.
Cold-start and software-rendered playback timing remains a risk. Local logs
are in `stats/upgrade/` under `default-gpu.log`, `cloak-gpu.log` and
`min-gpu*.log`.
