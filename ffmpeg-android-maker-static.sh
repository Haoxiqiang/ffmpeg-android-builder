#!/usr/bin/env bash

# The root of the project
export BASE_DIR="$( cd "$( dirname "$0" )" && pwd )"
# Directory that contains source code for FFmpeg and its dependencies
export SOURCES_DIR=${BASE_DIR}/sources
# Directory to place build statistics
export STATS_DIR=${BASE_DIR}/stats
# Directory that contains helper scripts and component scripts
export SCRIPTS_DIR=${BASE_DIR}/scripts
# The directory to use by Android project
export OUTPUT_DIR=${BASE_DIR}/output

# Check the host machine for proper setup and fail fast otherwise
${SCRIPTS_DIR}/check-host-machine.sh || exit 1

BUILD_DIR=${BASE_DIR}/build
# Static FFmpeg install root. Per-ABI installs live under this directory.
export BUILD_DIR_FFMPEG_STATIC=$BUILD_DIR/ffmpeg-static
# External libraries are still installed into the common external root.
export BUILD_DIR_EXTERNAL=$BUILD_DIR/external

function prepareStaticOutput() {
  OUTPUT_STATIC_LIB=${OUTPUT_DIR}/static/lib/${ANDROID_ABI}
  mkdir -p ${OUTPUT_STATIC_LIB}
  cp ${BUILD_DIR_FFMPEG_STATIC}/${ANDROID_ABI}/lib/*.a ${OUTPUT_STATIC_LIB}

  OUTPUT_STATIC_HEADERS=${OUTPUT_DIR}/static/include/${ANDROID_ABI}
  mkdir -p ${OUTPUT_STATIC_HEADERS}
  cp -r ${BUILD_DIR_FFMPEG_STATIC}/${ANDROID_ABI}/include/* ${OUTPUT_STATIC_HEADERS}
}

function checkStaticTextRelocations() {
  TEXT_REL_STATS_FILE=${STATS_DIR}/text-relocations-static.txt

  if compgen -G "${BUILD_DIR_FFMPEG_STATIC}/${ANDROID_ABI}/lib/*.so" > /dev/null; then
    ${FAM_READELF} --dynamic ${BUILD_DIR_FFMPEG_STATIC}/${ANDROID_ABI}/lib/*.so | grep 'TEXTREL\|File' >> ${TEXT_REL_STATS_FILE}

    if grep -q TEXTREL ${TEXT_REL_STATS_FILE}; then
      echo "There are text relocations in output files:"
      cat ${TEXT_REL_STATS_FILE}
      exit 1
    fi
  else
    echo "No shared libraries produced by static FFmpeg build for ${ANDROID_ABI}" >> ${TEXT_REL_STATS_FILE}
  fi
}

# Clearing static and external outputs, keeping the existing shared build tree intact.
rm -rf ${BUILD_DIR_FFMPEG_STATIC}
rm -rf ${BUILD_DIR_EXTERNAL}
rm -rf ${OUTPUT_DIR}/static
mkdir -p ${STATS_DIR}
rm -f ${STATS_DIR}/text-relocations-static.txt

source ${SCRIPTS_DIR}/export-host-variables.sh
source ${SCRIPTS_DIR}/parse-arguments.sh

COMPONENTS_TO_BUILD=("${EXTERNAL_LIBRARIES[@]}" "ffmpeg")

for COMPONENT in ${COMPONENTS_TO_BUILD[@]}
do
  echo "Getting source code of the component: ${COMPONENT}"
  SOURCE_DIR_FOR_COMPONENT=${SOURCES_DIR}/${COMPONENT}

  mkdir -p ${SOURCE_DIR_FOR_COMPONENT}
  cd ${SOURCE_DIR_FOR_COMPONENT}

  source ${SCRIPTS_DIR}/${COMPONENT}/download.sh

  COMPONENT_SOURCES_DIR_VARIABLE=SOURCES_DIR_${COMPONENT}
  if [[ -z "${!COMPONENT_SOURCES_DIR_VARIABLE}" ]]; then
     export SOURCES_DIR_${COMPONENT}=${SOURCE_DIR_FOR_COMPONENT}
  fi

  cd ${BASE_DIR}
done

for ABI in ${FFMPEG_ABIS_TO_BUILD[@]}
do
  source ${SCRIPTS_DIR}/export-build-variables.sh ${ABI}

  for COMPONENT in ${EXTERNAL_LIBRARIES[@]}
  do
    echo "Building static dependency for ABI ${ANDROID_ABI}: ${COMPONENT}"
    COMPONENT_SOURCES_DIR_VARIABLE=SOURCES_DIR_${COMPONENT}

    cd ${!COMPONENT_SOURCES_DIR_VARIABLE}
    source ${SCRIPTS_DIR}/${COMPONENT}/build.sh || exit 1

    cd ${BASE_DIR}
  done

  echo "Building static FFmpeg for ABI: ${ANDROID_ABI}"
  cd ${SOURCES_DIR_ffmpeg}
  source ${SCRIPTS_DIR}/ffmpeg/build-static.sh || exit 1

  cd ${BASE_DIR}

  checkStaticTextRelocations || exit 1
  prepareStaticOutput
done
