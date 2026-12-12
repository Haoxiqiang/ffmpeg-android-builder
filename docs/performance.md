# Android build and runtime measurements

Run from the repository root with the [Android toolchain](build-flow.md#environment).
Use the same NDK, ABI, API, profile and input clips throughout a comparison.

## Rebuild or reuse

```bash
python3 tools/verify/cache.py
./build.sh --profile=cloak-remux-min -abis=arm64-v8a --ccache --rebuild=ffmpeg
ccache -s
```

The cache report sums logical file sizes in the current checkout by ABI and
stage. It excludes source trees, exported copies, Gradle, ccache and separate
checkouts. Use `--json` for bytes. To drop inactive entries for a configuration,
build it with `--cache-keep=0`. The default keeps two inactive builds per stage.

`--ccache` requires the ccache executable on PATH. It wraps FFmpeg C and
CMake JNI compilation. A native cache hit skips compilation entirely. To
measure object reuse, repeat the forced build above and compare the change in
ccache hits. Use a dedicated `CCACHE_DIR` for isolated measurements.

## Compare arm64 variants

```bash
./build.sh --profile=cloak-remux-min -abis=arm64-v8a --asm=off
./android/gradlew -p android -PffmpegPrebuilt=true -PffmpegProfile=cloak-remux-min \
  -PffmpegAbis=arm64-v8a :app:assembleDebug :app:assembleDebugAndroidTest
./tools/verify/device.sh
./tools/verify/benchmark.sh
```

Use a single test device or set `ANDROID_SERIAL`. Repeat all four commands
with one change at a time. Save `output/android/arm64-v8a/manifest.json` and
the device results before switching. Gradle prebuilt mode preserves the
selected native options.

| Option | What changes |
| --- | --- |
| `--asm=on` | Enable assembly, including arm64 NEON. Check playback and conversions on the target device. |
| `--compact-jni` | Limit exports to JNI, the wrapper version and FFmpeg API prefixes. Enable section GC and safe identical code folding. Check any custom native consumers for hidden symbols. |
| `--thin-lto` | Recompile FFmpeg and the JNI bridge with LLVM ThinLTO. Compare link time and stripped size. |

The last two options apply only to Android and AAR builds. All three are
opt-in. Use `sizeBytes` for the stripped core library and `timings` for
the per-stage build time. Record `cache` alongside timings to distinguish
cold builds from restored artifacts.

The Android SDK workflow uploads `benchmark.txt` and the matching x86_64
manifest as `benchmark-<profile>-api35-x86_64`. CI checks for successful
workloads. Timings are diagnostic because runner load varies.

The benchmark uses the sample's one-second H.264/AAC remux with faststart
and Opus-to-AAC conversion (128 kb/s, 44.1 kHz stereo). Each workload runs
two warmups and eleven measured calls. It reports median wall time and
process CPU time in milliseconds plus peak process RSS from procfs when
available. CPU time includes all threads and may be coarse. File I/O is
included. Run after compilation finishes and repeat on a physical device
before choosing defaults. These timings do not measure energy consumption.

## Measured arm64 size

FFmpeg 9.1, `cloak-remux-min`, API 26, NDK 28.2.13676358, no external libraries.
The counts below use `llvm-nm -D --defined-only` on the stripped core library.

| Options | Bytes | Exported symbols |
| --- | ---: | ---: |
| Defaults | 4,325,232 | 2,886 |
| `--asm=on` | 4,710,744 | 4,295 |
| `--thin-lto` | 4,321,120 | 2,886 |
| `--compact-jni` | 4,171,840 | 1,185 |
| `--thin-lto --compact-jni` | 4,036,144 | 1,185 |

Compact exports account for most of the size reduction. Both compact variants
passed the sample's Media3 and JNI tests on arm64. They hide symbols, so
test native callers before distributing them. In a separate forced rebuild
with ccache 4.14.4, all 488 cacheable compiler calls hit. That count excludes
configure probes and the final link.

## ARM64 assembly comparison

Each value is the median of three runs after compilation finished on a
four-core Pixel 10a AVD (API 37, 16 KiB pages, host GPU).

| Workload | Default | Assembly enabled |
| --- | ---: | ---: |
| MP4 remux | 3.10 ms | 3.14 ms |
| Opus to AAC | 11.07 ms | 11.36 ms |
| Process peak RSS | 151,888 KiB | 151,920 KiB |

The ranges overlap for both workloads. Assembly added 385,512 bytes without
a clear speedup in these short tests. Keep it opt-in pending measurements
with longer inputs on physical devices. Media3 timing is sensitive to host
load. The minimum profile exceeded 100 ms P95 drift twice on a busy two-core
emulator and reached the 100 ms limit on its first four-core run. After compilation finished,
the same APK measured 28 ms on four cores.

## Repeated measurements

After assembling both APKs, run the [acceptance runner](acceptance.md) with
the same profile and ABI list used by Gradle.

```bash
python3 tools/verify/run.py run --suite benchmark --profile cloak-remux-min \
  --abi arm64-v8a --serial "$ANDROID_SERIAL"
python3 tools/verify/run.py compare "$before" "$after"
```

The short case preserves the existing workloads. The long case loops the
20-second sync clip three times for MP4 remux and the one-second Opus fixture
60 times for AAC encoding. Both cases store all eleven wall and CPU samples
in the run's metrics directory. Compare at least three independent rounds on
the same device. Record thermal conditions and any separate energy readings
alongside the results. The runner does not estimate power from CPU time.

## Six-variant device comparison

```bash
python3 tools/verify/variants.py plan
python3 tools/verify/variants.py run --serial "$ANDROID_SERIAL" --rounds 3
```

This builds the arm64 minimum profile in a separate working directory,
snapshots each variant, then rotates measurement order across rounds.
The default comparison includes assembly off, assembly on, compact JNI,
ThinLTO, compact with ThinLTO, and all three enabled. Keep sufficient free
space for the isolated source and build trees. Look for `complete: true` in
`stats/variants/<id>/summary.json` before comparing medians. The summary
includes available battery and thermal readings before and after each run.
Unsupported counters remain explicitly marked. Charging and background
activity can affect device-wide battery readings.

## Native size experiments

Run the link analysis after building the core and Media3 bridge for the same ABI.
The profile comparison needs a cached FFmpeg source tree and the Android toolchain.

```bash
python3 tools/verify/link_analysis.py --abi arm64-v8a
python3 tools/verify/profile_analysis.py plan
python3 tools/verify/profile_analysis.py run --abi arm64-v8a --api 26
```

Each link experiment relinks the same archives in a temporary directory.
Compare stripped sizes, missing exports and the largest objects in
`stats/link-analysis/<id>/summary.json`. The map estimates section contributions
and excludes padding and ELF metadata. Selective linking roots the symbols
used by the current bridge. Other native clients may require removed symbols.

The profile experiment builds the minimum profile and three private subsets
for remux, audio transcoding and playback. Check `complete` in
`stats/profile-analysis/<id>/summary.json` before comparing sizes. The tool
checks generated component lists and binary hashes. Device playback and
native consumer compatibility require separate validation. Keep the private
artifacts out of the Maven repository.

### ARM64 reference run

FFmpeg 9.1, NDK 28.2.13676358, API 26, arm64-v8a, assembly auto. These
measurements cover the stripped core library only. Both experiments start
from the same `cloak-remux-min` configuration.

| Link strategy | Bytes | Dynamic exports |
| --- | ---: | ---: |
| Whole archive | 4,326,520 | 2,888 |
| Compact JNI | 4,173,112 | 1,186 |
| Selective | 4,242,352 | 2,750 |
| Selective + compact | 4,098,768 | 1,088 |

All four retained the 42 checked JNI, wrapper and bridge symbols, including
`av_image_copy_to_buffer`. Selective linking with compact JNI removed another
98 exports compared to compact JNI alone. Keep whole archive as the default.

| Feature subset with whole archive | Bytes | Main restriction |
| --- | ---: | --- |
| Remux only | 3,200,960 | No encoders or decoders |
| Audio transcode | 3,375,568 | No video decoding |
| Player | 3,384,240 | MOV input, AVC and AAC decoders, no muxers |

On the API 37 ARM64 emulator, the remux subset combined H.264 and AAC in MP4.
The audio subset converted Opus to AAC and decoded the M4A output. The player
subset passed H.264/AAC playback, seeks, end-of-stream and decoder recovery
with GLES. These checks cover only the listed workloads.

### Test a measured subset on a device

Use the directory printed by `profile_analysis.py run`. Keep an installation
of the matching unmodified minimum profile for public headers. The tool checks
that its core hash matches the control build, validates the selected component
list, and assembles a temporary debug app against the measured library.

```bash
python3 tools/verify/profile_device.py "$report" remux-only --serial "$ANDROID_SERIAL"
python3 tools/verify/profile_device.py "$report" audio-transcode --serial "$ANDROID_SERIAL"
python3 tools/verify/profile_device.py "$report" player --renderer gles --serial "$ANDROID_SERIAL"
```

Pass `--sdk-root /path/to/build-checkout` if the control SDK is installed
elsewhere. Each command budgets one minute for the C consumer, four for
Gradle and four for the device. It leaves the working SDK untouched. Find
the report in `stats/verification/<id>/`. Repeat the command to reuse a
matching functional result, or add `--force` to rerun the device check.
