#pragma once

int ffmpeg_android_cli_main(int argc, char **argv);
void ffmpeg_android_cli_reset_state(void);
void ffmpeg_android_cli_reset_options(void);
void ffmpeg_android_cli_cancel(void);
void ffmpeg_android_cli_finish(void);
void ffmpeg_android_cli_close_report(void);
