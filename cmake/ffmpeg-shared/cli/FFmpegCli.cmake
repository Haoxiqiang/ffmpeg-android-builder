# The adapter includes private FFTools implementation files from FFmpeg 9.1.
file(STRINGS "${FFMPEG_SOURCE_DIR}/libavutil/version.h" avutil_major
  REGEX "^#define +LIBAVUTIL_VERSION_MAJOR +61$")
if(NOT avutil_major)
  message(FATAL_ERROR "The Android CLI adapter requires FFmpeg 9.1 (libavutil 61)")
endif()
foreach(lib avutil avcodec avformat avdevice avfilter swscale swresample)
  foreach(header version.h version_major.h)
    set(relative_header "lib${lib}/${header}")
    set(source_header "${FFMPEG_SOURCE_DIR}/${relative_header}")
    set(installed_header "${FFMPEG_STATIC_ROOT}/include/${relative_header}")
    # The libavutil version_major.h file is an uninstalled Makefile stub.
    if(header STREQUAL "version_major.h" AND lib STREQUAL "avutil")
      continue()
    endif()
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
      "${source_header}" "${installed_header}")
    file(SHA256 "${source_header}" source_hash)
    file(SHA256 "${installed_header}" installed_hash)
    if(NOT source_hash STREQUAL installed_hash)
      message(FATAL_ERROR "FFmpeg source and installed ${relative_header} differ")
    endif()
  endforeach()
endforeach()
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
# Even explicit -stdin must not enter the overwrite prompt, which resets SIGINT.
string(REPLACE "void term_init(void)\n{" "void term_init(void)\n{ stdin_interaction = 0; return;"
  main_text "${main_text}")
# Move print_report's persistent state into adapter.c so a previous command
# cannot suppress progress events at the start of the next command.
set(report_state "static int64_t last_time = -1;\n    static int first_report = 1;")
string(FIND "${main_text}" "${report_state}" report_offset)
if(report_offset EQUAL -1)
  message(FATAL_ERROR "Unsupported FFmpeg print_report state")
endif()
string(REPLACE "${report_state}" "" main_text "${main_text}")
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
  cli/common.c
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
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tw_avio.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tw_buffer.c"
  "${FFMPEG_SOURCE_DIR}/fftools/textformat/tw_stdout.c"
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
