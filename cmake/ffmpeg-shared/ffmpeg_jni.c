#include <jni.h>
#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <android/log.h>

#include "libavutil/log.h"

const char *ffmpeg_android_wrapper_version(void);
int ffmpeg_android_cli_main(int argc, char **argv);

#define FFMPEG_JNI_TAG "FFmpegJNI"
#define FFMPEG_JNI_EINVAL (-22)
#define FFMPEG_JNI_ENOMEM (-12)

typedef struct FFmpegLogBuffer {
  char *data;
  size_t length;
  size_t capacity;
  int print_prefix;
} FFmpegLogBuffer;

typedef struct FFmpegOutputCapture {
  FFmpegLogBuffer buffer;
  int saved_stdout;
  int saved_stderr;
  int read_fd;
  int write_fd;
  pthread_t reader_thread;
  int reader_started;
} FFmpegOutputCapture;

static FFmpegLogBuffer *active_log_buffer;

JNIEXPORT jstring JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_version(JNIEnv *env, jclass clazz) {
  (void) clazz;
  return (*env)->NewStringUTF(env, ffmpeg_android_wrapper_version());
}

static void release_cli_args(JNIEnv *env, jobjectArray java_args, char **argv, jsize argc) {
  if (argv == NULL) {
    return;
  }

  for (jsize index = 0; index < argc; ++index) {
    if (argv[index + 1] == NULL) {
      continue;
    }

    jstring arg = (jstring) (*env)->GetObjectArrayElement(env, java_args, index);
    if (arg != NULL) {
      (*env)->ReleaseStringUTFChars(env, arg, argv[index + 1]);
      (*env)->DeleteLocalRef(env, arg);
    }
  }

  free(argv);
}

static int append_log_text(FFmpegLogBuffer *buffer, const char *text) {
  if (buffer == NULL || text == NULL) {
    return 0;
  }

  const size_t text_length = strlen(text);
  if (text_length == 0) {
    return 0;
  }

  const size_t required = buffer->length + text_length + 1;
  if (required > buffer->capacity) {
    size_t next_capacity = buffer->capacity == 0 ? 4096 : buffer->capacity;
    while (next_capacity < required) {
      next_capacity *= 2;
    }

    char *next_data = realloc(buffer->data, next_capacity);
    if (next_data == NULL) {
      return FFMPEG_JNI_ENOMEM;
    }

    buffer->data = next_data;
    buffer->capacity = next_capacity;
  }

  memcpy(buffer->data + buffer->length, text, text_length);
  buffer->length += text_length;
  buffer->data[buffer->length] = '\0';
  return 0;
}

static void ffmpeg_android_log_callback(void *ptr, int level, const char *fmt, va_list vl) {
  if (level > av_log_get_level()) {
    return;
  }

  char line[2048];
  av_log_format_line2(ptr, level, fmt, vl, line, sizeof(line),
                      active_log_buffer == NULL ? NULL : &active_log_buffer->print_prefix);

  if (active_log_buffer != NULL) {
    append_log_text(active_log_buffer, line);
  }

  if (level <= AV_LOG_ERROR) {
    __android_log_write(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, line);
  } else if (level <= AV_LOG_WARNING) {
    __android_log_write(ANDROID_LOG_WARN, FFMPEG_JNI_TAG, line);
  } else {
    __android_log_write(ANDROID_LOG_INFO, FFMPEG_JNI_TAG, line);
  }
}

static void *read_output_pipe(void *arg) {
  FFmpegOutputCapture *capture = (FFmpegOutputCapture *) arg;
  char chunk[4096];

  for (;;) {
    ssize_t bytes_read = read(capture->read_fd, chunk, sizeof(chunk) - 1);
    if (bytes_read <= 0) {
      break;
    }

    chunk[bytes_read] = '\0';
    append_log_text(&capture->buffer, chunk);
  }

  close(capture->read_fd);
  capture->read_fd = -1;
  return NULL;
}

static int start_output_capture(FFmpegOutputCapture *capture) {
  int pipe_fds[2] = {-1, -1};

  memset(capture, 0, sizeof(*capture));
  capture->saved_stdout = -1;
  capture->saved_stderr = -1;
  capture->read_fd = -1;
  capture->write_fd = -1;

  fflush(NULL);

  if (pipe(pipe_fds) != 0) {
    return -errno;
  }

  capture->read_fd = pipe_fds[0];
  capture->write_fd = pipe_fds[1];
  capture->saved_stdout = dup(STDOUT_FILENO);
  capture->saved_stderr = dup(STDERR_FILENO);

  if (capture->saved_stdout < 0 || capture->saved_stderr < 0) {
    return -errno;
  }

  if (pthread_create(&capture->reader_thread, NULL, read_output_pipe, capture) != 0) {
    return FFMPEG_JNI_ENOMEM;
  }
  capture->reader_started = 1;

  if (dup2(capture->write_fd, STDOUT_FILENO) < 0 ||
      dup2(capture->write_fd, STDERR_FILENO) < 0) {
    return -errno;
  }

  close(capture->write_fd);
  capture->write_fd = -1;
  return 0;
}

