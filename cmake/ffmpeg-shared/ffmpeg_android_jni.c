#include <errno.h>
#include <fcntl.h>
#include <jni.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <android/log.h>

#include "libavutil/log.h"
#include "cli/adapter.h"
#include "output_capture.h"

const char *ffmpeg_android_wrapper_version(void);
int ffmpeg_android_versions_match(void);
#define FFMPEG_JNI_TAG "FFmpegJNI"
#define FFMPEG_JNI_EINVAL (-22)
#define FFMPEG_JNI_ENOMEM (-12)

static void ffmpeg_android_log_callback(void *ptr, int level, const char *fmt, va_list vl);

static pthread_mutex_t callback_mutex = PTHREAD_MUTEX_INITIALIZER;
static JavaVM *java_vm;
static jobject log_callback;
static jmethodID log_callback_on_log;
static jobject progress_callback;
static jmethodID progress_callback_on_progress;

JNIEXPORT jint JNICALL
JNI_OnLoad(JavaVM *vm, void *reserved) {
  (void) reserved;
  if (!ffmpeg_android_versions_match()) {
    __android_log_write(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                        "FFmpeg runtime and JNI header versions differ");
    return JNI_ERR;
  }
  java_vm = vm;
  av_log_set_callback(ffmpeg_android_log_callback);
  return JNI_VERSION_1_6;
}

// Os.fcntlInt is unavailable before API 30. EAGAIN lets libavformat poll
// its interrupt callback while a document provider is waiting on a pipe.
JNIEXPORT jint JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_makeNonBlocking(JNIEnv *env, jclass clazz, jint fd) {
  (void) env;
  (void) clazz;
  int flags = fcntl(fd, F_GETFL);
  if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return errno;
  return 0;
}

JNIEXPORT jstring JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_version(JNIEnv *env, jclass clazz) {
  (void) clazz;
  return (*env)->NewStringUTF(env, ffmpeg_android_wrapper_version());
}

// Output can end in a partial UTF-8 sequence at either the line or capture
// limit. NewStringUTF requires valid modified UTF-8 and can abort in CheckJNI.
static jstring decode_utf8(JNIEnv *env, const char *text) {
  if ((*env)->PushLocalFrame(env, 4) < 0) return NULL;
  jstring result = NULL;
  jsize length = (jsize) strlen(text);
  jbyteArray bytes = (*env)->NewByteArray(env, length);
  if (!bytes) goto done;
  (*env)->SetByteArrayRegion(env, bytes, 0, length, (const jbyte *) text);
  if ((*env)->ExceptionCheck(env)) goto done;
  jclass string_class = (*env)->FindClass(env, "java/lang/String");
  if (!string_class) goto done;
  jmethodID init = (*env)->GetMethodID(env, string_class, "<init>", "([BLjava/lang/String;)V");
  if (!init) goto done;
  jstring charset = (*env)->NewStringUTF(env, "UTF-8");
  if (charset) {
    result = (jstring) (*env)->NewObject(env, string_class, init, bytes, charset);
  }
done:
  return (jstring) (*env)->PopLocalFrame(env, result);
}

static void release_cli_args(char **argv, jsize argc) {
  for (jsize index = 0; index < argc; ++index) {
    free(argv[index + 1]);
  }
  free(argv);
}

static void ffmpeg_android_log_callback(void *ptr, int level, const char *fmt, va_list vl) {
  if (level > av_log_get_level()) {
    return;
  }

  char line[2048];
  capture_log_line(ptr, level, fmt, vl, line, sizeof(line));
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
        jstring message = decode_utf8(env, line);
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
Java_com_haoxiqiang_ffmpeg_FFmpeg_registerLogCallback(JNIEnv *env, jclass clazz, jobject callback) {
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
Java_com_haoxiqiang_ffmpeg_FFmpeg_registerProgressCallback(JNIEnv *env, jclass clazz, jobject callback) {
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
Java_com_haoxiqiang_ffmpeg_FFmpeg_prepareCommand(JNIEnv *env, jclass clazz) {
  ffmpeg_android_cli_reset_state();
  av_log_set_callback(ffmpeg_android_log_callback);
}

JNIEXPORT void JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_cancelCommand(JNIEnv *env, jclass clazz) {
  ffmpeg_android_cli_cancel();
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
      jstring java_key = decode_utf8(env, key);
      jstring java_value = java_key ? decode_utf8(env, value) : NULL;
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
      release_cli_args(argv, index);
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not contain null");
      *out_error = FFMPEG_JNI_EINVAL;
      return NULL;
    }

    const char *text = (*env)->GetStringUTFChars(env, arg, NULL);
    if (text != NULL) {
      argv[index + 1] = strdup(text);
      (*env)->ReleaseStringUTFChars(env, arg, text);
    }
    (*env)->DeleteLocalRef(env, arg);

    if (argv[index + 1] == NULL) {
      release_cli_args(argv, index);
      *out_error = FFMPEG_JNI_ENOMEM;
      return NULL;
    }

    if (argv[index + 1][0] == '\0') {
      release_cli_args(argv, index + 1);
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not contain empty strings");
      *out_error = FFMPEG_JNI_EINVAL;
      return NULL;
    }

    if (index == 0 && strncmp(argv[index + 1], "ffmpeg", 6) == 0) {
      __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                          "execute args should not include the ffmpeg program name");
      release_cli_args(argv, index + 1);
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
  jstring output_string = exit_code_string ? decode_utf8(env, output == NULL ? "" : output) : NULL;
  if (exit_code_string == NULL || output_string == NULL) {
    return result;
  }

  (*env)->SetObjectArrayElement(env, result, 0, exit_code_string);
  (*env)->SetObjectArrayElement(env, result, 1, output_string);
  (*env)->DeleteLocalRef(env, exit_code_string);
  (*env)->DeleteLocalRef(env, output_string);
  return result;
}

static int run_cli(jsize argc, char **argv) {
  const int result = ffmpeg_android_cli_main((int) argc + 1, argv);
  // -report and help commands temporarily replace the process-wide callback.
  av_log_set_callback(ffmpeg_android_log_callback);
  ffmpeg_android_cli_finish();
  return result;
}

JNIEXPORT jint JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_executeCommand(JNIEnv *env, jclass clazz, jobjectArray args) {
  (void) clazz;

  jsize argc = 0;
  jint error = 0;
  char **argv = create_cli_args(env, args, &argc, &error);
  if (argv == NULL) {
    return error;
  }

  __android_log_print(ANDROID_LOG_INFO, FFMPEG_JNI_TAG, "Executing FFmpeg command with %d args",
                      (int) argc);
  const int result = run_cli(argc, argv);
  release_cli_args(argv, argc);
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
  const int capture_result = start_output_capture(&output_capture, dispatch_progress);
  if (capture_result < 0) {
    stop_output_capture(&output_capture);
    free(output_capture.buffer.data);
    release_cli_args(argv, argc);
    return create_result(env, capture_result, "Unable to capture FFmpeg output");
  }

  const int result = run_cli(argc, argv);

  stop_output_capture(&output_capture);
  release_cli_args(argv, argc);

  jobjectArray java_result = create_result(env, result, output_capture.buffer.data);
  free(output_capture.buffer.data);
  return java_result;
}
