#!/usr/bin/env bash

# The root of the project
export BASE_DIR="$( cd "$( dirname "$0" )" && pwd )"
export SCRIPTS_DIR=${BASE_DIR}/scripts
export SOURCES_DIR=${BASE_DIR}/sources
export BUILD_DIR=${BASE_DIR}/build
export OUTPUT_DIR=${BASE_DIR}/output
ORIGINAL_ARGUMENTS=("$@")

${SCRIPTS_DIR}/check-host-machine.sh || exit 1

source ${SCRIPTS_DIR}/export-host-variables.sh
source ${SCRIPTS_DIR}/parse-arguments.sh "${ORIGINAL_ARGUMENTS[@]}"

"${BASE_DIR}/ffmpeg-android-maker-static.sh" "${ORIGINAL_ARGUMENTS[@]}" || exit 1

FFMPEG_MERGE_JNI=false
if [ "$FFMPEG_BUILD_PROFILE" = "cloak-remux" ] || [ "$FFMPEG_BUILD_PROFILE" = "cloak-remux-min" ]; then
  FFMPEG_MERGE_JNI=true
fi

FFMPEG_MAIN_SOURCE=$(find "${SOURCES_DIR}/ffmpeg" -maxdepth 4 -type f -path '*/fftools/ffmpeg.c' | head -n 1)
if [[ -z "${FFMPEG_MAIN_SOURCE}" ]]; then
  echo "FFmpeg source directory is missing after static build: ${SOURCES_DIR}/ffmpeg"
  exit 1
fi
FFMPEG_SOURCE_DIR=$(cd "$(dirname "${FFMPEG_MAIN_SOURCE}")/.." && pwd)

rm -rf "${OUTPUT_DIR}/android"

for ABI in ${FFMPEG_ABIS_TO_BUILD[@]}
do
  STATIC_ROOT=${BUILD_DIR}/ffmpeg-static/${ABI}
  FFMPEG_BUILD_DIR=${BUILD_DIR}/ffmpeg-static/build/${ABI}
  CMAKE_BUILD_DIR=${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}
  CMAKE_OUTPUT_DIR=${OUTPUT_DIR}/android/${ABI}

  echo "Building CMake FFmpeg shared libraries for ABI: ${ABI}"

  "${CMAKE_EXECUTABLE}" \
    -S "${BASE_DIR}/cmake/ffmpeg-shared" \
    -B "${CMAKE_BUILD_DIR}" \
    -DCMAKE_TOOLCHAIN_FILE="${ANDROID_NDK_HOME}/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI="${ABI}" \
    -DANDROID_PLATFORM="android-${DESIRED_ANDROID_API_LEVEL}" \
    -DFFMPEG_STATIC_ROOT="${STATIC_ROOT}" \
    -DFFMPEG_SOURCE_DIR="${FFMPEG_SOURCE_DIR}" \
    -DFFMPEG_BUILD_DIR="${FFMPEG_BUILD_DIR}" \
    -DFFMPEG_EXTERNAL_ROOT="${BUILD_DIR}/external/${ABI}" \
    -DFFMPEG_MERGE_JNI="${FFMPEG_MERGE_JNI}" \
    -DFFMPEG_OUTPUT_DIR="${CMAKE_OUTPUT_DIR}" || exit 1

  "${CMAKE_EXECUTABLE}" --build "${CMAKE_BUILD_DIR}" || exit 1

  CMAKE_SHARED_LIBRARIES=("${CMAKE_OUTPUT_DIR}/libffmpeg.so")
  if [ "$FFMPEG_MERGE_JNI" != true ]; then
    CMAKE_SHARED_LIBRARIES+=("${CMAKE_OUTPUT_DIR}/libffmpeg_jni.so")
  fi

  "${ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/${HOST_TAG}/bin/llvm-strip" \
    --strip-unneeded "${CMAKE_SHARED_LIBRARIES[@]}" || exit 1

  "${ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/${HOST_TAG}/bin/llvm-readelf" \
    --dynamic "${CMAKE_SHARED_LIBRARIES[@]}" \
    | grep 'TEXTREL\|NEEDED' > "${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}-dynamic.txt"

  if grep -q TEXTREL "${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}-dynamic.txt"; then
    echo "There are text relocations in CMake output files:"
    cat "${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}-dynamic.txt"
    exit 1
  fi

  if grep -q 'libav.*\.so' "${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}-dynamic.txt"; then
    echo "CMake output unexpectedly depends on split FFmpeg shared libraries:"
    cat "${BUILD_DIR}/cmake/ffmpeg-shared/${ABI}-dynamic.txt"
    exit 1
  fi
done
