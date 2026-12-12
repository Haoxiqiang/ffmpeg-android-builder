#!/usr/bin/env bash
# The installed sample and instrumentation APK must be from the same build.
set -euo pipefail
runner=com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
result=$(adb shell am instrument -w -e benchmark true "$runner")
printf '%s\n' "$result"
for field in remux_median_ms aac_median_ms; do
  grep -Eq "^INSTRUMENTATION_RESULT: $field=[0-9]" <<< "$result"
done
grep -Eq '^INSTRUMENTATION_RESULT: summary=PASS[[:space:]]*$' <<< "$result"
