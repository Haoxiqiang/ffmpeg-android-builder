# Verified against FFmpeg 8.1.2. Other 8.x checkouts must also match this layout.
file(STRINGS "${FFMPEG_SOURCE_DIR}/libavutil/version.h" avutil_major
  REGEX "^#define +LIBAVUTIL_VERSION_MAJOR +60$")
if(NOT avutil_major)
  message(FATAL_ERROR "The Android CLI adapter requires FFmpeg 8.x (libavutil 60)")
endif()
file(READ "${FFMPEG_STATIC_ROOT}/include/libavutil/ffversion.h" installed_version)
file(READ "${FFMPEG_BUILD_DIR}/libavutil/ffversion.h" built_version)
if(NOT installed_version STREQUAL built_version)
  message(FATAL_ERROR "FFmpeg build and installed versions differ")
endif()

set(cli_main "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg.c")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${cli_main}")
file(READ "${cli_main}" main_text)
# Keep the Android process signal handlers intact. Use atomic interrupt flags
# because Session.cancel() can be called by another thread.
foreach(flag received_sigterm received_nb_signals)
  if(NOT main_text MATCHES "static volatile int ${flag} = 0")
    message(FATAL_ERROR "Unsupported FFmpeg interrupt state: ${flag}")
  endif()
  string(REPLACE "static volatile int ${flag}" "static atomic_int ${flag}" main_text "${main_text}")
endforeach()
if(NOT main_text MATCHES "void term_init[(]void[)]\n[{]")
  message(FATAL_ERROR "Unsupported FFmpeg terminal initialization")
endif()
string(REPLACE "void term_init(void)\n{" "void term_init(void)\n{ return;" main_text "${main_text}")
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/ffmpeg_android_main.inc"
  CONTENT "@main_text@" @ONLY)

set(FFMPEG_CLI_SOURCES
  cli/adapter.c
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_dec.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_demux.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_enc.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_filter.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_hw.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_mux.c"
  "${FFMPEG_SOURCE_DIR}/fftools/ffmpeg_mux_init.c"
  cli/options.c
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

set_source_files_properties(cli/adapter.c PROPERTIES
  COMPILE_DEFINITIONS "main=ffmpeg_android_cli_main"
)

foreach(source IN LISTS FFMPEG_CLI_SOURCES)
  if(IS_ABSOLUTE "${source}" AND NOT EXISTS "${source}")
    message(FATAL_ERROR "Unsupported or incomplete FFmpeg CLI build, missing ${source}")
  endif()
endforeach()
