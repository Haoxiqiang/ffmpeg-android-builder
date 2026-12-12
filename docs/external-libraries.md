# External Libraries

External libraries are optional. The default build compiles vanilla FFmpeg
without any external libraries.

Enabled libraries are downloaded first, built as static dependencies into
`build/external/<abi>`, then used by the configured FFmpeg target.

## Supported Flags

Free libraries:

| Flag | Short flag | Component |
| --- | --- | --- |
| `--enable-libaom` | `-aom` | `libaom` |
| `--enable-libdav1d` | `-dav1d` | `libdav1d` |
| `--enable-libmp3lame` | `-mp3lame`, `-lame` | `libmp3lame` |
| `--enable-libopus` | `-opus` | `libopus` |
| `--enable-libtwolame` | `-twolame` | `libtwolame` |
| `--enable-libspeex` | `-speex` | `libspeex` |
| `--enable-libvpx` | `-vpx` | `libvpx` |
| `--enable-libwebp` | `-webp` | `libwebp` |
| `--enable-libfreetype` | `-freetype` | `libfreetype` |
| `--enable-libfribidi` | `-fribidi` | `libfribidi` |
| `--enable-mbedtls` | `-mbedtls` | `mbedtls` |
| `--enable-libbluray` | `-bluray` | `libbluray` |
| `--enable-libxml2` | `-xml2` | `libxml2` |
| `--enable-all-free` | `-all-free` | all free components above |

GPL libraries:

| Flag | Short flag | Component | Effect |
| --- | --- | --- | --- |
| `--enable-libx264` | `-x264` | `libx264` | Enables FFmpeg GPL mode |
| `--enable-libx265` | `-x265` | `libx265` | Enables FFmpeg GPL mode |
| `--enable-all-gpl` | `-all-gpl` | `libx264`, `libx265` | Enables FFmpeg GPL mode |

When GPL mode is enabled, FFmpeg receives `--enable-gpl`.

## CMake/AAR Validation Matrix

The CMake aggregation path supports the same external-library flags as the
legacy Bash path by building static dependencies first, then linking every
archive from `build/external/<abi>/lib` into `libffmpeg.so`.

External archives are linked in the explicit order maintained in
`cmake/ffmpeg-shared/CMakeLists.txt`. This keeps known transitive archive
groups, such as `libwebp.a` before `libsharpyuv.a` and `libmbedtls.a` before
`libmbedx509.a`/`libmbedcrypto.a`, independent from filesystem glob ordering.
Archives not yet listed in that order are appended after the known list and
should be promoted into the explicit order when a new component is added or
validated.

C++ external archives, currently represented by `libx265.a`, are handled by the
CMake wrapper linking Android's static C++ runtime support (`c++_static` and
`c++abi`) into `libffmpeg.so`. The verified `libx265` package does not add a
`libc++_shared.so` dependency.

Current verified CMake path:

| Scope | Command | Status |
| --- | --- | --- |
| Vanilla FFmpeg, selected ABIs | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64` | Verified |
| Vanilla FFmpeg, remaining ABIs | `./ffmpeg-android-maker-cmake.sh -abis=armeabi-v7a` and `./ffmpeg-android-maker-cmake.sh -abis=x86` | Verified |
| LGPL external library | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64 --enable-libopus` | Verified |
| Additional LGPL library with transitive archives | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libwebp` | Verified for `arm64-v8a` |
| LGPL mixed combination | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libwebp --enable-libopus` | Verified for `arm64-v8a` |
| Additional LGPL component | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libxml2` | Verified for `arm64-v8a` |
| Larger LGPL combination | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libwebp --enable-libopus --enable-libxml2` | Verified for `arm64-v8a` |
| TLS component with transitive archives | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-mbedtls` | Verified for `arm64-v8a` |
| Additional LGPL combinations | broader `-all-free` or remaining LGPL sets beyond the verified `libwebp` plus `libopus` plus `libxml2` plus `mbedtls` paths | Pending |
| GPL-enabled libx264 | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libx264` | Verified for `arm64-v8a` |
| GPL-enabled libx265 | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libx265` | Verified for `arm64-v8a` |
| GPL-enabled combined build | `./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libx264 --enable-libx265` | Verified for `arm64-v8a` |
| Additional GPL-enabled builds | larger GPL sets beyond `libx264` plus `libx265`, if more GPL components are added | Pending |

Cloak/Quetta can use the focused remux profile documented in
`docs/cloak-integration-plan.md`:

```bash
./ffmpeg-android-maker-cmake.sh --profile=cloak-remux
```

After every CMake external-library build:

- Confirm `output/android/<abi>/libffmpeg.so` exists.
- Inspect dynamic dependencies and confirm there is no `TEXTREL`, no split
  FFmpeg dependency such as `libavcodec.so`, and no external shared dependency
  such as `libopus.so`.
- Match the previously built profile, API and ABIs when verifying the AAR. For example, for the default ARM64 build use

  ```bash
  cd android
  ./gradlew -PffmpegPrebuilt=true -PffmpegProfile=default -PffmpegAbis=arm64-v8a \
    :ffmpeg:verifyReleaseAar :ffmpeg:verifyAbiSplitAars
  ```

## GPL Release Notes

`libx264` and `libx265` are tracked as GPL libraries in this build system. When
either one is enabled, `scripts/parse-arguments.sh` sets
`FFMPEG_GPL_ENABLED=true`, and FFmpeg receives `--enable-gpl`.

Release guidance:

- Do not publish GPL-enabled AARs under the same coordinates or version line as
  LGPL-only AARs.
- Use a distinct artifact identifier or classifier for GPL-enabled artifacts,
  for example `ffmpeg-android-gpl`, so downstream users can make an explicit
  licensing choice.
- Package or publish the corresponding GPL source/offers and license notices for
  FFmpeg plus the enabled GPL libraries.
- Keep LGPL-only release verification separate from GPL release verification.
- Document the exact external library flags used for each released artifact.

## Source Versions

Current component versions are defined in `config/versions.sh`:

| Component | Version or source selector |
| --- | --- |
| `ffmpeg` | CLI-selected, default `9.1` tarball |
| `libaom` | `v3.14.1` |
| `libdav1d` | `1.5.3` |
| `libmp3lame` | `3.100` |
| `libopus` | `1.6.1` |
| `libtwolame` | `0.4.0` |
| `libspeex` | `1.2.1` |
| `libvpx` | `v1.16.0` |
| `libwebp` | `1.6.0` |
| `libfreetype` | `2.14.3` |
| `libfribidi` | `1.0.16` |
| `mbedtls` | `v3.6.3` git branch/tag clone |
| `libbluray` | `1.3.4` |
| `libxml2` | `2.13.6` |
| `libx264` | commit `b35605ace3ddf7c1a5d67a2eb553f034aef41d55` |
| `libx265` | `4.1` |

### Verifying source archives

When updating a tarball version, verify its upstream release and update
`config/archive-sha256.txt` with the output of `shasum -a 256 <filename>`
from the archive directory. Use the published libaom and libvpx release
archives because Gitiles snapshots embed the download time. Run
`bash tests/shell/download.sh` to check coverage of the configured URLs.

Every pinned archive is checked before extraction. A missing or changed
`.archive-sha256` marker triggers a fresh download, including on the first
build after upgrading an old cache. The replaced directory is kept under
`sources/<component>/.previous.*` for recovery. The marker records the original archive
digest. It cannot detect edits made later to the extracted source files.
Remove the component's extracted directory to force a verified download.

For an unlisted FFmpeg release, use
`FFMPEG_SOURCE_SHA256=<64-hex-digits> ./build.sh --source-tar=<version>`.
Leaving this variable unset for a custom release prints a warning and records
the downloaded digest without verifying it against a known value. Built-in
pins take precedence. Git checkouts do not use the tarball manifest.

## Build Systems

The repository uses several upstream build systems:

| Component | Build system |
| --- | --- |
| `ffmpeg` | FFmpeg `configure` + make |
| `libaom` | CMake with custom Android toolchain file |
| `libdav1d` | Meson + Ninja |
| `mbedtls` | CMake with custom Android toolchain file |
| `libx265` | CMake with Android NDK toolchain |
| Most other libraries | Autotools-style `configure` + make |

This is why host dependencies differ by enabled library. A vanilla FFmpeg build
needs fewer tools than `-all-free -all-gpl`.

## FFmpeg Injection Points

Most libraries only need:

- Headers installed into `${INSTALL_DIR}/include`.
- Static libraries installed into `${INSTALL_DIR}/lib`.
- A pkg-config file under `${INSTALL_DIR}/lib/pkgconfig` when upstream provides
  one.
- FFmpeg configure receiving `--enable-<component>`.

Some libraries require additional FFmpeg link or configure flags:

| Component | Extra behavior |
| --- | --- |
| `libfreetype` | Appends `-lz` to `FFMPEG_EXTRA_LD_FLAGS` |
| `libopus` | Appends `-lm` |
| `libspeex` | Appends `-lm` |
| `libtwolame` | Appends `-lm` |
| `libwebp` | Appends `-lm -lsharpyuv` |
| `libx265` | Appends `-lm -lc++` |
| `libxml2` | Appends `-lm -lz` |
| `mbedtls` | Appends `--enable-protocol=https --enable-version3` to FFmpeg configure |
| `libx264`, `libx265` | Cause FFmpeg to receive `--enable-gpl` |

Because component build scripts are sourced, these appended values persist until
`scripts/ffmpeg/build.sh` runs for the current ABI.

## ABI-Specific Notes

- Static FFmpeg disables assembler unless `--asm=on`. Shared FFmpeg disables assembler on `x86`; uses NASM on `x86_64`.
- `libmp3lame`: clears `-mtune=native` for `x86` to avoid Apple Silicon host
  compiler issues.
- `libspeex`: enables SSE on `x86` and `x86_64`.
- `libvpx`: maps every Android ABI to a libvpx target and disables newer x86
  SIMD families that are problematic for compatibility.
- `libx264`: disables assembler on `x86`; uses NASM on `x86_64`.
- `libx265`: disables assembly for `arm64-v8a` and `x86`.
- `libdav1d`: writes a Meson cross file per ABI.

## Adding A Library

Use this checklist when adding a new FFmpeg-supported external library:

1. Add `scripts/<component>/download.sh`.
2. Add `scripts/<component>/build.sh`.
3. Make the download script export `SOURCES_DIR_<component>` if the source tree
   is not exactly `sources/<component>`.
4. Make the build script install into `${INSTALL_DIR}`.
5. Add the component flag in `scripts/parse-arguments.sh`.
6. Add the component to either `SUPPORTED_LIBRARIES_FREE` or
   `SUPPORTED_LIBRARIES_GPL` in `config/libraries.sh` and pin its version in `config/versions.sh`.
7. If the license requires it, set `FFMPEG_GPL_ENABLED=true`.
8. If FFmpeg needs explicit transitive libraries, append to
   `FFMPEG_EXTRA_LD_FLAGS`.
9. If FFmpeg needs configure changes beyond `--enable-<component>`, append to
   `EXTRA_BUILD_CONFIGURATION_FLAGS`.
10. Add the installed archive name to `FFMPEG_EXTERNAL_ARCHIVE_ORDER` in
    `cmake/ffmpeg-shared/CMakeLists.txt`, placing dependent archives before
    their dependencies.
11. Test one ABI first, then the full ABI matrix.

## Practical Troubleshooting

If FFmpeg configure cannot find a library:

- Confirm the library built before FFmpeg in the component order.
- Check `${INSTALL_DIR}/include`, `${INSTALL_DIR}/lib`, and
  `${INSTALL_DIR}/lib/pkgconfig`.
- Check whether the missing transitive dependency needs an explicit
  `FFMPEG_EXTRA_LD_FLAGS` entry.

If a host tool is missing:

- Check `scripts/export-host-variables.sh`.
- Install the tool or use the Docker image as the dependency reference.

If a source download is stale:

- Remove the specific `sources/<component>/...` directory and rerun.
- Avoid deleting all of `sources/` unless a full redownload is acceptable.

If text relocation checks fail:

- Inspect `stats/text-relocations.txt`.
- Start with ABI-specific assembler settings in the affected component.
- Re-test `x86` early because the default ABI order intentionally builds it
  first.
