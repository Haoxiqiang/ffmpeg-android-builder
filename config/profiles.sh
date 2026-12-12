#!/usr/bin/env bash
CLOAK_REMUX_BASE_CONFIGURATION_FLAGS=" --disable-autodetect --enable-small --enable-version3 --disable-doc --disable-htmlpages --disable-indev=android_camera"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS=" --disable-everything"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-protocol=file,pipe"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-demuxer=aac,ac3,eac3,h264,hevc,hls,m4v,mov,mp3,mpegts"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-muxer=ipod,mov,mp4"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-parser=aac,ac3,h264,hevc,mpegaudio"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-decoder=aac,ac3,eac3,h264,hevc,mp3"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-bsf=aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb"
