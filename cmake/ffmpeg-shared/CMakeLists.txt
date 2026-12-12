cmake_minimum_required(VERSION 3.22)

project(ffmpeg_shared_wrapper C)

if(NOT DEFINED FFMPEG_STATIC_ROOT)
  message(FATAL_ERROR "FFMPEG_STATIC_ROOT must point to a static FFmpeg install root")
endif()

if(NOT EXISTS "${FFMPEG_STATIC_ROOT}/include")
  message(FATAL_ERROR "FFmpeg include directory is missing: ${FFMPEG_STATIC_ROOT}/include")
endif()

if(NOT DEFINED FFMPEG_SOURCE_DIR)
  message(FATAL_ERROR "FFMPEG_SOURCE_DIR must point to the configured FFmpeg source tree")
endif()

if(NOT EXISTS "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg.c")
  message(FATAL_ERROR "FFmpeg fftools source directory is missing: ${FFMPEG_SOURCE_DIR}/fftools")
endif()

if(NOT DEFINED FFMPEG_BUILD_DIR)
  message(FATAL_ERROR "FFMPEG_BUILD_DIR must point to the per-ABI FFmpeg build directory")
endif()

if(NOT EXISTS "${FFMPEG_BUILD_DIR}/config.h")
  message(FATAL_ERROR "FFmpeg generated config.h is missing: ${FFMPEG_BUILD_DIR}/config.h")
endif()

set(FFMPEG_STATIC_LIB_DIR "${FFMPEG_STATIC_ROOT}/lib")
set(FFMPEG_EXTERNAL_ARCHIVES)

if(DEFINED FFMPEG_EXTERNAL_ROOT)
  set(FFMPEG_EXTERNAL_LIB_DIR "${FFMPEG_EXTERNAL_ROOT}/lib")

  if(EXISTS "${FFMPEG_EXTERNAL_LIB_DIR}")
    file(GLOB FFMPEG_EXTERNAL_ARCHIVE_CANDIDATES
      "${FFMPEG_EXTERNAL_LIB_DIR}/*.a"
    )
    list(SORT FFMPEG_EXTERNAL_ARCHIVE_CANDIDATES)

    set(FFMPEG_EXTERNAL_ARCHIVE_ORDER
      libaom.a
      libdav1d.a
      libmp3lame.a
      libopus.a
      libtwolame.a
      libspeex.a
      libvpx.a
      libwebpdemux.a
      libwebpmux.a
      libwebp.a
      libsharpyuv.a
      libbluray.a
      libfreetype.a
      libfribidi.a
      libxml2.a
      libx264.a
      libx265.a
      libmbedtls.a
      libmbedx509.a
      libmbedcrypto.a
    )

    foreach(FFMPEG_EXTERNAL_ARCHIVE_NAME IN LISTS FFMPEG_EXTERNAL_ARCHIVE_ORDER)
      set(FFMPEG_EXTERNAL_ARCHIVE_PATH "${FFMPEG_EXTERNAL_LIB_DIR}/${FFMPEG_EXTERNAL_ARCHIVE_NAME}")
      if(EXISTS "${FFMPEG_EXTERNAL_ARCHIVE_PATH}")
        list(APPEND FFMPEG_EXTERNAL_ARCHIVES "${FFMPEG_EXTERNAL_ARCHIVE_PATH}")
        list(REMOVE_ITEM FFMPEG_EXTERNAL_ARCHIVE_CANDIDATES "${FFMPEG_EXTERNAL_ARCHIVE_PATH}")
      endif()
    endforeach()

    list(APPEND FFMPEG_EXTERNAL_ARCHIVES ${FFMPEG_EXTERNAL_ARCHIVE_CANDIDATES})
  endif()
endif()

set(FFMPEG_ARCHIVES
  "${FFMPEG_STATIC_LIB_DIR}/libavdevice.a"
  "${FFMPEG_STATIC_LIB_DIR}/libavfilter.a"
  "${FFMPEG_STATIC_LIB_DIR}/libavformat.a"
  "${FFMPEG_STATIC_LIB_DIR}/libavcodec.a"
  "${FFMPEG_STATIC_LIB_DIR}/libswresample.a"
  "${FFMPEG_STATIC_LIB_DIR}/libswscale.a"
  "${FFMPEG_STATIC_LIB_DIR}/libavutil.a"
)

foreach(FFMPEG_ARCHIVE IN LISTS FFMPEG_ARCHIVES)
  if(NOT EXISTS "${FFMPEG_ARCHIVE}")
    message(FATAL_ERROR "FFmpeg static archive is missing: ${FFMPEG_ARCHIVE}")
  endif()
