#include <string.h>
#include <libavcodec/avcodec.h>
#include <libavdevice/avdevice.h>
#include <libavfilter/avfilter.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>
#include <libavutil/ffversion.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>

int ffmpeg_android_versions_match(void) {
  return strcmp(av_version_info(), FFMPEG_VERSION) == 0 &&
         avutil_version() == LIBAVUTIL_VERSION_INT &&
         avcodec_version() == LIBAVCODEC_VERSION_INT &&
         avdevice_version() == LIBAVDEVICE_VERSION_INT &&
         avfilter_version() == LIBAVFILTER_VERSION_INT &&
         avformat_version() == LIBAVFORMAT_VERSION_INT &&
         swresample_version() == LIBSWRESAMPLE_VERSION_INT &&
         swscale_version() == LIBSWSCALE_VERSION_INT;
}

const char *ffmpeg_android_wrapper_version(void) {
  return av_version_info();
}
