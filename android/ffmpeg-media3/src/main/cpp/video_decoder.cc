#include <android/native_window_jni.h>
#include <dlfcn.h>
#include <cerrno>
#include <cstdint>
#include <cstring>

#include "rgba_copy.h"

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <libavutil/mem.h>
#include <libavutil/pixdesc.h>
#include <libswscale/swscale.h>
}

#define VIDEO_JNI(name) Java_com_haoxiqiang_ffmpeg_media3_FfmpegVideoDecoder_##name

namespace {

// ATrace is available from API 23. Keep the bridge loadable on API 21 and 22.
struct WindowTrace {
  using Enabled = bool (*)();
  using Begin = void (*)(const char*);
  using End = void (*)();
  Enabled enabled = reinterpret_cast<Enabled>(dlsym(RTLD_DEFAULT, "ATrace_isEnabled"));
  Begin begin = reinterpret_cast<Begin>(dlsym(RTLD_DEFAULT, "ATrace_beginSection"));
  End end = reinterpret_cast<End>(dlsym(RTLD_DEFAULT, "ATrace_endSection"));
};

// Only the decoding worker accesses this state. The render thread receives independent frame data.
struct Decoder {
  AVCodecContext* codec;
  AVPacket* packet;
  AVFrame* frame;
  SwsContext* scaler;
};

void destroy(Decoder* decoder) {
  sws_freeContext(decoder->scaler);
  av_frame_free(&decoder->frame);
  av_packet_free(&decoder->packet);
  avcodec_free_context(&decoder->codec);
  av_free(decoder);
}

bool configure(JNIEnv* env, Decoder* decoder, jbyteArray csd) {
  const AVCodec* codec = avcodec_find_decoder_by_name("h264");
  if (!codec) return false;
  decoder->codec = avcodec_alloc_context3(codec);
  decoder->packet = av_packet_alloc();
  decoder->frame = av_frame_alloc();
  AVCodecContext* context = decoder->codec;
  if (!context || !decoder->packet || !decoder->frame) return false;

  const int length = env->GetArrayLength(csd);
  if (length > 0) {
    context->extradata = static_cast<uint8_t*>(av_mallocz(
        static_cast<size_t>(length) + AV_INPUT_BUFFER_PADDING_SIZE));
    if (!context->extradata) return false;
    context->extradata_size = length;
    env->GetByteArrayRegion(csd, 0, length, reinterpret_cast<jbyte*>(context->extradata));
    if (env->ExceptionCheck()) return false;
  }
  context->pkt_timebase = {1, 1000000};
  context->thread_count = 2;
  return avcodec_open2(context, codec, nullptr) == 0;
}

}  // namespace

extern "C" JNIEXPORT jlong JNICALL VIDEO_JNI(nativeCreate)(JNIEnv* env, jclass, jbyteArray csd) {
  auto* decoder = static_cast<Decoder*>(av_mallocz(sizeof(Decoder)));
  if (!decoder) return 0;
  if (!configure(env, decoder, csd)) {
    destroy(decoder);
    return 0;
  }
  return reinterpret_cast<jlong>(decoder);
}

extern "C" JNIEXPORT jint JNICALL VIDEO_JNI(nativeSend)(
    JNIEnv* env, jclass, jlong handle, jobject input, jint offset, jint size, jlong pts) {
  auto* decoder = reinterpret_cast<Decoder*>(handle);
  if (!input) return avcodec_send_packet(decoder->codec, nullptr);
  auto* data = static_cast<uint8_t*>(env->GetDirectBufferAddress(input));
  if (!data || offset < 0 || size <= 0 ||
      static_cast<jlong>(offset) + size > env->GetDirectBufferCapacity(input)) {
    return AVERROR(EINVAL);
  }
  // FFmpeg may retain the packet during frame-threaded decode. Give it a
  // refcounted, zero-padded copy so Media3 can immediately recycle its input.
  AVPacket* packet = decoder->packet;
  int status = av_new_packet(packet, size);
  if (status < 0) return status;
  memcpy(packet->data, data + offset, size);
  packet->pts = pts;
  status = avcodec_send_packet(decoder->codec, packet);
  av_packet_unref(packet);
  return status;
}

extern "C" JNIEXPORT jint JNICALL VIDEO_JNI(nativeReceive)(
    JNIEnv* env, jclass, jlong handle, jlongArray info) {
  auto* decoder = reinterpret_cast<Decoder*>(handle);
  AVFrame* frame = decoder->frame;
  int status = avcodec_receive_frame(decoder->codec, frame);
  if (status == AVERROR(EAGAIN)) return 0;
  if (status == AVERROR_EOF) return 2;
  if (status < 0) return status;

  const AVPixFmtDescriptor* desc = av_pix_fmt_desc_get(static_cast<AVPixelFormat>(frame->format));
  if (!desc || desc->comp[0].depth != 8 || frame->color_trc == AVCOL_TRC_SMPTE2084 ||
      frame->color_trc == AVCOL_TRC_ARIB_STD_B67) {
    return AVERROR(ENOSYS);
  }
  const int64_t pts = frame->best_effort_timestamp != AV_NOPTS_VALUE
      ? frame->best_effort_timestamp : frame->pts;
  if (pts == AV_NOPTS_VALUE || frame->width <= 0 || frame->height <= 0 ||
      frame->width > (INT32_MAX - 63) / 4 ||
      rgba::stride(frame->width) > (INT32_MAX - 64) / frame->height) {
    return AVERROR_INVALIDDATA;
  }
  const int matrix = frame->colorspace == AVCOL_SPC_UNSPECIFIED
      ? (frame->height >= 720 ? SWS_CS_ITU709 : SWS_CS_ITU601)
      : static_cast<int>(frame->colorspace);
  const jlong metadata[] = {pts, frame->width, frame->height, matrix,
                            frame->color_range == AVCOL_RANGE_JPEG};
  env->SetLongArrayRegion(info, 0, 5, metadata);
  return 1;
}

