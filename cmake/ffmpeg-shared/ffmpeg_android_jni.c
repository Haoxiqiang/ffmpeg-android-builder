#include <jni.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <android/log.h>

#include "libavutil/log.h"

const char *ffmpeg_android_wrapper_version(void);
int ffmpeg_android_cli_main(int argc, char **argv);
void ffmpeg_android_cli_reset_state(void);
void ffmpeg_android_cli_cancel(void);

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
  FFmpegLogBuffer progress_line;
  int saved_stdout;
  int saved_stderr;
  int read_fd;
  int write_fd;
  pthread_t reader_thread;
  int reader_started;
} FFmpegOutputCapture;

static void ffmpeg_android_log_callback(void *ptr, int level, const char *fmt, va_list vl);

static FFmpegLogBuffer *active_log_buffer;
static pthread_mutex_t cli_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t callback_mutex = PTHREAD_MUTEX_INITIALIZER;
static JavaVM *java_vm;
static jobject log_callback;
static jmethodID log_callback_on_log;
static jobject progress_callback;
static jmethodID progress_callback_on_progress;
static volatile sig_atomic_t command_running;

JNIEXPORT jint JNICALL
JNI_OnLoad(JavaVM *vm, void *reserved) {
  (void) reserved;
  java_vm = vm;
  av_log_set_callback(ffmpeg_android_log_callback);
  return JNI_VERSION_1_6;
}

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

  if (java_vm != NULL) {
    JNIEnv *env = NULL;
    int detach_thread = 0;
    if ((*java_vm)->GetEnv(java_vm, (void **) &env, JNI_VERSION_1_6) != JNI_OK) {
      if ((*java_vm)->AttachCurrentThread(java_vm, &env, NULL) == JNI_OK) {
        detach_thread = 1;
      }
    }

    if (env != NULL) {
      pthread_mutex_lock(&callback_mutex);
      jobject callback = log_callback == NULL ? NULL : (*env)->NewLocalRef(env, log_callback);
      jmethodID on_log = log_callback_on_log;
      pthread_mutex_unlock(&callback_mutex);

      if (callback != NULL && on_log != NULL) {
        jstring message = (*env)->NewStringUTF(env, line);
        if (message != NULL) {
          (*env)->CallVoidMethod(env, callback, on_log, (jint) level, message);
          (*env)->DeleteLocalRef(env, message);
        }
        (*env)->DeleteLocalRef(env, callback);

        if ((*env)->ExceptionCheck(env)) {
          (*env)->ExceptionClear(env);
          __android_log_write(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                              "Exception thrown by FFmpeg log callback");
        }
      }
    }

    if (detach_thread) {
      (*java_vm)->DetachCurrentThread(java_vm);
    }
  }

  if (level <= AV_LOG_ERROR) {
    __android_log_write(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, line);
  } else if (level <= AV_LOG_WARNING) {
    __android_log_write(ANDROID_LOG_WARN, FFMPEG_JNI_TAG, line);
  } else {
    __android_log_write(ANDROID_LOG_INFO, FFMPEG_JNI_TAG, line);
  }
}

JNIEXPORT void JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_setLogCallback(JNIEnv *env, jclass clazz, jobject callback) {
  (void) clazz;

  jobject next_callback = NULL;
  jmethodID next_on_log = NULL;
  if (callback != NULL) {
    jclass callback_class = (*env)->GetObjectClass(env, callback);
    if (callback_class == NULL) {
      return;
    }

    next_on_log = (*env)->GetMethodID(env, callback_class, "onLog", "(ILjava/lang/String;)V");
    (*env)->DeleteLocalRef(env, callback_class);
    if (next_on_log == NULL) {
      return;
    }

    next_callback = (*env)->NewGlobalRef(env, callback);
    if (next_callback == NULL) {
      return;
    }
  }

  pthread_mutex_lock(&callback_mutex);
  jobject previous_callback = log_callback;
  log_callback = next_callback;
  log_callback_on_log = next_on_log;
  pthread_mutex_unlock(&callback_mutex);

  if (previous_callback != NULL) {
    (*env)->DeleteGlobalRef(env, previous_callback);
  }
}

JNIEXPORT void JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_setProgressCallback(JNIEnv *env, jclass clazz, jobject callback) {
  (void) clazz;

  jobject next_callback = NULL;
  jmethodID next_on_progress = NULL;
  if (callback != NULL) {
    jclass callback_class = (*env)->GetObjectClass(env, callback);
    if (callback_class == NULL) {
      return;
    }

    next_on_progress = (*env)->GetMethodID(env, callback_class, "onProgress",
                                           "(Ljava/lang/String;Ljava/lang/String;)V");
    (*env)->DeleteLocalRef(env, callback_class);
    if (next_on_progress == NULL) {
      return;
    }

    next_callback = (*env)->NewGlobalRef(env, callback);
    if (next_callback == NULL) {
      return;
    }
  }

  pthread_mutex_lock(&callback_mutex);
  jobject previous_callback = progress_callback;
  progress_callback = next_callback;
  progress_callback_on_progress = next_on_progress;
  pthread_mutex_unlock(&callback_mutex);

  if (previous_callback != NULL) {
    (*env)->DeleteGlobalRef(env, previous_callback);
  }
}

