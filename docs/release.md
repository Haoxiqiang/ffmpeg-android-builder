# Android SDK releases

The SDK uses a single Maven version for `ffmpeg-android` and `ffmpeg-media3`.
It defaults to `0.1.0-local`. Set `-PffmpegSdkVersion=X.Y.Z` or a qualifier
such as `1.2.3-rc.1` on the producer and consumer. This does not change the
FFmpeg source revision or AndroidX Media3 version.

## Build and test a local release

Run from the repository root with the [Android toolchain](build-flow.md#environment)
and Ninja installed. This example builds one ABI for API 26.

```bash
version=1.2.3-rc.1
./android/gradlew -p android -PffmpegSdkVersion="$version" \
  -PffmpegProfile=cloak-remux-min -PffmpegAbis=arm64-v8a prepareSdkRelease
python3 tests/api/check.py

release="$PWD/android/build/releases/$version"
(cd "$release" && shasum -a 256 -c SHA256SUMS)
repo=$(mktemp -d)
unzip -q "$release/maven-$version.zip" -d "$repo"
./android/gradlew -p tests/media3-consumer -PffmpegSdkVersion="$version" \
  -PffmpegRepo="$repo" -Papi=26 -Pabis=arm64-v8a verifyPlaybackApk
```

The consumer declares only the extension and checks for both native libraries
in its APK. Omit `-PffmpegRepo` to test the local repository in
`android/ffmpeg/build/repo/` directly. Use distinct versions for published
profiles. Rebuilding the same version replaces its release directory.

| File | Contents |
| --- | --- |
| `ffmpeg-android-*.aar` | Combined core AAR and one classifier per selected ABI |
| `ffmpeg-media3-*.aar` | Media3 bridge for the selected ABIs |
| `maven-*.zip` | Both Maven publications with POMs, Gradle metadata, AARs and Java source JARs |
| `dependencies.json` | Native revision and options, direct Maven dependencies and paths to license documents |
| `notices-*.zip` | AAR notices, NDK notice and license documents from the selected source trees |
| `SHA256SUMS` | SHA-256 of every other release file |

Keep the matching native build and source trees until packaging finishes.
The inventory reads FFmpeg's license from generated `config.h`. It excludes
local build paths and application-specific transitive dependencies. Review
the selected licenses and arrange any required source and relinking materials
before tagging. Java source JARs do not contain FFmpeg sources.

## GitHub Releases

The [release workflow](../.github/disabled-workflows/release.yml) is disabled. Move it back to
`.github/workflows/` to enable releases on a pushed
`vX.Y.Z` tag. It builds the `default` profile for all four ABIs at API 21,
checks the SDK API and tests the exported Maven ZIP. Only the publishing job
can write releases. It rechecks SHA-256 and attaches the release files using
GitHub-generated release notes. The workflow does not publish to Maven Central.

## Hardware gate

The hosted job builds the sample against the exported Maven ZIP using
`-PffmpegCandidateRepo` and the tagged SDK version. After API 35 emulator
regression it uploads both APKs, the per-ABI core binaries and their manifests.
The hardware job downloads those files and the original release archive.
It verifies the file inventory, Maven contents and native hashes across the
combined AAR, split AARs, bridge and sample before installing anything.

Provide an isolated runner labeled `ffmpeg-release-device` for trusted release
tags only. It needs Python 3.9+, Bash, unzip and adb with an authorized ARM64
device. Set the repository secret `FFMPEG_RELEASE_SERIAL` to its adb serial.
Use a dedicated test device with a compatible debug signing key or a clean
sample installation. Before tagging, collect three independent runs on this
device with the same APKs and review the [JNI baseline](acceptance.md#jni-资源基线).
Each `--suite jni-calibration` run has a nine-minute budget. Keep the reviewed
JSON in the repository and the original logs on the calibration host.

Release verification checks the baseline before installing the candidate.
Missing evidence, inconsistent thresholds or a changed baseline file block
the release. A failed gate stops subsequent workloads, including the two-hour
playback test if it has not started.

For a local rehearsal use absolute paths to the versioned release directory
and its freshly unpacked Maven repository. Keep the matching APKs and native
outputs in place.

```bash
export FFMPEG_RELEASE_DIR="$release" FFMPEG_RELEASE_REPO="$repo"
python3 tools/verify/candidate.py
python3 tools/verify/run.py run --suite release --serial "$FFMPEG_RELEASE_SERIAL"
```

The gate requires the four-ABI default profile. The single-ABI example above
only exercises packaging. The publish job verifies the digest of SHA256SUMS
from the successful device job before checking each attachment.