// Keep frame ownership on the decoder worker. The renderer uploads this
// packed copy later, after FFmpeg has already reused its AVFrame.
extern "C" JNIEXPORT jint JNICALL VIDEO_JNI(nativeCopyYuv)(
    JNIEnv* env, jclass, jlong handle, jobject output) {
  AVFrame* frame = reinterpret_cast<Decoder*>(handle)->frame;
  if (frame->format != AV_PIX_FMT_YUV420P && frame->format != AV_PIX_FMT_YUVJ420P) {
    return AVERROR(ENOSYS);
  }
  auto* pixels = static_cast<uint8_t*>(env->GetDirectBufferAddress(output));
  jlong bytes = env->GetDirectBufferCapacity(output);
  if (!pixels || bytes < 0 || bytes > INT32_MAX) return AVERROR(EINVAL);
  return av_image_copy_to_buffer(pixels, static_cast<int>(bytes), frame->data, frame->linesize,
                                 AV_PIX_FMT_YUV420P, frame->width, frame->height, 1);
}

extern "C" JNIEXPORT jint JNICALL VIDEO_JNI(nativeConvert)(
    JNIEnv* env, jclass, jlong handle, jobject output) {
  auto* decoder = reinterpret_cast<Decoder*>(handle);
  AVFrame* frame = decoder->frame;
  auto* pixels = static_cast<uint8_t*>(env->GetDirectBufferAddress(output));
  const int stride = rgba::stride(frame->width);
  if (!pixels || env->GetDirectBufferCapacity(output) < stride * frame->height + 64) {
    return AVERROR(EINVAL);
  }
  decoder->scaler = sws_getCachedContext(decoder->scaler, frame->width, frame->height,
      static_cast<AVPixelFormat>(frame->format), frame->width, frame->height,
      AV_PIX_FMT_RGBA, SWS_BILINEAR, nullptr, nullptr, nullptr);
  if (!decoder->scaler) return AVERROR(ENOMEM);

  const int matrix = frame->colorspace == AVCOL_SPC_UNSPECIFIED
      ? (frame->height >= 720 ? SWS_CS_ITU709 : SWS_CS_ITU601)
      : static_cast<int>(frame->colorspace);
  const int* coefficients = sws_getCoefficients(matrix);
  int result = sws_setColorspaceDetails(decoder->scaler, coefficients,
      frame->color_range == AVCOL_RANGE_JPEG, coefficients, 1, 0, 1 << 16, 1 << 16);
  if (result < 0) return result;
  uint8_t* planes[4] = {pixels};
  const int strides[4] = {stride};
  result = sws_scale(decoder->scaler, frame->data, frame->linesize, 0, frame->height,
                     planes, strides);
  return result == frame->height ? 0 : AVERROR_INVALIDDATA;
}

extern "C" JNIEXPORT jint JNICALL VIDEO_JNI(nativeRender)(
    JNIEnv* env, jclass, jobject output, jint width, jint height, jint rotation, jobject surface) {
  auto* pixels = static_cast<uint8_t*>(env->GetDirectBufferAddress(output));
  if (!pixels || !rgba::fits(width, height, rotation, env->GetDirectBufferCapacity(output))) {
    return -EINVAL;
  }
  ANativeWindow* window = ANativeWindow_fromSurface(env, surface);
  if (!window) return -ENODEV;
  int status = 0;
  if (ANativeWindow_getWidth(window) != width || ANativeWindow_getHeight(window) != height ||
      ANativeWindow_getFormat(window) != WINDOW_FORMAT_RGBA_8888) {
    status = ANativeWindow_setBuffersGeometry(window, width, height, WINDOW_FORMAT_RGBA_8888);
  }
  ANativeWindow_Buffer buffer{};
  static const WindowTrace trace;
  const bool tracing = trace.enabled && trace.begin && trace.end && trace.enabled();
  if (status == 0) {
    if (tracing) trace.begin("ffmpeg.lockWindow");
    status = ANativeWindow_lock(window, &buffer, nullptr);
    if (tracing) trace.end();
  }
  if (status == 0) {
    if (buffer.width == width && buffer.height == height && buffer.stride >= width &&
        buffer.format == WINDOW_FORMAT_RGBA_8888 && buffer.bits &&
        static_cast<size_t>(buffer.stride) <= SIZE_MAX / 4 / height) {
      if (tracing) trace.begin(rotation == 0 ? "ffmpeg.copyRGBA" : "ffmpeg.rotateRGBA");
      rgba::copy(pixels, static_cast<uint8_t*>(buffer.bits), static_cast<size_t>(buffer.stride) * 4,
                 width, height, rotation);
      if (tracing) trace.end();
    } else {
      status = -EINVAL;
    }
    if (tracing) trace.begin("ffmpeg.unlockAndPost");
    int posted = ANativeWindow_unlockAndPost(window);
    if (tracing) trace.end();
    if (status == 0) status = posted;
  }
  ANativeWindow_release(window);
  return status;
}

extern "C" JNIEXPORT void JNICALL VIDEO_JNI(nativeFlush)(JNIEnv*, jclass, jlong handle) {
  auto* decoder = reinterpret_cast<Decoder*>(handle);
  av_frame_unref(decoder->frame);
  avcodec_flush_buffers(decoder->codec);
}

extern "C" JNIEXPORT void JNICALL VIDEO_JNI(nativeDestroy)(JNIEnv*, jclass, jlong handle) {
  destroy(reinterpret_cast<Decoder*>(handle));
}
