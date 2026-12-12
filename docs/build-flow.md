# Android SDK build flow

Run `./build.sh --help` from the repository root. Bash 3.2+, Python 3, shasum,
pkg-config, an Android SDK and an NDK are required. Set ANDROID_SDK_HOME and
ANDROID_NDK_HOME to absolute paths. Use paths without whitespace for upstream
configure scripts. The Android and AAR targets require CMake 3.22 or newer.
The AAR target also uses the Gradle wrapper in android/.

| Target | Legacy script | Product |
| --- | --- | --- |
| android (default) | ffmpeg-android-maker-cmake.sh | output/android/<abi>/libffmpeg.so and manifest.json |
| static | ffmpeg-android-maker-static.sh | output/static/{lib,include}/<abi> |
| shared | ffmpeg-android-maker.sh | output/{lib,include}/<abi> |
| aar | — | android/ffmpeg/build/outputs/aar/ffmpeg-release.aar |

## Configuration

The compatibility scripts pass a fixed target to build.sh. The parser validates
arguments before cleanup. Use `--dry-run` or `--print-config` without an SDK to
check the planned options. Real builds also check the NDK compiler for each ABI.

| Profile | Default ABIs | Default Android API |
| --- | --- | --- |
| default | x86, x86_64, armeabi-v7a, arm64-v8a | 21 |
| cloak-remux | armeabi-v7a, arm64-v8a | 26 |
| cloak-remux-min | armeabi-v7a, arm64-v8a | 26 |

The shell defaults to default. Gradle defaults to cloak-remux. Explicit
`-abis=` and `-android=` override profile defaults. AAR minSdk follows the native
API. The Android toolchain resets host C/C++ include, linker and pkg-config
search paths for each ABI. Configure target flags in the component scripts.
Multiple component options preserve first occurrence order. libx264 and
libx265 explicitly enable GPL mode. See config/versions.sh, config/libraries.sh
and config/profiles.sh for pins, groups and capability flags.

## Stages and cache

1. Download into a temporary directory, check the source layout and reuse
   versioned source trees under sources/. A Git branch or tag is fetched by
   its exact ref. Record its commit. Use the same resolved SOURCES_DIR_ffmpeg
   for configure and CMake, even with several releases cached.
2. Build external archives into build/external/<abi>. These share a prefix
   and are cached as a group with the linker and configure flags they append.
3. Configure FFmpeg out of tree. The shared and static installations are in
   build/ffmpeg and build/ffmpeg-static. Cache checks cover ABI, API, NDK,
   selected sources, configuration, scripts and checksums of installed headers and libraries. Each ABI
   retains one active configuration per stage. Switching profiles can replace it.
4. For android and aar, compile the CLI adapter, JNI and capture code in
   cmake/ffmpeg-shared. Only this stage depends on JNI files. The adapter targets
   FFmpeg 9.1 only. Git tags and branches must match its private CLI layout.
   Use a historical checkout to build an older SDK.
   Assembly stays disabled for the static path unless explicitly tested
   with `--asm=on`. On arm64-v8a this also binds symbol references locally
   (-Bsymbolic) for the FFmpeg NEON FFT tables. Use a separate invocation
   per ABI for experiments. Verify runtime behavior before changing defaults.
5. Strip and validate the resulting ELF even on cache hits. Inspect
   build/cmake/ffmpeg-shared/<abi>-dynamic.txt for the SONAME and dependencies.
   The latest report in build/manifest/<abi>.json includes the source revision,
   configure line, elapsed seconds and sizes. Reports include the version
   from libavutil/ffversion.h. Android reports also include SHA-256. Keep
   manifests local if build paths are sensitive.
6. For aar, Gradle consumes the verified native outputs in prebuilt mode.
   Gradle also supports building from source through the android target.
   See [Android packaging and tests](../android/README.md).

`--rebuild=jni` forces relinking. `--rebuild=ffmpeg` also recompiles FFmpeg.
`--clean` clears the selected target's intermediate trees for selected ABIs.
`--clean-all` deletes build/, output/ and stats/ before rebuilding. Both retain
sources/. Do not run multiple builds concurrently in one checkout, since
several third-party configure scripts modify their source trees. For local
changes inside cached release sources, use an explicit clean rebuild.

## Checks

Run `./tests/shell/build.sh` and `./tests/elf/run.sh` without an SDK. The
Android SDK workflow additionally builds all profiles, checks AAR contents
and runs the instrumentation APK. The legacy shared target writes
stats/text-relocations.txt. Its split libraries are intentionally separate
from the single-library ELF policy.
