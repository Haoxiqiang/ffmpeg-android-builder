# Build Flow

This project is a shell-script build orchestrator. It downloads FFmpeg and
optional external libraries, cross-compiles everything for Android ABIs, then
copies FFmpeg shared libraries and headers into `output/`.

## Entry Point

Run builds through:

```bash
./ffmpeg-android-maker.sh [arguments]
```

The entry point owns the top-level lifecycle:

1. Define directories:
   - `BASE_DIR`: repository root.
   - `SOURCES_DIR`: source cache under `sources/`.
   - `SCRIPTS_DIR`: helper and component scripts.
   - `BUILD_DIR_FFMPEG`: FFmpeg install root under `build/ffmpeg`.
   - `BUILD_DIR_EXTERNAL`: external dependency install root under
     `build/external`.
   - `OUTPUT_DIR`: Android-facing copied output under `output/`.
   - `STATS_DIR`: build diagnostics under `stats/`.
2. Validate `ANDROID_SDK_HOME` and `ANDROID_NDK_HOME`.
3. Delete old `build/`, `stats/`, and `output/`.
4. Export host tool paths.
5. Parse command-line arguments.
6. Download sources for selected external libraries plus FFmpeg.
7. Build every selected ABI.
8. Check text relocations.
9. Copy ABI output.

`sources/` is not deleted by the entry point, so downloaded source archives can
be reused across builds. `build/`, `stats/`, and `output/` are deleted on every
run.

## Argument Parsing

`scripts/parse-arguments.sh` translates CLI flags into exported build variables.

Defaults:

- FFmpeg version: `8.1.2`
- FFmpeg source type: release tarball
- Android API level: `21`
- ABIs: `x86`, `x86_64`, `armeabi-v7a`, `arm64-v8a`
- External libraries: none
- GPL mode: disabled

ABI flags:

```bash
--target-abis=x86,x86_64,armeabi-v7a,arm64-v8a
-abis=arm64-v8a
-abis=arm,arm64
```

`arm` maps to `armeabi-v7a`; `arm64` maps to `arm64-v8a`.

FFmpeg source flags:

```bash
--source-tar=8.1.2
--source-git-tag=n8.1.2
--source-git-branch=master
```

Android API flag:

```bash
--android-api-level=24
-android=24
```

The ABI export step forces 64-bit ABIs to use at least API 21 even if a lower
API is requested.

## Host Variables

`scripts/export-host-variables.sh` detects host platform and exports:

- `HOST_TAG`: Android NDK prebuilt host tag.
- `HOST_NPROC`: physical CPU count for parallel builds.
- `CMAKE_EXECUTABLE`
- `MAKE_EXECUTABLE`
- `NINJA_EXECUTABLE`
- `MESON_EXECUTABLE`
- `NASM_EXECUTABLE`
- `PKG_CONFIG_EXECUTABLE`

These are shared by component build scripts. If a build fails with an empty tool
path, check whether the host tool is installed and visible in `PATH`.

## ABI Variables

For each ABI, `scripts/export-build-variables.sh` exports the active Android
toolchain configuration:

- `ANDROID_ABI`
- `ANDROID_PLATFORM`
- `TOOLCHAIN_PATH`
- `SYSROOT_PATH`
- `TARGET_TRIPLE_MACHINE_ARCH`
- `TARGET`
- `FAM_CC`, `FAM_CXX`, `FAM_LD`
- `FAM_AR`, `FAM_AS`, `FAM_NM`, `FAM_RANLIB`, `FAM_STRIP`, `FAM_READELF`, etc.
- `INSTALL_DIR=build/external/<abi>`
- `PKG_CONFIG_LIBDIR=${INSTALL_DIR}/lib/pkgconfig`

The `FAM_` prefix avoids accidentally leaking generic tool names into build
systems that do not expect them.

## Component Contract

Every component follows the same script contract:

- `scripts/<component>/download.sh` ensures source code exists.
- `scripts/<component>/build.sh` builds the component for the current ABI.

The main script runs component scripts with `source`, so exports and variable
mutations survive into later components. This is important for libraries that
append `FFMPEG_EXTRA_LD_FLAGS` or `EXTRA_BUILD_CONFIGURATION_FLAGS`.

Download scripts normally call `downloadTarArchive` from
`scripts/common-functions.sh`. That helper:

1. Derives an archive name from the URL.
2. Downloads it with `curl -LO` if the extracted directory does not exist.
3. Extracts it with `tar`.
4. Exports `SOURCES_DIR_<component>`.

If a source tree uses a nonstandard directory shape, the component download
script must export `SOURCES_DIR_<component>` manually.

## FFmpeg Configure

`scripts/ffmpeg/build.sh` configures FFmpeg as shared libraries:

- `--enable-cross-compile`
- `--target-os=android`
- `--enable-shared`
- `--disable-static`
- `--disable-vulkan`
- `--extra-cflags="-O3 -fPIC -Ibuild/external/<abi>/include"`
- `--extra-ldflags="-Wl,-z,max-page-size=16384 -Lbuild/external/<abi>/lib ..."`

The `-Wl,-z,max-page-size=16384` linker flag supports Android 15 16 KB page
size requirements.

For `x86`, FFmpeg assembler optimizations are disabled to avoid text
relocations. For `x86_64`, NASM is passed through `--x86asmexe`.

External libraries are enabled by turning every library name in
`FFMPEG_EXTERNAL_LIBRARIES` into `--enable-<library>`.

## Outputs

After each ABI build:

- Shared libraries are copied from `build/ffmpeg/<abi>/lib/*.so` to
  `output/lib/<abi>/`.
- Headers are copied from `build/ffmpeg/<abi>/include/` to
  `output/include/<abi>/`.
- Text relocation diagnostics are appended to `stats/text-relocations.txt`.

The build also leaves FFmpeg build artifacts, including command-line binaries,
under `build/ffmpeg/<abi>/`.

## Text Relocation Gate

`checkTextRelocations` runs:

```bash
${FAM_READELF} --dynamic build/ffmpeg/<abi>/lib/*.so
```

If the accumulated stats file contains `TEXTREL`, the script prints the file and
exits with failure. Because `x86` is first in the default ABI order, text
relocation problems are detected early before spending time on the rest of the
matrix.
