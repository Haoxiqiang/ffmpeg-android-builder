#pragma once

#include <pthread.h>
#include <stdarg.h>
#include <stddef.h>

typedef struct FFmpegLogBuffer {
  char *data;
  size_t length;
  size_t capacity;
  int print_prefix;
} FFmpegLogBuffer;

typedef void (*ProgressHandler)(const char *, const char *);

typedef struct FFmpegOutputCapture {
  ProgressHandler progress;
  FFmpegLogBuffer buffer;
  FFmpegLogBuffer progress_line;
  int saved_stdout;
  int saved_stderr;
  int read_fd;
  int write_fd;
  pthread_t reader_thread;
  int reader_started;
} FFmpegOutputCapture;

int start_output_capture(FFmpegOutputCapture *capture, ProgressHandler progress);
void stop_output_capture(FFmpegOutputCapture *capture);
void capture_log_line(void *ptr, int level, const char *fmt, va_list vl, char *line, int size);
