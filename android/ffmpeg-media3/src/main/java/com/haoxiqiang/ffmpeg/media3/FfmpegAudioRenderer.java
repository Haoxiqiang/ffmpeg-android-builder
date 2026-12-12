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
// Adapted from AndroidX Media3 1.8.0 for the ffmpeg-android runtime.
package com.haoxiqiang.ffmpeg.media3;

import android.os.Handler;
import androidx.annotation.Nullable;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.util.Assertions;
import androidx.media3.common.util.TraceUtil;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.common.util.Util;
import androidx.media3.decoder.CryptoConfig;
import androidx.media3.exoplayer.audio.AudioRendererEventListener;
import androidx.media3.exoplayer.audio.AudioSink;
import androidx.media3.exoplayer.audio.DecoderAudioRenderer;

/** Decodes and renders audio using FFmpeg. */
@UnstableApi
public final class FfmpegAudioRenderer extends DecoderAudioRenderer<FfmpegAudioDecoder> {

  private static final String TAG = "FfmpegAudioRenderer";

  /** The number of input and output buffers. */
  private static final int NUM_BUFFERS = 16;

  /** The default input buffer size. */
  private static final int DEFAULT_INPUT_BUFFER_SIZE = 960 * 6;

  /**
   * Creates a new instance.
   *
   * @param eventHandler A handler to use when delivering events to {@code eventListener}. May be
   *     null if delivery of events is not required.
   * @param eventListener A listener of events. May be null if delivery of events is not required.
   * @param audioSink The sink to which audio will be output.
   */
  public FfmpegAudioRenderer(
      @Nullable Handler eventHandler,
      @Nullable AudioRendererEventListener eventListener,
      AudioSink audioSink) {
    super(eventHandler, eventListener, audioSink);
  }

  @Override
  public String getName() {
    return TAG;
  }

  @Override
  protected @C.FormatSupport int supportsFormatInternal(Format format) {
    if (!MimeTypes.isAudio(format.sampleMimeType)) {
      return C.FORMAT_UNSUPPORTED_TYPE;
    }
    if (format.cryptoType != C.CRYPTO_TYPE_NONE || format.drmInitData != null) {
      return C.FORMAT_UNSUPPORTED_DRM;
    }
    if (!MimeTypes.AUDIO_AAC.equals(format.sampleMimeType)
        || !FfmpegLibrary.supportsFormat(MimeTypes.AUDIO_AAC)
        || format.initializationData.isEmpty()
        || format.channelCount < 1 || format.channelCount > 2 || format.sampleRate <= 0) {
      return C.FORMAT_UNSUPPORTED_SUBTYPE;
    }
    // The first five bits of MPEG-4 AudioSpecificConfig identify AAC-LC (2).
    byte[] config = format.initializationData.get(0);
    if (config.length < 2 || ((config[0] & 0xff) >> 3) != 2
        || !sinkSupportsFormat(Util.getPcmFormat(
            C.ENCODING_PCM_16BIT, format.channelCount, format.sampleRate))) {
      return C.FORMAT_UNSUPPORTED_SUBTYPE;
    }
    return C.FORMAT_HANDLED;
  }

  @Override
  public @AdaptiveSupport int supportsMixedMimeTypeAdaptation() {
    return ADAPTIVE_NOT_SEAMLESS;
  }

  /**
   * {@inheritDoc}
   *
   * @hide
   */
  @Override
  protected FfmpegAudioDecoder createDecoder(Format format, @Nullable CryptoConfig cryptoConfig)
      throws FfmpegDecoderException {
    TraceUtil.beginSection("createFfmpegAudioDecoder");
    try {
      int inputSize = format.maxInputSize > 0 ? format.maxInputSize : DEFAULT_INPUT_BUFFER_SIZE;
      return new FfmpegAudioDecoder(format, NUM_BUFFERS, NUM_BUFFERS, inputSize);
    } finally {
      TraceUtil.endSection();
    }
  }

  /**
   * {@inheritDoc}
   *
   * @hide
   */
  @Override
  protected Format getOutputFormat(FfmpegAudioDecoder decoder) {
    Assertions.checkNotNull(decoder);
    return new Format.Builder()
        .setSampleMimeType(MimeTypes.AUDIO_RAW)
        .setChannelCount(decoder.getChannelCount())
        .setSampleRate(decoder.getSampleRate())
        .setPcmEncoding(C.ENCODING_PCM_16BIT)
        .build();
  }
}
