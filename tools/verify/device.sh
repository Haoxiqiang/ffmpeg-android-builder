#!/usr/bin/env bash
# Run against a connected device after :app:assembleDebug :app:assembleDebugAndroidTest.
set -euo pipefail
if [[ $# == 2 ]]; then
  api=$(adb shell getprop ro.build.version.sdk | tr -d '\r')
  abi=$(adb shell getprop ro.product.cpu.abi | tr -d '\r')
  echo "Testing Android API $api ($abi)"
  if [[ $api != "$1" || $abi != "$2" ]]; then
    echo "Expected Android API $1 ($2), refusing to install on a different target" >&2
    exit 1
  fi
elif [[ $# != 0 ]]; then
  echo "Usage: $0 [EXPECTED_API EXPECTED_ABI]" >&2
  exit 2
fi
cd "$(dirname "$0")/../../android/app/build/outputs/apk"
adb install -r debug/app-debug.apk
adb install -r -t androidTest/debug/app-debug-androidTest.apk
runner=com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
result=$(adb shell am instrument -w "$runner")
printf '%s\n' "$result"
# am instrument may return zero even when an assertion failed or the process crashed.
grep -Eq '^INSTRUMENTATION_RESULT: summary=PASS[[:space:]]*$' <<< "$result"
