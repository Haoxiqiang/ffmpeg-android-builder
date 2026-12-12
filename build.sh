#!/usr/bin/env bash
set -eo pipefail
export BASE_DIR="$(cd "$(dirname "$0")" && pwd)"
export SCRIPTS_DIR=$BASE_DIR/scripts
export BUILD_DIR=$BASE_DIR/build SOURCES_DIR=$BASE_DIR/sources
export STATS_DIR=$BASE_DIR/stats OUTPUT_DIR=$BASE_DIR/output
export BUILD_DIR_FFMPEG=$BUILD_DIR/ffmpeg BUILD_DIR_FFMPEG_STATIC=$BUILD_DIR/ffmpeg-static
export BUILD_DIR_EXTERNAL=$BUILD_DIR/external
source "$SCRIPTS_DIR/parse-arguments.sh" "$@"
export BUILD_TARGET ASM_MODE
echo "target=$BUILD_TARGET profile=$FFMPEG_BUILD_PROFILE api=$API_LEVEL abis=$FFMPEG_ABIS_TO_BUILD"
echo "source=$FFMPEG_SOURCE_TYPE:$FFMPEG_SOURCE_VALUE libraries=$FFMPEG_EXTERNAL_LIBRARIES gpl=$FFMPEG_GPL_ENABLED asm=$ASM_MODE"
echo "flags=$FFMPEG_PROFILE_CONFIGURATION_FLAGS clean=$CLEAN rebuild=$REBUILD"
case $BUILD_TARGET in
  static) destination=output/static ;;
  shared) destination=output/lib ;;
  android) destination=output/android ;;
  aar) destination=android/ffmpeg/build/outputs/aar ;;
esac
echo "output=$BASE_DIR/$destination manifests=$BUILD_DIR/manifest"
if $DRY_RUN; then exit 0; fi

"$SCRIPTS_DIR/check-host-machine.sh"
source "$SCRIPTS_DIR/export-host-variables.sh"
source "$SCRIPTS_DIR/core/native.sh"
[[ -d $ANDROID_SDK_HOME && -x $MAKE_EXECUTABLE && -f $ANDROID_NDK_HOME/source.properties ]] || fail "Invalid SDK or NDK"
for tool in python3 shasum pkg-config; do command -v "$tool" >/dev/null || fail "Missing $tool"; done
if [[ $BUILD_TARGET == android || $BUILD_TARGET == aar ]]; then
  [[ -x $CMAKE_EXECUTABLE ]] || fail "Missing cmake"
fi
for abi in "${ABIS_TO_BUILD[@]}"; do
  (
    source "$SCRIPTS_DIR/export-build-variables.sh" "$abi"
    [[ -x $FAM_CC ]] || fail "No NDK compiler for $abi API $API_LEVEL"
  )
done

cd "$BASE_DIR"
if [[ $CLEAN == --clean-all ]]; then rm -rf "$BUILD_DIR" "$STATS_DIR" "$OUTPUT_DIR"; fi
mkdir -p "$BUILD_DIR/manifest" "$STATS_DIR"
for component in "${EXTERNAL_LIBRARIES[@]}" ffmpeg; do
  mkdir -p "$SOURCES_DIR/$component"
  cd "$SOURCES_DIR/$component"
  source "$SCRIPTS_DIR/$component/download.sh"
done
export SOURCE_REVISION
cd "$BASE_DIR"
if [[ $BUILD_TARGET == shared ]]; then
  family=$BUILD_DIR_FFMPEG
  extension=so
  : > "$STATS_DIR/text-relocations.txt"
else
  family=$BUILD_DIR_FFMPEG_STATIC
  extension=a
  : > "$STATS_DIR/text-relocations-static.txt"
fi

for abi in "${ABIS_TO_BUILD[@]}"; do
  (
    SECONDS=0
    source "$SCRIPTS_DIR/export-build-variables.sh" "$abi"
    export FFMPEG_ROOT=$family/$abi
    export CMAKE_BUILD_DIR=$BUILD_DIR/cmake/ffmpeg-shared/$abi
    if [[ $CLEAN == --clean ]]; then
      rm -rf "$FFMPEG_ROOT" "$family/build/$abi" "$INSTALL_DIR"
      if [[ $BUILD_TARGET != shared ]]; then rm -rf "$CMAKE_BUILD_DIR"; fi
    fi
    build_native
    publish_native
    if [[ $BUILD_TARGET == android || $BUILD_TARGET == aar ]]; then
      source "$SCRIPTS_DIR/core/android.sh"
    fi
    manifest=$BUILD_DIR/manifest/$abi.json
    python3 "$SCRIPTS_DIR/core/metadata.py" report "$SECONDS" > "$manifest.tmp"
    mv "$manifest.tmp" "$manifest"
    if [[ $BUILD_TARGET == android || $BUILD_TARGET == aar ]]; then
      mkdir -p "$OUTPUT_DIR/android/$abi"
      cp "$CMAKE_OUTPUT_DIR/libffmpeg.so" "$OUTPUT_DIR/android/$abi/"
      cp "$manifest" "$OUTPUT_DIR/android/$abi/manifest.json"
    fi
  )
done

if [[ $BUILD_TARGET == aar ]]; then
  abis=$(IFS=,; echo "${ABIS_TO_BUILD[*]}")
  "$BASE_DIR/android/gradlew" -p "$BASE_DIR/android" -PffmpegPrebuilt=true \
    "-PffmpegProfile=$FFMPEG_BUILD_PROFILE" "-PffmpegAbis=$abis" "-PffmpegAndroidApi=$API_LEVEL" :ffmpeg:verifyReleaseAar
fi
