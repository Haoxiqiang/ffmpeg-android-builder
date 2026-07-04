# AGENTS.md

This repository is a Bash-based build system for cross-compiling FFmpeg and
selected FFmpeg-supported external libraries for Android.

## Project Shape

- Main entry point: `ffmpeg-android-maker.sh`
- Shared scripts: `scripts/*.sh`
- Component scripts: `scripts/<component>/download.sh` and `scripts/<component>/build.sh`
- Generated source cache: `sources/`
- Generated build/install tree: `build/`
- Generated Android-facing output: `output/`
- Generated build stats: `stats/`
- Maintainer documentation: `docs/`

Generated directories are intentionally disposable. Do not treat `sources/`,
`build/`, `output/`, or `stats/` as source-controlled state unless the user
explicitly asks for generated artifacts.

## Build Flow

`ffmpeg-android-maker.sh` performs these steps:

1. Defines root directories and checks `ANDROID_SDK_HOME` and `ANDROID_NDK_HOME`.
2. Deletes previous `build/`, `stats/`, and `output/`.
3. Exports host tools from `scripts/export-host-variables.sh`.
4. Parses CLI arguments in `scripts/parse-arguments.sh`.
5. Builds the component list as enabled external libraries plus `ffmpeg`.
6. Downloads or reuses sources for every component.
7. For each selected ABI, exports ABI-specific toolchain variables from
   `scripts/export-build-variables.sh`.
8. Builds each component in order.
9. Checks built FFmpeg shared libraries for text relocations.
10. Copies FFmpeg shared libraries and headers into `output/`.

The external library order is the CLI order, except `ffmpeg` is always appended
last. If a new library depends on another external library, make that ordering
explicit in argument parsing or document the required invocation order.

## Environment

Required environment variables:

- `ANDROID_SDK_HOME`: absolute path to Android SDK.
- `ANDROID_NDK_HOME`: absolute path to Android NDK.

Host tools used by some builds:

- `cmake`
- Android NDK `make`
- `ninja`
- `meson`
- `nasm`
- `pkg-config`
- `git`, `curl`, `tar`
- For autotools projects, `autoconf`, `automake`, and `libtool` may be needed.

The Dockerfile in `tools/docker/Dockerfile` is the best executable reference for
Linux host dependencies.

## Common Commands

Build all default ABIs with vanilla FFmpeg:

```bash
./ffmpeg-android-maker.sh
```

Build one ABI:

```bash
./ffmpeg-android-maker.sh -abis=arm64-v8a
```

Build all supported external libraries:

```bash
./ffmpeg-android-maker.sh -all-free -all-gpl -android=24
```

CI compiles every ABI independently with:

```bash
./ffmpeg-android-maker.sh -all-free -all-gpl -android=24 -abis=<abi>
```

## Git and Fork Workflow

- For git-related operations, use the `/fork` workflow instead of mixing git
  state changes into ordinary implementation work.
- Git operations include `git init`, `git add`, `git commit`, `git remote`,
  branch creation, rebases, merges, tags, pushes, and any command that writes
  under `.git/`.
- Git-related work should be handled by a separate subagent dedicated to the
  fork operation. The main implementation agent should finish code or document
  edits first, then hand off git staging/commit work through `/fork`.
- The fork subagent must review `git status --short --ignored` before staging
  and must confirm that generated directories remain ignored:
  - `sources/`
  - `build/`
  - `output/`
  - `stats/`
- Do not commit generated artifacts unless the user explicitly asks for them.
- Preserve the upstream origin context. This fork is based on
  `https://github.com/Javernaut/ffmpeg-android-maker`; keep that relationship
  documented in README and git remotes when possible.

## Editing Rules

- Preserve the current Bash style unless a larger cleanup is requested.
- Prefer adding a component under `scripts/<component>/` with both
  `download.sh` and `build.sh`.
- Component `download.sh` should export `SOURCES_DIR_<component>` when the real
  source directory is not exactly `sources/<component>`.
- Component `build.sh` should install static libraries and headers into
  `${INSTALL_DIR}`, which resolves to `build/external/<abi>`.
- If FFmpeg needs extra libraries, append to `FFMPEG_EXTRA_LD_FLAGS`.
- If FFmpeg needs extra configure flags, append to
  `EXTRA_BUILD_CONFIGURATION_FLAGS`.
- Keep generated outputs out of commits unless explicitly requested.
- Be careful with GPL libraries. Enabling `libx264` or `libx265` sets
  `FFMPEG_GPL_ENABLED=true`, causing FFmpeg to configure with `--enable-gpl`.

## Verification

Use focused builds when possible:

```bash
./ffmpeg-android-maker.sh -abis=arm64-v8a
```

For changes to external library wiring, test the affected library and one ABI:

```bash
./ffmpeg-android-maker.sh -abis=arm64-v8a --enable-libopus
```

For release-level confidence, match the CI matrix command for all ABIs.

After a build, confirm:

- `output/lib/<abi>/*.so` exists.
- `output/include/<abi>/` contains FFmpeg headers.
- `stats/text-relocations.txt` does not contain `TEXTREL`.

## Documentation Map

- `docs/build-flow.md`: script orchestration, variables, and generated outputs.
- `docs/external-libraries.md`: supported libraries, configure injection points,
  and maintenance checklist.