static void stop_output_capture(FFmpegOutputCapture *capture) {
  fflush(NULL);

  if (capture->saved_stdout >= 0) {
    dup2(capture->saved_stdout, STDOUT_FILENO);
    close(capture->saved_stdout);
    capture->saved_stdout = -1;
  }

  if (capture->saved_stderr >= 0) {
    dup2(capture->saved_stderr, STDERR_FILENO);
    close(capture->saved_stderr);
    capture->saved_stderr = -1;
  }

  if (capture->write_fd >= 0) {
    close(capture->write_fd);
    capture->write_fd = -1;
  }

  if (capture->reader_started) {
    pthread_join(capture->reader_thread, NULL);
    capture->reader_started = 0;
  } else if (capture->read_fd >= 0) {
    close(capture->read_fd);
    capture->read_fd = -1;
  }
}

static char **create_cli_args(JNIEnv *env, jobjectArray args, jsize *out_argc, jint *out_error) {
  if (args == NULL) {
    __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not be null");
    *out_error = FFMPEG_JNI_EINVAL;
    return NULL;
  }

  const jsize argc = (*env)->GetArrayLength(env, args);
  if (argc == 0) {
    __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not be empty");
    *out_error = FFMPEG_JNI_EINVAL;
    return NULL;
  }

  char **argv = calloc((size_t) argc + 2, sizeof(char *));
  if (argv == NULL) {
    *out_error = FFMPEG_JNI_ENOMEM;
    return NULL;
  }

  argv[0] = "ffmpeg";

  for (jsize index = 0; index < argc; ++index) {
    jstring arg = (jstring) (*env)->GetObjectArrayElement(env, args, index);
    if (arg == NULL) {
      release_cli_args(env, args, argv, index);
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not contain null");
      *out_error = FFMPEG_JNI_EINVAL;
      return NULL;
    }

    argv[index + 1] = (char *) (*env)->GetStringUTFChars(env, arg, NULL);
    (*env)->DeleteLocalRef(env, arg);

    if (argv[index + 1] == NULL) {
      release_cli_args(env, args, argv, index);
      *out_error = FFMPEG_JNI_ENOMEM;
      return NULL;
    }

    if (argv[index + 1][0] == '\0') {
      release_cli_args(env, args, argv, index + 1);
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not contain empty strings");
      *out_error = FFMPEG_JNI_EINVAL;
      return NULL;
    }

    if (index == 0 && strncmp(argv[index + 1], "ffmpeg", 6) == 0) {
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                          "execute args should not include the ffmpeg program name");
      release_cli_args(env, args, argv, index + 1);
      *out_error = FFMPEG_JNI_EINVAL;
      return NULL;
    }
  }

  *out_argc = argc;
  *out_error = 0;
  return argv;
}

static jobjectArray create_result(JNIEnv *env, jint exit_code, const char *output) {
  jclass string_class = (*env)->FindClass(env, "java/lang/String");
  if (string_class == NULL) {
    return NULL;
  }

  jobjectArray result = (*env)->NewObjectArray(env, 2, string_class, NULL);
  if (result == NULL) {
    return NULL;
  }

  char exit_code_text[32];
  snprintf(exit_code_text, sizeof(exit_code_text), "%d", exit_code);

  jstring exit_code_string = (*env)->NewStringUTF(env, exit_code_text);
  jstring output_string = (*env)->NewStringUTF(env, output == NULL ? "" : output);
  if (exit_code_string == NULL || output_string == NULL) {
    return result;
  }

  (*env)->SetObjectArrayElement(env, result, 0, exit_code_string);
  (*env)->SetObjectArrayElement(env, result, 1, output_string);
  (*env)->DeleteLocalRef(env, exit_code_string);
  (*env)->DeleteLocalRef(env, output_string);
  return result;
}

JNIEXPORT jint JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_execute(JNIEnv *env, jclass clazz, jobjectArray args) {
  (void) clazz;

  jsize argc = 0;
  jint error = 0;
  char **argv = create_cli_args(env, args, &argc, &error);
  if (argv == NULL) {
    return error;
  }

  __android_log_print(ANDROID_LOG_INFO, FFMPEG_JNI_TAG, "Executing FFmpeg command with %d args",
                      (int) argc);
  const int result = ffmpeg_android_cli_main((int) argc + 1, argv);
  release_cli_args(env, args, argv, argc);
  return result;
}

JNIEXPORT jobjectArray JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_executeForResult(JNIEnv *env, jclass clazz, jobjectArray args) {
  (void) clazz;

  jsize argc = 0;
  jint error = 0;
  char **argv = create_cli_args(env, args, &argc, &error);
  if (argv == NULL) {
    return create_result(env, error, "Invalid FFmpeg arguments");
  }

  FFmpegOutputCapture output_capture;
  const int capture_result = start_output_capture(&output_capture);
  if (capture_result < 0) {
    release_cli_args(env, args, argv, argc);
    return create_result(env, capture_result, "Unable to capture FFmpeg output");
  }

  const int result = ffmpeg_android_cli_main((int) argc + 1, argv);

  stop_output_capture(&output_capture);
  release_cli_args(env, args, argv, argc);

  jobjectArray java_result = create_result(env, result, output_capture.buffer.data);
  free(output_capture.buffer.data);
  return java_result;
}
