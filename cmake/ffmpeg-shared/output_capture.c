#include "output_capture.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "libavutil/log.h"

#define OUTPUT_LIMIT (1024 * 1024 + 1)

// FFmpeg worker threads and the pipe reader append to the same buffer.
static pthread_mutex_t buffer_mutex = PTHREAD_MUTEX_INITIALIZER;
static FFmpegLogBuffer *active_log_buffer;

static int append_log_text(FFmpegLogBuffer *buffer, const char *text, size_t limit) {
  if (buffer == NULL || text == NULL) {
    return 0;
  }

  size_t text_length = strnlen(text, limit - 1 - buffer->length);
  if (text_length == 0) {
    return 0;
  }

  const size_t required = buffer->length + text_length + 1;
  if (required > buffer->capacity) {
    size_t next_capacity = buffer->capacity == 0 ? 4096 : buffer->capacity;
    while (next_capacity < required) {
      next_capacity *= 2;
    }

    if (next_capacity > limit) next_capacity = limit;
    char *next_data = realloc(buffer->data, next_capacity);
    if (next_data == NULL) {
      return -ENOMEM;
    }

    buffer->data = next_data;
    buffer->capacity = next_capacity;
  }

  memcpy(buffer->data + buffer->length, text, text_length);
  buffer->length += text_length;
  buffer->data[buffer->length] = '\0';
  return 0;
}

void capture_log_line(void *ptr, int level, const char *fmt, va_list vl, char *line, int size) {
  int prefix = 1;
  pthread_mutex_lock(&buffer_mutex);
  av_log_format_line2(ptr, level, fmt, vl, line, size,
                      active_log_buffer ? &active_log_buffer->print_prefix : &prefix);
  append_log_text(active_log_buffer, line, OUTPUT_LIMIT);
  pthread_mutex_unlock(&buffer_mutex);
}

static void dispatch_progress_line(FFmpegOutputCapture *capture, char *line) {
  char *separator = strchr(line, '=');
  if (separator == NULL || separator == line || separator[1] == '\0') {
    return;
  }

  *separator = '\0';
  capture->progress(line, separator + 1);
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
        dispatch_progress_line(capture, capture->progress_line.data);
        capture->progress_line.length = 0;
        capture->progress_line.data[0] = '\0';
      }
      continue;
    }

    char next_char[2] = {*cursor, '\0'};
    append_log_text(&capture->progress_line, next_char, 8192);
  }
}

static void *read_output_pipe(void *arg) {
  FFmpegOutputCapture *capture = (FFmpegOutputCapture *) arg;
  char chunk[4096];

  for (;;) {
    ssize_t bytes_read = read(capture->read_fd, chunk, sizeof(chunk) - 1);
    if (bytes_read < 0 && errno == EINTR) continue;
    if (bytes_read <= 0) {
      break;
    }

    chunk[bytes_read] = '\0';
    pthread_mutex_lock(&buffer_mutex);
    append_log_text(&capture->buffer, chunk, OUTPUT_LIMIT);
    pthread_mutex_unlock(&buffer_mutex);
    process_progress_text(capture, chunk);
  }

  close(capture->read_fd);
  capture->read_fd = -1;
  return NULL;
}

static int redirect_fd(int fd, int target) {
  int result;
  do {
    result = dup2(fd, target);
  } while (result < 0 && errno == EINTR);
  return result;
}

int start_output_capture(FFmpegOutputCapture *capture, ProgressHandler progress) {
  int pipe_fds[2] = {-1, -1};

  memset(capture, 0, sizeof(*capture));
  capture->progress = progress;
  capture->saved_stdout = -1;
  capture->saved_stderr = -1;
  capture->read_fd = -1;
  capture->write_fd = -1;

  fflush(NULL);

  capture->saved_stdout = dup(STDOUT_FILENO);
  if (capture->saved_stdout < 0) return -errno;
  capture->saved_stderr = dup(STDERR_FILENO);
  if (capture->saved_stderr < 0) return -errno;

  if (pipe(pipe_fds) != 0) return -errno;
  capture->read_fd = pipe_fds[0];
  capture->write_fd = pipe_fds[1];
  capture->buffer.print_prefix = 1;

  int error = pthread_create(&capture->reader_thread, NULL, read_output_pipe, capture);
  if (error != 0) {
    return -error;
  }
  capture->reader_started = 1;

  if (redirect_fd(capture->write_fd, STDOUT_FILENO) < 0 ||
      redirect_fd(capture->write_fd, STDERR_FILENO) < 0) {
    return -errno;
  }

  close(capture->write_fd);
  capture->write_fd = -1;
  pthread_mutex_lock(&buffer_mutex);
  active_log_buffer = &capture->buffer;
  pthread_mutex_unlock(&buffer_mutex);
  return 0;
}

void stop_output_capture(FFmpegOutputCapture *capture) {
  pthread_mutex_lock(&buffer_mutex);
  active_log_buffer = NULL;
  pthread_mutex_unlock(&buffer_mutex);
  fflush(NULL);

  if (capture->saved_stdout >= 0) {
    redirect_fd(capture->saved_stdout, STDOUT_FILENO);
    close(capture->saved_stdout);
    capture->saved_stdout = -1;
  }

  if (capture->saved_stderr >= 0) {
    redirect_fd(capture->saved_stderr, STDERR_FILENO);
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
    dispatch_progress_line(capture, capture->progress_line.data);
  }

  free(capture->progress_line.data);
  capture->progress_line.data = NULL;
  capture->progress_line.length = 0;
  capture->progress_line.capacity = 0;
}
