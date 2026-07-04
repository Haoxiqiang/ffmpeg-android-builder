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
    file(GLOB FFMPEG_EXTERNAL_ARCHIVES
      "${FFMPEG_EXTERNAL_LIB_DIR}/*.a"
    )
    list(SORT FFMPEG_EXTERNAL_ARCHIVES)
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

add_library(ffmpeg SHARED ffmpeg_wrapper.c)

if(DEFINED FFMPEG_OUTPUT_DIR)
  set_target_properties(ffmpeg PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${FFMPEG_OUTPUT_DIR}"
  )
endif()

target_include_directories(ffmpeg PRIVATE
  "${FFMPEG_STATIC_ROOT}/include"
)

target_link_options(ffmpeg PRIVATE
  "-Wl,-z,max-page-size=16384"
  "-Wl,--whole-archive"
  ${FFMPEG_ARCHIVES}
  ${FFMPEG_EXTERNAL_ARCHIVES}
  "-Wl,--no-whole-archive"
)

target_link_libraries(ffmpeg PRIVATE
  android
  log
  mediandk
  z
  m
  atomic
)

set(FFMPEG_CLI_SOURCES
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_dec.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_demux.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_enc.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_filter.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_hw.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_mux.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_mux_init.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_opt.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_sched.c"
  "${FFMPEG_SOURCE_DIR}/fftools/cmdutils.c"
  "${FFMPEG_SOURCE_DIR}/fftools/opt_common.c"
  "${FFMPEG_SOURCE_DIR}/fftools/sync_queue.c"
  "${FFMPEG_SOURCE_DIR}/fftools/thread_queue.c"
  "${FFMPEG_SOURCE_DIR}/fftools/graph/graphprint.c"
  "${FFMPEG_SOURCE_DIR}/fftools/resources/resman.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/avtextformat.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_compact.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_default.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_flat.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_ini.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_json.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_mermaid.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tf_xml.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tw_buffer.c"
  "${FFMPEG_BUILD_DIR}/fftools/resources/graph.css.c"
  "${FFMPEG_BUILD_DIR}/fftools/resources/graph.html.c"
)

add_library(ffmpeg_jni SHARED
  ffmpeg_jni.c
  ${FFMPEG_CLI_SOURCES}
)

if(DEFINED FFMPEG_OUTPUT_DIR)
  set_target_properties(ffmpeg_jni PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${FFMPEG_OUTPUT_DIR}"
  )
endif()

target_include_directories(ffmpeg_jni PRIVATE
  "${FFMPEG_BUILD_DIR}"
  "${FFMPEG_BUILD_DIR}/libavutil"
  "${FFMPEG_BUILD_DIR}/fftools"
  "${FFMPEG_SOURCE_DIR}"
  "${FFMPEG_SOURCE_DIR}/compat/stdbit"
  "${FFMPEG_SOURCE_DIR}/fftools"
  "${FFMPEG_STATIC_ROOT}/include"
)

set_source_files_properties("${FFMPEG_SOURCE_DIR}/fftools/ffmpeg.c" PROPERTIES
  COMPILE_DEFINITIONS "main=ffmpeg_android_cli_main"
)

target_link_libraries(ffmpeg_jni PRIVATE
  ffmpeg
  android
  log
  mediandk
  z
  m
  atomic
)
