#!/usr/bin/env bash
# Run against a connected device after :app:assembleDebug :app:assembleDebugAndroidTest.
set -euo pipefail
cd "$(dirname "$0")/../../android/app/build/outputs/apk"
adb install -r debug/app-debug.apk
adb install -r -t androidTest/debug/app-debug-androidTest.apk
runner=com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
result=$(adb shell am instrument -w "$runner")
printf '%s\n' "$result"
# am instrument may return zero even when an assertion failed or the process crashed.
grep -Eq '^INSTRUMENTATION_RESULT: summary=PASS[[:space:]]*$' <<< "$result"
