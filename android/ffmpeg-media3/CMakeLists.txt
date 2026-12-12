cmake_minimum_required(VERSION 3.22)
project(ffmpeg_media3 LANGUAGES CXX)

# Only the core SDK packages this imported library.
add_library(ffmpeg SHARED IMPORTED)
set_target_properties(ffmpeg PROPERTIES
    IMPORTED_LOCATION "${CORE_LIBRARY}"
    INTERFACE_INCLUDE_DIRECTORIES "${CORE_HEADERS}")

add_library(ffmpeg_media3 SHARED
    src/main/cpp/audio_decoder.cc
    src/main/cpp/video_decoder.cc)
target_compile_features(ffmpeg_media3 PRIVATE cxx_std_17)
target_link_options(ffmpeg_media3 PRIVATE "-Wl,-z,max-page-size=16384" "-Wl,--no-undefined")
target_link_libraries(ffmpeg_media3 PRIVATE ffmpeg android log dl)