JNIEXPORT void JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_cancel(JNIEnv *env, jclass clazz) {
  (void) env;
  (void) clazz;

  if (command_running) {
    ffmpeg_android_cli_cancel();
  }
}

static void dispatch_progress(const char *key, const char *value) {
  if (java_vm == NULL || key == NULL || value == NULL) {
    return;
  }

  JNIEnv *env = NULL;
  int detach_thread = 0;
  if ((*java_vm)->GetEnv(java_vm, (void **) &env, JNI_VERSION_1_6) != JNI_OK) {
    if ((*java_vm)->AttachCurrentThread(java_vm, &env, NULL) == JNI_OK) {
      detach_thread = 1;
    }
  }

  if (env != NULL) {
    pthread_mutex_lock(&callback_mutex);
    jobject callback = progress_callback == NULL ? NULL : (*env)->NewLocalRef(env, progress_callback);
    jmethodID on_progress = progress_callback_on_progress;
    pthread_mutex_unlock(&callback_mutex);

    if (callback != NULL && on_progress != NULL) {
      jstring java_key = (*env)->NewStringUTF(env, key);
      jstring java_value = (*env)->NewStringUTF(env, value);
      if (java_key != NULL && java_value != NULL) {
        (*env)->CallVoidMethod(env, callback, on_progress, java_key, java_value);
      }
      if (java_key != NULL) {
        (*env)->DeleteLocalRef(env, java_key);
      }
      if (java_value != NULL) {
        (*env)->DeleteLocalRef(env, java_value);
      }
      (*env)->DeleteLocalRef(env, callback);

      if ((*env)->ExceptionCheck(env)) {
        (*env)->ExceptionClear(env);
        __android_log_write(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                            "Exception thrown by FFmpeg progress callback");
      }
    }
  }

  if (detach_thread) {
    (*java_vm)->DetachCurrentThread(java_vm);
  }
}

static void dispatch_progress_line(char *line) {
  char *separator = strchr(line, '=');
  if (separator == NULL || separator == line || separator[1] == '\0') {
    return;
  }

  *separator = '\0';
  dispatch_progress(line, separator + 1);
}

static void process_progress_text(FFmpegOutputCapture *capture, const char *text) {
  if (capture == NULL || text == NULL) {
    return;
  }

  for (const char *cursor = text; *cursor != '\0'; ++cursor) {
    if (*cursor == '\r') {
      continue;
    }

    if (*cursor == '\n') {
      if (capture->progress_line.length > 0) {
        dispatch_progress_line(capture->progress_line.data);
        capture->progress_line.length = 0;
        capture->progress_line.data[0] = '\0';
      }
      continue;
    }

    char next_char[2] = {*cursor, '\0'};
    append_log_text(&capture->progress_line, next_char);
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
    process_progress_text(capture, chunk);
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

  if (capture->progress_line.length > 0) {
    dispatch_progress_line(capture->progress_line.data);
  }

  free(capture->progress_line.data);
  capture->progress_line.data = NULL;
  capture->progress_line.length = 0;
  capture->progress_line.capacity = 0;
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
  pthread_mutex_lock(&cli_mutex);
  ffmpeg_android_cli_reset_state();
  command_running = 1;
  const int result = ffmpeg_android_cli_main((int) argc + 1, argv);
  command_running = 0;
  pthread_mutex_unlock(&cli_mutex);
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
  pthread_mutex_lock(&cli_mutex);
  const int capture_result = start_output_capture(&output_capture);
  if (capture_result < 0) {
    pthread_mutex_unlock(&cli_mutex);
    release_cli_args(env, args, argv, argc);
    return create_result(env, capture_result, "Unable to capture FFmpeg output");
  }

  active_log_buffer = &output_capture.buffer;
  ffmpeg_android_cli_reset_state();
  command_running = 1;
  const int result = ffmpeg_android_cli_main((int) argc + 1, argv);
  command_running = 0;
  active_log_buffer = NULL;

  stop_output_capture(&output_capture);
  pthread_mutex_unlock(&cli_mutex);
  release_cli_args(env, args, argv, argc);

  jobjectArray java_result = create_result(env, result, output_capture.buffer.data);
  free(output_capture.buffer.data);
  return java_result;
}
