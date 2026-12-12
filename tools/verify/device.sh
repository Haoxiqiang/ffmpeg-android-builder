#!/usr/bin/env bash
# Run against a connected device after :app:assembleDebug :app:assembleDebugAndroidTest.
set -euo pipefail
verify_dir=$(cd "$(dirname "$0")" && pwd)
suite=${3:-regression}
renderer=${4:-cpu}
trace_clip=${5:-sample}
if [[ $# == 5 && ( $suite != playback-quick || ! $trace_clip =~ ^720p30(-rotate90)?$ ) ]]; then
  echo "Invalid playback trace clip" >&2
  exit 2
fi
case "$renderer" in
  cpu|gles) ;;
  *) echo "Unknown renderer: $renderer" >&2; exit 2 ;;
esac
case "$suite" in
  regression|saf|saf-picker|surface-cpu|benchmark|benchmark-long|jni-quick|jni-soak|jni-continuity|jni-sampling|jni-commands|jni-cancel|playback-soak|playback-quick|profile-remux-only|profile-audio-transcode|profile-player|playback-matrix) ;;
  *) echo "Unknown device suite: $suite" >&2; exit 2 ;;
esac
if [[ $# == 2 || $# == 3 || $# == 4 || $# == 5 ]]; then
  api=$(adb shell getprop ro.build.version.sdk | tr -d '\r')
  abi=$(adb shell getprop ro.product.cpu.abi | tr -d '\r')
  echo "Testing Android API $api ($abi)"
  if [[ $api != "$1" || $abi != "$2" ]]; then
    echo "Expected Android API $1 ($2), refusing to install on a different target" >&2
    exit 1
  fi
elif [[ $# != 0 ]]; then
  echo "Usage: $0 [EXPECTED_API EXPECTED_ABI [regression|saf|saf-picker|surface-cpu|benchmark|benchmark-long|jni-quick|jni-soak|jni-continuity|jni-sampling|jni-commands|jni-cancel|playback-soak|playback-quick|profile-remux-only|profile-audio-transcode|profile-player|playback-matrix [cpu|gles [720p30|720p30-rotate90]]]]" >&2
  exit 2
fi
if [[ $suite == saf-picker ]]; then
  [[ ${ANDROID_SERIAL:-} == emulator-* && ${FFMPEG_PICKER_FOLDER:-} =~ ^ff-[0-9a-f]{12}$ ]] || exit 2
fi
cd "$(dirname "$0")/../../android/app/build/outputs/apk"
adb install -r debug/app-debug.apk
adb install -r -t androidTest/debug/app-debug-androidTest.apk
if [[ $suite == benchmark ]]; then
  exec "$verify_dir/benchmark.sh"
fi
runner=com.haoxiqiang.ffmpegsample.test/com.haoxiqiang.ffmpegsample.FFmpegRegressionInstrumentation
result=$(mktemp)
trap 'rm -f "$result"' EXIT
adb shell am instrument -w -e suite "$suite" -e renderer "$renderer" -e traceClip "$trace_clip" -e folder "${FFMPEG_PICKER_FOLDER:-none}" "$runner" | tee "$result"
# A zero adb exit code alone does not prove instrumentation completed.
grep -Eq '^INSTRUMENTATION_RESULT: summary=PASS[[:space:]]*$' "$result"
case "$suite" in
  profile-*)
    grep -Eq "^INSTRUMENTATION_RESULT: profile_workload=$suite[[:space:]]*$" "$result" ;;
esac
case "$suite" in
  playback-*|regression|profile-player)
    grep -Eq "^INSTRUMENTATION_RESULT: media3_renderer=$renderer[[:space:]]*$" "$result" ;;
esac
