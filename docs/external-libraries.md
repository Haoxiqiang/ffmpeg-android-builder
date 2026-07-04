# External Libraries

External libraries are optional. The default build compiles vanilla FFmpeg
without any external libraries.

Enabled libraries are downloaded first, built as static dependencies into
`build/external/<abi>`, then linked into FFmpeg by `scripts/ffmpeg/build.sh`.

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

## Source Versions

Current component versions are defined in each `download.sh`:

| Component | Version or source selector |
| --- | --- |
| `ffmpeg` | CLI-selected, default `8.1.2` tarball |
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

- `ffmpeg`: disables assembler on `x86`; uses NASM on `x86_64`.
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
   `SUPPORTED_LIBRARIES_GPL`.
7. If the license requires it, set `FFMPEG_GPL_ENABLED=true`.
8. If FFmpeg needs explicit transitive libraries, append to
   `FFMPEG_EXTRA_LD_FLAGS`.
9. If FFmpeg needs configure changes beyond `--enable-<component>`, append to
   `EXTRA_BUILD_CONFIGURATION_FLAGS`.
10. Test one ABI first, then the full ABI matrix.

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
