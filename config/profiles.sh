#!/usr/bin/env bash
CLOAK_REMUX_BASE_CONFIGURATION_FLAGS=" --disable-autodetect --enable-small --enable-version3 --disable-doc --disable-htmlpages --disable-indev=android_camera"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS=" --disable-everything --disable-network --enable-swresample"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-protocol=file,pipe,fd"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-demuxer=aac,ac3,eac3,h264,hevc,hls,m4v,matroska,mov,mp3,mpegts"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-muxer=ipod,mov,mp4"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-parser=aac,ac3,h264,hevc,mpegaudio,opus"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-decoder=aac,ac3,eac3,h264,hevc,mp3,opus"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-bsf=aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb,trim,side_data"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-encoder=aac"
CLOAK_REMUX_MIN_CONFIGURATION_FLAGS+=" --enable-filter=aresample,aformat,anull,atrim"

# Match FfmpegLibrary.getCodecName() and extractor.cc. FFmpeg component names
# differ from descriptor names (for example dts -> dca and mpeg -> mpegps).
video=h264,hevc,vp8,vp9,libdav1d,mpeg1video,mpeg2video,mpeg4,h263,h263p
video+=,msmpeg4v1,msmpeg4v2,msmpeg4v3,wmv1,wmv2,wmv3,vc1,rv10,rv20,rv30,rv40,flv,vp6,vp6f,vp6a,mjpeg
audio=aac,aac_latm,mp1,mp2,mp3float,ac3,eac3,dca,truehd,mlp,flac,alac,opus,vorbis,ape
audio+=,wmav1,wmav2,wmapro,wmalossless,wmavoice,ra_144,ra_288,cook,sipr,ralf,amrnb,amrwb,speex
demuxers=rm,asf,avi,flv,ape,dts,dtshd,mpegps,mpegts,mov,matroska,ogg,wav,aiff,ac3,eac3,aac,flac,mp3,wv
# libavformat/demux.c uses these probes inside PES/TS even though extractor.cc
# rejects raw streams as top-level inputs. MPEG-PS video can have no codec ID.
demuxers+=,mpegvideo,h264,hevc,m4v,av1,loas,truehd
parsers=aac,aac_latm,ac3,adx,amr,av1,cook,dca,flac,h263,h264,hevc,mjpeg,mlp,mpeg4video,mpegaudio,mpegvideo,opus,rv34,sipr,vc1,vorbis,vp8,vp9
QUETTA_TV_FLAGS=" --enable-small --disable-debug --disable-autodetect --disable-programs --disable-doc"
QUETTA_TV_FLAGS+=" --disable-avdevice --disable-avfilter --disable-network --disable-everything"
QUETTA_TV_FLAGS+=" --enable-decoder=$video,$audio,pcm_*,adpcm_* --enable-demuxer=$demuxers --enable-parser=$parsers"
QUETTA_TV_FLAGS+=" --enable-bsf=extract_extradata,aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb,mpeg4_unpack_bframes"
QUETTA_TV_FLAGS+=" --pkg-config-flags=--static --enable-zlib"
unset video audio demuxers parsers
