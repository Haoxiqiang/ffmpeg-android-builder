#!/usr/bin/env bash
# Always verify the final ELF, including cache hits.
export CMAKE_OUTPUT_DIR=$CMAKE_BUILD_DIR/dist
export DYNAMIC_REPORT=$BUILD_DIR/cmake/ffmpeg-shared/$ANDROID_ABI-dynamic.txt
JNI_KEY=$(python3 "$SCRIPTS_DIR/core/metadata.py" jni)
export JNI_KEY
library=$CMAKE_OUTPUT_DIR/libffmpeg.so
activate_cache jni "$JNI_KEY" "$CMAKE_BUILD_DIR"
export JNI_HIT=false
if [[ $REBUILD == jni || $REBUILD == ffmpeg || ! -s $library || ! -s $CMAKE_BUILD_DIR/.inputs ||
      $(cat "$CMAKE_BUILD_DIR/.inputs") != "$JNI_KEY" ]] ||
   ! shasum -a 256 -c "$CMAKE_BUILD_DIR/.checksums" >/dev/null; then
  rm -rf "$CMAKE_BUILD_DIR"
  launcher=
  if $USE_CCACHE; then launcher=ccache; fi
  "$CMAKE_EXECUTABLE" \
    -S "$BASE_DIR/cmake/ffmpeg-shared" -B "$CMAKE_BUILD_DIR" \
    -DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI="$ANDROID_ABI" -DANDROID_PLATFORM="android-$ANDROID_PLATFORM" \
    -DCMAKE_C_COMPILER_LAUNCHER="$launcher" \
    -DFFMPEG_THIN_LTO="$THIN_LTO" -DFFMPEG_COMPACT_JNI="$COMPACT_JNI" \
    -DFFMPEG_ASM_MODE="$ASM_MODE" \
    -DFFMPEG_STATIC_ROOT="$FFMPEG_ROOT" -DFFMPEG_SOURCE_DIR="$SOURCES_DIR_ffmpeg" \
    -DFFMPEG_BUILD_DIR="$family/build/$ANDROID_ABI" \
    -DFFMPEG_EXTERNAL_ROOT="$INSTALL_DIR" -DFFMPEG_OUTPUT_DIR="$CMAKE_OUTPUT_DIR"
  "$CMAKE_EXECUTABLE" --build "$CMAKE_BUILD_DIR" --parallel "$HOST_NPROC"
  "$FAM_STRIP" --strip-unneeded "$library"
else
  JNI_HIT=true
  echo "Reusing JNI $ANDROID_ABI"
fi
mark_time jni
"$BASE_DIR/tools/verify/elf.sh" "$library" "$ANDROID_ABI" > "$DYNAMIC_REPORT"
shasum -a 256 "$library" > "$CMAKE_BUILD_DIR/.checksums"
echo "$JNI_KEY" > "$CMAKE_BUILD_DIR/.inputs"
