/* Compile and link as an independent NDK client of libffmpeg.so. */
#include <libavcodec/avcodec.h>
#include <libavdevice/avdevice.h>
#include <libavfilter/avfilter.h>
#include <libavformat/avformat.h>
#include <libavutil/blowfish.h>
#include <libavutil/frame.h>
#include <libavutil/mem.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>

extern const char *ffmpeg_android_wrapper_version(void);

int check_ffmpeg_api(void) {
    AVCodecContext *codec = avcodec_alloc_context3(NULL);
    AVFormatContext *format = avformat_alloc_context();
    AVFilterGraph *graph = avfilter_graph_alloc();
    AVFrame *frame = av_frame_alloc();
    SwrContext *audio = swr_alloc();
    SwsContext *video = sws_alloc_context();
    /* Public API outside the CLI's typical static archive dependency graph. */
    AVBlowfish *cipher = av_blowfish_alloc();
    int ok = codec && format && graph && frame && audio && video && cipher &&
             avdevice_version() && ffmpeg_android_wrapper_version();
    av_free(cipher);
    sws_free_context(&video);
    swr_free(&audio);
    av_frame_free(&frame);
    avfilter_graph_free(&graph);
    avformat_free_context(format);
    avcodec_free_context(&codec);
    return ok;
}
