#include <jni.h>
#include <string.h>

#include <android/log.h>

const char *ffmpeg_android_wrapper_version(void);

#define FFMPEG_JNI_TAG "FFmpegJNI"
#define FFMPEG_JNI_ENOSYS (-38)

JNIEXPORT jstring JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_version(JNIEnv *env, jclass clazz) {
  (void) clazz;
  return (*env)->NewStringUTF(env, ffmpeg_android_wrapper_version());
}

JNIEXPORT jint JNICALL
Java_com_haoxiqiang_ffmpeg_FFmpeg_execute(JNIEnv *env, jclass clazz, jobjectArray args) {
  (void) clazz;

  if (args == NULL) {
    __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not be null");
    return FFMPEG_JNI_ENOSYS;
  }

  const jsize argc = (*env)->GetArrayLength(env, args);
  if (argc == 0) {
    __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG, "execute args must not be empty");
    return FFMPEG_JNI_ENOSYS;
  }

  for (jsize index = 0; index < argc; ++index) {
    jstring arg = (jstring) (*env)->GetObjectArrayElement(env, args, index);
    if (arg == NULL) {
      continue;
    }

    const char *arg_chars = (*env)->GetStringUTFChars(env, arg, NULL);
    if (arg_chars == NULL) {
      (*env)->DeleteLocalRef(env, arg);
      return FFMPEG_JNI_ENOSYS;
    }

    const int is_version_arg = strcmp(arg_chars, "-version") == 0 ||
                               strcmp(arg_chars, "--version") == 0;

    (*env)->ReleaseStringUTFChars(env, arg, arg_chars);
    (*env)->DeleteLocalRef(env, arg);

    if (is_version_arg) {
      __android_log_print(ANDROID_LOG_INFO, FFMPEG_JNI_TAG, "FFmpeg version: %s",
                          ffmpeg_android_wrapper_version());
      return 0;
    }
  }

  __android_log_print(ANDROID_LOG_ERROR, FFMPEG_JNI_TAG,
                      "Full FFmpeg CLI execution is not wired yet");
  return FFMPEG_JNI_ENOSYS;
}