endforeach()

include(cli/FFmpegCli.cmake)

add_library(ffmpeg SHARED
  ffmpeg_wrapper.c
  ffmpeg_android_jni.c
  output_capture.c
  ${FFMPEG_CLI_SOURCES}
)

# Keep assertion messages and compiler metadata independent of the host path.
get_filename_component(repository_root "${CMAKE_CURRENT_SOURCE_DIR}/../.." REALPATH)
target_compile_options(ffmpeg PRIVATE "-ffile-prefix-map=${repository_root}=.")
# On macOS, CMake can write /tmp or /var into compile commands after realpath
# resolved the project to /private/tmp or /private/var.
if(CMAKE_HOST_APPLE AND repository_root MATCHES "^/private/(tmp|var)/")
  string(REGEX REPLACE "^/private" "" short_root "${repository_root}")
  target_compile_options(ffmpeg PRIVATE "-ffile-prefix-map=${short_root}=.")
endif()

if(DEFINED FFMPEG_OUTPUT_DIR)
  set_target_properties(ffmpeg PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${FFMPEG_OUTPUT_DIR}"
  )
endif()

target_include_directories(ffmpeg PRIVATE
  "${CMAKE_CURRENT_BINARY_DIR}"
  "${FFMPEG_STATIC_ROOT}/include"
  "${FFMPEG_BUILD_DIR}"
  "${FFMPEG_BUILD_DIR}/libavutil"
  "${FFMPEG_BUILD_DIR}/fftools"
  "${FFMPEG_SOURCE_DIR}"
  "${FFMPEG_SOURCE_DIR}/compat/stdbit"
  "${FFMPEG_SOURCE_DIR}/fftools"
)

set_property(TARGET ffmpeg APPEND PROPERTY LINK_DEPENDS ${FFMPEG_ARCHIVES} ${FFMPEG_EXTERNAL_ARCHIVES})

# AArch64 NEON code addresses FFT tables directly. Bind references to this
# library's own definitions so lld can resolve them at link time.
if(ANDROID_ABI STREQUAL "arm64-v8a" AND FFMPEG_ASM_MODE STREQUAL "on")
  target_link_options(ffmpeg PRIVATE "-Wl,-Bsymbolic")
endif()

target_link_options(ffmpeg PRIVATE "-Wl,-z,max-page-size=16384")

# Only the isolated link analysis sets these. The published SDK retains all
# archive members, including public functions unreferenced by our own bridge.
if(DEFINED FFMPEG_LINK_MAP)
  target_link_options(ffmpeg PRIVATE "-Wl,-Map,${FFMPEG_LINK_MAP}")
endif()
if(DEFINED FFMPEG_ANALYSIS_ROOTS)
  if(NOT DEFINED FFMPEG_LINK_MAP)
    message(FATAL_ERROR "Selective linking is only available during link analysis")
  endif()
  file(STRINGS "${FFMPEG_ANALYSIS_ROOTS}" roots)
  foreach(symbol IN LISTS roots)
    if(NOT symbol MATCHES "^[a-zA-Z_][a-zA-Z_0-9]*$")
      message(FATAL_ERROR "Invalid root symbol: ${symbol}")
    endif()
    target_link_options(ffmpeg PRIVATE "-Wl,--undefined=${symbol}")
  endforeach()
  target_link_libraries(ffmpeg PRIVATE "-Wl,--start-group"
    ${FFMPEG_ARCHIVES} ${FFMPEG_EXTERNAL_ARCHIVES} "-Wl,--end-group")
else()
  target_link_options(ffmpeg PRIVATE
    "-Wl,--whole-archive" ${FFMPEG_ARCHIVES} ${FFMPEG_EXTERNAL_ARCHIVES} "-Wl,--no-whole-archive")
endif()

target_link_libraries(ffmpeg PRIVATE
  android
  log
  mediandk
  c++_static
  c++abi
  z
  m
  atomic
)

if(FFMPEG_THIN_LTO)
  target_compile_options(ffmpeg PRIVATE -flto=thin)
  target_link_options(ffmpeg PRIVATE -flto=thin)
endif()

if(FFMPEG_COMPACT_JNI)
  set(exports "${CMAKE_CURRENT_SOURCE_DIR}/exports.map")
  set_property(TARGET ffmpeg APPEND PROPERTY LINK_DEPENDS "${exports}")
  target_link_options(ffmpeg PRIVATE
    "-Wl,--version-script=${exports}" "-Wl,--gc-sections" "-Wl,--icf=safe")
endif()
