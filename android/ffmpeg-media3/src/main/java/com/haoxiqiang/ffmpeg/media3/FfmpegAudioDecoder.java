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

import android.os.Trace;
import androidx.annotation.Nullable;
import androidx.media3.common.Format;
import androidx.media3.common.util.Assertions;
import androidx.media3.decoder.DecoderInputBuffer;
import androidx.media3.decoder.SimpleDecoder;
import androidx.media3.decoder.SimpleDecoderOutputBuffer;
import java.nio.ByteBuffer;

/** FFmpeg audio decoder. */
/* package */ final class FfmpegAudioDecoder
    extends SimpleDecoder<DecoderInputBuffer, SimpleDecoderOutputBuffer, FfmpegDecoderException> {

  // AAC-LC normally yields one 1024-sample frame per access unit.
  private static final int PCM_BUFFER_BYTES = 64 * 1024;

  private long nativeContext;
  private volatile int channelCount;
  private volatile int sampleRate;

  FfmpegAudioDecoder(Format format, int inputCount, int outputCount, int initialInputBufferSize)
      throws FfmpegDecoderException {
    super(new DecoderInputBuffer[inputCount], new SimpleDecoderOutputBuffer[outputCount]);
    // SimpleDecoder starts its worker in the superclass constructor.
    boolean initialized = false;
    try {
      if (!FfmpegLibrary.isAvailable()) {
        throw new FfmpegDecoderException("Failed to load FFmpeg libraries");
      }
      nativeContext = ffmpegInitialize(format.initializationData.get(0));
      if (nativeContext == 0) {
        throw new FfmpegDecoderException("Unable to initialize AAC-LC decoder");
      }
      setInitialInputBufferSize(initialInputBufferSize);
      initialized = true;
    } finally {
      if (!initialized) {
        release();
      }
    }
  }

  @Override
  public String getName() {
    return "ffmpeg" + FfmpegLibrary.getVersion() + "-aac";
  }

  @Override
  protected DecoderInputBuffer createInputBuffer() {
    return new DecoderInputBuffer(
        DecoderInputBuffer.BUFFER_REPLACEMENT_MODE_DIRECT,
        FfmpegLibrary.getInputBufferPaddingSize());
  }

  @Override
  protected SimpleDecoderOutputBuffer createOutputBuffer() {
    return new SimpleDecoderOutputBuffer(this::releaseOutputBuffer);
  }

  @Override
  protected FfmpegDecoderException createUnexpectedDecodeException(Throwable error) {
    return new FfmpegDecoderException("Unexpected decode error", error);
  }

  @Override
  @Nullable
  protected FfmpegDecoderException decode(
      DecoderInputBuffer inputBuffer, SimpleDecoderOutputBuffer outputBuffer, boolean reset) {
    ByteBuffer input = Assertions.checkNotNull(inputBuffer.data);
    ByteBuffer pcm = outputBuffer.init(inputBuffer.timeUs, PCM_BUFFER_BYTES);
    int result;
    Trace.beginSection("ffmpeg.decodeAAC");
    try {
      result = ffmpegDecode(nativeContext, input, input.position(), input.remaining(), pcm, reset);
    } finally {
      Trace.endSection();
    }
    if (result < 0) {
      return new FfmpegDecoderException("AAC decode failed: " + result);
    }
    if (result == 0) {
      outputBuffer.shouldBeSkipped = true;
      return null;
    }
    channelCount = ffmpegGetChannelCount(nativeContext);
    sampleRate = ffmpegGetSampleRate(nativeContext);
    pcm.position(0);
    pcm.limit(result);
    return null;
  }

  @Override
  public void release() {
    super.release();
    if (nativeContext != 0) {
      ffmpegRelease(nativeContext);
      nativeContext = 0;
    }
  }

  int getChannelCount() {
    return channelCount;
  }

  int getSampleRate() {
    return sampleRate;
  }

  private static native long ffmpegInitialize(byte[] extraData);
  private static native int ffmpegDecode(
      long context, ByteBuffer input, int offset, int size, ByteBuffer pcm, boolean reset);
  private static native int ffmpegGetChannelCount(long context);
  private static native int ffmpegGetSampleRate(long context);
  private static native void ffmpegRelease(long context);
}
