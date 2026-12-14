# Android build reference

Run commands from the repository root. Inspect the resolved profile, flags and output paths without downloading sources or cleaning any files.

```bash
./build.sh --help
./build.sh --dry-run --profile=cloak-remux-min -abis=arm64-v8a,x86_64
```

## Environment

Set `ANDROID_SDK_HOME` and `ANDROID_NDK_HOME` to absolute paths without spaces. Point the latter at an installed NDK revision. See the [macOS example](../README_EN.md#build-an-arm64-aar) or [Linux Dockerfile](../tools/docker/Dockerfile).

| Build | Tools |
| --- | --- |
| Native | Bash 3.2+, Python 3, shasum, pkg-config, NDK make, curl and tar |
| Android JNI | CMake 3.22+ |
| AAR | SDK platform 36, JDK 17 or 21 and the bundled Gradle wrapper |
| Optional | Git for Git sources, NASM for x86 assembly, Ninja for Media3. See [external library tools](external-libraries.md#build-systems) for component requirements. |

## Configuration

| Profile | Default ABIs | Minimum API |
| --- | --- | ---: |
| `default` (shell default) | `x86,x86_64,armeabi-v7a,arm64-v8a` | 21 |
| `cloak-remux` (Gradle default) | `armeabi-v7a,arm64-v8a` | 26 |
| `cloak-remux-min` | `armeabi-v7a,arm64-v8a` | 26 |

Override the ABI list with `-abis=` and the API with `-android=`. The API also sets AAR `minSdk`. The Android toolchain resets host include, linker and pkg-config search paths for each ABI.

```bash
# Build arm64 and x86_64 together with four compile jobs each
./build.sh -abis=arm64-v8a,x86_64 --abi-jobs=2 --jobs=8

# Enable an external codec library for one ABI
./build.sh -abis=arm64-v8a -android=24 --enable-libopus
```

- **Parallelism.** ABIs run sequentially by default. `--jobs` defaults to the host CPU count. Each batch uses at most `--abi-jobs` workers, capped by ABI count and job budget. Workers split the budget evenly, rounding down. On failure, the current batch finishes and later batches and AAR packaging stop. Run only one invocation per checkout.
- **Dependencies.** The first occurrence of each flag sets build order. FFmpeg builds last. `-all-free` selects the non-GPL group. `-all-gpl`, libx264 and libx265 enable GPL mode. See [library flags](external-libraries.md#supported-flags), [versions](../config/versions.sh) and [profile flags](../config/profiles.sh).
- **Sources.** Select one of `--source-tar=9.1`, `--source-git-tag=n9.1` or `--source-git-branch=NAME`. The JNI adapter depends on private FFmpeg 9.1 CLI sources. For older SDKs, use the corresponding repository revision.
- **Assembly.** Static builds disable assembly by default. Test `--asm=on` per ABI on a device. On arm64 this also enables local symbol binding (`-Bsymbolic`) for NEON FFT tables.

## Outputs

| `--target` | Output | Legacy entry point |
| --- | --- | --- |
| `android` (default) | `output/android/<abi>/{libffmpeg.so,manifest.json}` | `ffmpeg-android-maker-cmake.sh` |
| `aar` | `android/ffmpeg/build/outputs/aar/ffmpeg-release.aar` | [Gradle packaging](../android/README.md) |
| `static` | `output/static/{lib,include}/<abi>/` | `ffmpeg-android-maker-static.sh` |
| `shared` | `output/{lib,include}/<abi>/` | `ffmpeg-android-maker.sh` |

Android and AAR builds leave existing static exports untouched. The [Media3 bridge](../android/ffmpeg-media3/README.md) uses matching internal headers. Use `--export-static` to transfer headers with a prebuilt SDK to another checkout. Static and shared exports skip copying when the file list and checksums match.

## Cache and rebuilds

| Goal | Option |
| --- | --- |
| Relink JNI only | `--rebuild=jni` on Android or AAR builds |
| Recompile FFmpeg and relink JNI if applicable | `--rebuild=ffmpeg` |
| Keep only active configurations for the stages visited | `--cache-keep=0` |
| Rebuild selected ABIs after local source edits | `--clean` clears active and inactive entries for the selected stages |
| Remove all build products before rebuilding | `--clean-all` deletes `build/`, `output/` and `stats/` |

Both clean options retain `sources/`. Pinned archives are [verified before extraction](external-libraries.md#verifying-source-archives). An old tree without a digest marker moves to `sources/<component>/.previous.*/` after a successful download. Git builds record the fetched commit.

Each stage keeps two inactive configurations per ABI by default. On a switch, the builder moves the old configuration to `build/cache/<stage>/<abi>/<fingerprint>/` and evicts the least recently used entries first. It restores the original absolute paths and checks file digests before reuse.

| Stage | Inputs and working directories |
| --- | --- |
| External | Private source copies in `build/work/<abi>/`. Dependencies share `build/external/<abi>/` and a cache entry with their linker and configure flags. |
| FFmpeg | Out-of-tree builds under `build/ffmpeg-static/` or `build/ffmpeg/`. The key includes source, NDK, API, ABI, profile flags, build scripts and external checksums. |
| JNI | CMake uses the same source tree as FFmpeg configure. Changes under `cmake/ffmpeg-shared/` invalidate JNI alone. New binaries are stripped. Every binary passes ELF verification before publication, including cache hits. |

## Diagnostics

Read `build/manifest/<abi>.json` for the latest build. It includes local paths, source revision, version, configure flags and sizes. Android manifests also include the final library SHA-256.

- `cache` records hits for external dependencies, FFmpeg and JNI when built.
- `timings` reports seconds per stage. `publish` measures native export and `verify` measures Android ELF checks. Downloads, final Android copies and Gradle packaging are excluded.
- `build/cmake/ffmpeg-shared/<abi>-dynamic.txt` lists the SONAME and dependencies. For split shared libraries, check `stats/text-relocations.txt` for `TEXTREL`.

Run `./tests/shell/build.sh` and `./tests/elf/run.sh` without an SDK. The [CI workflow](../.github/disabled-workflows/android-sdk.yml) is disabled. Move it back to `.github/workflows/` to enable it. It targets API 35 for device tests. Main branch pushes and manual runs also target API 21 (default, x86) and API 26 (remux profiles, x86_64).

After building both release AARs, run `python3 tests/api/check.py` to compare
public Java signatures and constants. Review intentional changes before
updating `tests/api/public.txt` with `--update`. See [performance tests](performance.md)
for cache sizes, ccache and linker options, and [SDK releases](release.md)
for versioned Maven bundles.
