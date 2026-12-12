#!/usr/bin/env bash
# Recreate small offline sample and instrumentation inputs with host FFmpeg 9.1.
set -euo pipefail
cd "$(dirname "$0")/../../android/app/src/androidTest/assets"
sample=../../main/assets
mkdir -p "$sample"
encode() {
  ffmpeg -nostdin -v error -y "$@"
}
tone=(-f lavfi -i sine=frequency=440:sample_rate=48000:duration=1)
encode "${tone[@]}" -c:a libopus -b:a 32k -fflags +bitexact "$sample/tone.webm"
encode -i video.mp4 -i "$sample/tone.webm" -map 0:v -map 1:a -c copy -fflags +bitexact "$sample/opus.mkv"
encode "${tone[@]}" -c:a libmp3lame -b:a 64k tone.mp3
encode "${tone[@]}" -c:a ac3 -b:a 64k tone.ac3
encode "${tone[@]}" -c:a eac3 -b:a 64k tone.eac3
encode -i video.mp4 -i tone.ac3 -c:v libx265 -x265-params log-level=error:pools=none:info=0 \
  -c:a copy -fflags +bitexact hevc.mkv
encode -stream_loop 1 -i video.mp4 -stream_loop 1 -i audio.m4a -c copy -f hls -hls_time 1 clip.m3u8
encode -display_rotation 90 -i video.mp4 -c copy rotated.mp4
