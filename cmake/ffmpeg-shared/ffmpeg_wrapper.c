#include <libavutil/avutil.h>

const char *ffmpeg_android_wrapper_version(void) {
  return av_version_info();
}
