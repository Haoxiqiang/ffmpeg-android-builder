// The generated copy has atomic interrupt flags. Keep access to CLI internals here.
#include "adapter.h"
#include <stdint.h>

// Moved from print_report() by FFmpegCli.cmake.
static int64_t last_time = -1;
static int first_report = 1;

#include "ffmpeg_android_main.inc"

void ffmpeg_android_cli_reset_state(void)
{
    received_sigterm = 0;
    received_nb_signals = 0;
    atomic_store(&transcode_init_done, 0);
    ffmpeg_exited = 0;
    copy_ts_first_pts = AV_NOPTS_VALUE;
    atomic_store(&nb_output_dumped, 0);
    last_time = -1;
    first_report = 1;
    current_time = (BenchmarkTimeStamps){0};

    // ffmpeg_cleanup frees these arrays but leaves the counts unchanged.
    nb_input_files = nb_output_files = nb_filtergraphs = nb_decoders = 0;
    vstats_file = NULL;
    hide_banner = 0;
    av_log_set_level(AV_LOG_INFO);
    ffmpeg_android_cli_reset_options();
}

void ffmpeg_android_cli_cancel(void)
{
    // Interrupt both the scheduler and blocking I/O. Never invoke the CLI's
    // signal handler, which exits the entire host process on repeated signals.
    received_sigterm = SIGINT;
    received_nb_signals = 2;
}

void ffmpeg_android_cli_finish(void)
{
    // A failure after -progress but before transcode skips the final report.
    if (progress_avio)
        avio_closep(&progress_avio);
    ffmpeg_android_cli_close_report();
}
