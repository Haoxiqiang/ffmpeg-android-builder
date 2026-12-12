/*
 * Copyright (C) 2016 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
// Adapted from AndroidX Media3 1.8.0 ffmpeg_jni.cc for AAC-LC.
#include <jni.h>
#include <cstring>
#include <new>

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/avutil.h>
#include <libavutil/ffversion.h>
#include <libavutil/mem.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>
}

static_assert(LIBAVCODEC_VERSION_MAJOR == 63 && LIBAVUTIL_VERSION_MAJOR == 61 &&
              LIBSWRESAMPLE_VERSION_MAJOR == 7 && LIBSWSCALE_VERSION_MAJOR == 10,
              "The Media3 bridge requires FFmpeg 9.1 headers");

#define LIBRARY_FUNC(TYPE, NAME) \
  extern "C" JNIEXPORT TYPE JNICALL Java_com_haoxiqiang_ffmpeg_media3_FfmpegLibrary_##NAME
#define AUDIO_FUNC(TYPE, NAME) \
  extern "C" JNIEXPORT TYPE JNICALL Java_com_haoxiqiang_ffmpeg_media3_FfmpegAudioDecoder_##NAME

namespace {
// Each decoder belongs to a single SimpleDecoder worker. No CLI state is shared.
struct AudioDecoder {
  AVCodecContext* context = nullptr;
  AVPacket* packet = av_packet_alloc();
  AVFrame* frame = av_frame_alloc();
  SwrContext* swr = nullptr;
  int rate = 0;
  int channels = 0;
  int sampleFormat = AV_SAMPLE_FMT_NONE;

  ~AudioDecoder() {
    swr_free(&swr);
    av_frame_free(&frame);
    av_packet_free(&packet);
    avcodec_free_context(&context);
  }

  int convert(uint8_t* output, int space) {
    if (frame->ch_layout.nb_channels < 1 || frame->ch_layout.nb_channels > 2 ||
        frame->sample_rate <= 0 || frame->nb_samples <= 0) {
      return AVERROR_INVALIDDATA;
    }
    if (!swr) {
      rate = frame->sample_rate;
      channels = frame->ch_layout.nb_channels;
      sampleFormat = frame->format;
      int ret = swr_alloc_set_opts2(&swr, &frame->ch_layout, AV_SAMPLE_FMT_S16, rate,
                                     &frame->ch_layout, static_cast<AVSampleFormat>(sampleFormat),
                                     rate, 0, nullptr);
      if (ret < 0) return ret;
      ret = swr_init(swr);
      if (ret < 0) return ret;
    }
    // Media3 recreates the decoder on format changes. Do not write through an
    // old resampler if a malformed stream changes format inside an access unit.
    if (frame->sample_rate != rate || frame->ch_layout.nb_channels != channels ||
        frame->format != sampleFormat) {
      return AVERROR_INVALIDDATA;
    }
    const int bytesPerSample = channels * sizeof(int16_t);
    const int capacity = space / bytesPerSample;
    if (capacity < frame->nb_samples) return AVERROR(ENOSPC);
    int samples = swr_convert(swr, &output, capacity, frame->extended_data, frame->nb_samples);
    return samples < 0 ? samples : samples * bytesPerSample;
  }

  int decode(const uint8_t* data, int size, uint8_t* output, int capacity, bool reset) {
    if (reset) {
      avcodec_flush_buffers(context);
      swr_free(&swr);
    }
    // av_new_packet provides zero padding and a refcounted payload, independent
    // of Media3's reusable input buffer.
    int ret = av_new_packet(packet, size);
    if (ret < 0) return ret;
    memcpy(packet->data, data, size);
    ret = avcodec_send_packet(context, packet);
    av_packet_unref(packet);
    if (ret < 0) return ret;
    int written = 0;
    for (;;) {
      ret = avcodec_receive_frame(context, frame);
      if (ret == AVERROR(EAGAIN)) return written;
      if (ret < 0) return ret;
      ret = convert(output + written, capacity - written);
      av_frame_unref(frame);
      if (ret < 0) return ret;
      written += ret;
    }
  }
};
}  // namespace

extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM*, void*) {
  if (std::strcmp(av_version_info(), FFMPEG_VERSION) != 0 ||
      avcodec_version() != LIBAVCODEC_VERSION_INT || avutil_version() != LIBAVUTIL_VERSION_INT ||
      swresample_version() != LIBSWRESAMPLE_VERSION_INT || swscale_version() != LIBSWSCALE_VERSION_INT) {
    return JNI_ERR;
  }
  return JNI_VERSION_1_6;
}

LIBRARY_FUNC(jstring, ffmpegGetVersion)(JNIEnv* env, jclass) {
  return env->NewStringUTF(av_version_info());
}

LIBRARY_FUNC(jint, ffmpegGetInputBufferPaddingSize)(JNIEnv*, jclass) {
  return AV_INPUT_BUFFER_PADDING_SIZE;
}

LIBRARY_FUNC(jboolean, ffmpegHasDecoder)(JNIEnv* env, jclass, jstring codecName) {
  const char* name = env->GetStringUTFChars(codecName, nullptr);
  if (!name) return JNI_FALSE;
  const AVCodec* codec = avcodec_find_decoder_by_name(name);
  env->ReleaseStringUTFChars(codecName, name);
  return codec != nullptr;
}

AUDIO_FUNC(jlong, ffmpegInitialize)(JNIEnv* env, jclass, jbyteArray config) {
  const AVCodec* codec = avcodec_find_decoder_by_name("aac");
  const int size = env->GetArrayLength(config);
  if (!codec || size < 2 || size > 65536) return 0;
  auto* decoder = new (std::nothrow) AudioDecoder;
  if (!decoder) return 0;
  decoder->context = avcodec_alloc_context3(codec);
  AVCodecContext* context = decoder->context;
  if (!context || !decoder->packet || !decoder->frame) {
    delete decoder;
    return 0;
  }
  context->extradata_size = size;
  context->extradata = static_cast<uint8_t*>(av_mallocz(size + AV_INPUT_BUFFER_PADDING_SIZE));
  if (!context->extradata) {
    delete decoder;
    return 0;
  }
  env->GetByteArrayRegion(config, 0, size, reinterpret_cast<jbyte*>(context->extradata));
  if (env->ExceptionCheck() || avcodec_open2(context, codec, nullptr) < 0) {
    delete decoder;
    return 0;
  }
  return reinterpret_cast<jlong>(decoder);
}

AUDIO_FUNC(jint, ffmpegDecode)(JNIEnv* env, jclass, jlong handle, jobject input, jint offset,
                              jint size, jobject pcm, jboolean reset) {
  auto* source = static_cast<const uint8_t*>(env->GetDirectBufferAddress(input));
  auto* output = static_cast<uint8_t*>(env->GetDirectBufferAddress(pcm));
  const jlong capacity = env->GetDirectBufferCapacity(pcm);
  if (!handle || !source || !output || offset < 0 || size <= 0 ||
      size > env->GetDirectBufferCapacity(input) - offset || capacity <= 0 || capacity > INT32_MAX) {
    return AVERROR(EINVAL);
  }
  return reinterpret_cast<AudioDecoder*>(handle)->decode(source + offset, size, output,
                                                         static_cast<int>(capacity), reset);
}

AUDIO_FUNC(jint, ffmpegGetChannelCount)(JNIEnv*, jclass, jlong handle) {
  return reinterpret_cast<AudioDecoder*>(handle)->channels;
}

AUDIO_FUNC(jint, ffmpegGetSampleRate)(JNIEnv*, jclass, jlong handle) {
  return reinterpret_cast<AudioDecoder*>(handle)->rate;
}

AUDIO_FUNC(void, ffmpegRelease)(JNIEnv*, jclass, jlong handle) {
  delete reinterpret_cast<AudioDecoder*>(handle);
}
