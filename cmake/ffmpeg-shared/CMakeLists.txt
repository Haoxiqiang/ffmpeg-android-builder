cmake_minimum_required(VERSION 3.22)

project(ffmpeg_shared_wrapper C)

if(NOT DEFINED FFMPEG_STATIC_ROOT)
  message(FATAL_ERROR "FFMPEG_STATIC_ROOT must point to a static FFmpeg install root")
endif()

if(NOT EXISTS "${FFMPEG_STATIC_ROOT}/include")
  message(FATAL_ERROR "FFmpeg include directory is missing: ${FFMPEG_STATIC_ROOT}/include")
endif()

set(FFMPEG_STATIC_LIB_DIR "${FFMPEG_STATIC_ROOT}/lib")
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

add_library(ffmpeg_jni SHARED ffmpeg_jni.c)

if(DEFINED FFMPEG_OUTPUT_DIR)
  set_target_properties(ffmpeg_jni PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${FFMPEG_OUTPUT_DIR}"
  )
endif()

target_include_directories(ffmpeg_jni PRIVATE
  "${FFMPEG_STATIC_ROOT}/include"
)

target_link_libraries(ffmpeg_jni PRIVATE
  ffmpeg
  log
)
