#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
adb install -r -t build/outputs/apk/debug/ktx-consumer-debug.apk
log=$(mktemp)
trap 'rm -f "$log"' EXIT
adb shell am instrument -w consumer.ktx/consumer.ktx.Regression | tee "$log"
grep -Eq '^INSTRUMENTATION_RESULT: summary=PASS[[:space:]]*$' "$log"
