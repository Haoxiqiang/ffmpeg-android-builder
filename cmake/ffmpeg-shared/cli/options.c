#include "adapter.h"
#include "fftools/ffmpeg_opt.c"

// Restore CLI defaults for each serialized invocation, including private options.
void ffmpeg_android_cli_reset_options(void)
{
    filter_hw_device = NULL;
    dts_delta_threshold = 10;
    dts_error_threshold = 3600 * 30;
#if FFMPEG_OPT_VSYNC
    video_sync_method = VSYNC_AUTO;
#endif
    frame_drop_threshold = 0;
    do_benchmark = do_benchmark_all = do_hex_dump = do_pkt_dump = 0;
    copy_ts = start_at_zero = debug_ts = exit_on_error = abort_on_flags = 0;
    copy_tb = print_stats = -1;
    stdin_interaction = 0;
    max_error_rate = 2.0 / 3;
    filter_complex_nbthreads = filter_buffered_frames = 0;
    vstats_version = 2;
    print_graphs = 0;
    auto_conversion_filters = 1;
    stats_period = 500000;
    file_overwrite = no_file_overwrite = 0;
    ignore_unknown_streams = copy_unknown_streams = recast_media = 0;
}
