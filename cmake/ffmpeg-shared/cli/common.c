#include "adapter.h"
#include "fftools/opt_common.c"

// The standalone CLI relies on process teardown for -report.
void ffmpeg_android_cli_close_report(void)
{
    if (report_file)
        fclose(report_file);
    report_file = NULL;
    report_file_level = AV_LOG_DEBUG;
    warned_cfg = 0;
}
