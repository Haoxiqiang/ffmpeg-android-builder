#!/usr/bin/env bash
# Check what configure actually enabled, including upstream auto-selections.
set -eo pipefail
cd "$(dirname "$0")/../.."
for abi in "${@:?Pass one or more built ABI names}"; do
  tree=build/ffmpeg-static/build/$abi
  flags=$tree/config_components.h
  for feature in AAC_ENCODER OPUS_DECODER OPUS_PARSER MATROSKA_DEMUXER \
      TRIM_BSF SIDE_DATA_BSF ARESAMPLE_FILTER AFORMAT_FILTER ANULL_FILTER ATRIM_FILTER; do
    grep -Fxq "#define CONFIG_$feature 1" "$flags" || {
      echo "$abi missing $feature" >&2
      exit 1
    }
  done
  for feature in NETWORK VULKAN; do
    grep -Fxq "#define CONFIG_$feature 0" "$tree/config.h"
  done
  grep -Fxq '#define CONFIG_SWRESAMPLE 1' "$tree/config.h"
  enabled=$(awk '$2 ~ /_(PROTOCOL|ENCODER)$/ && $3 == 1 {print $2}' "$flags" | LC_ALL=C sort)
  [[ $enabled == $'CONFIG_AAC_ENCODER\nCONFIG_FD_PROTOCOL\nCONFIG_FILE_PROTOCOL\nCONFIG_PIPE_PROTOCOL' ]] || {
    echo "Unexpected encoder or protocol selection for $abi: $enabled" >&2
    exit 1
  }
  echo "Verified minimal FFmpeg configuration for $abi"
done
