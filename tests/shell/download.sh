#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")/../.."
BASE_DIR=$PWD
source scripts/common-functions.sh
source config/versions.sh
unset FFMPEG_SOURCE_SHA256
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"

# Check the exact archive names selected by the configured component scripts.
(
  SCRIPTS_DIR=$PWD
  touch common-functions.sh
  FFMPEG_SOURCE_TYPE=TAR
  FFMPEG_SOURCE_VALUE=$FFMPEG_VERSION
  mkdir fftools
  echo main > fftools/ffmpeg.c
  ln -s /usr/bin/true configure
  SOURCES_DIR_ffmpeg=$PWD
  downloadTarArchive() {
    [[ $2 == https://* ]]
    expected_archive_sha256 "$1" "${2##*/}" >/dev/null
  }
  for script in "$BASE_DIR"/scripts/*/download.sh; do
    [[ $script == */mbedtls/download.sh ]] || source "$script"
  done
)

BASE_DIR=$tmp
mkdir config payload
touch payload/CMakeLists.txt
tar czf source.tar.gz -C payload .
digest=$(shasum -a 256 source.tar.gz)
digest=${digest%% *}
printf '%s  demo.tar.gz\n' "$digest" > config/archive-sha256.txt
download() { downloadTarArchive demo https://example.invalid/demo.tar.gz true; }
expect_failure() {
  if "$@" >/dev/null 2>warning; then echo "Unexpected success: $*" >&2; exit 1; fi
}
curl() { return 22; }
expect_failure download
[[ ! -e demo ]]
curl() { printf broken > "$5"; }
tar() { touch tar-called; return 1; }
expect_failure download
grep -q 'SHA-256 mismatch' warning
[[ ! -e demo && ! -e tar-called ]]
unset -f tar
mkdir demo
touch demo/CMakeLists.txt demo/local-edit
curl() { cp source.tar.gz "$5"; }
download
[[ -f $SOURCES_DIR_demo/CMakeLists.txt && $SOURCE_SHA256_demo == "$digest" ]]
[[ $(cat demo/.archive-sha256) == "$digest" ]]
compgen -G '.previous.*/demo/local-edit' >/dev/null
curl() { return 22; }
download

# A changed pin must be checked before replacing an existing tree.
printf '%064d  demo.tar.gz\n' 0 > config/archive-sha256.txt
curl() { cp source.tar.gz "$5"; }
expect_failure download
grep -q 'SHA-256 mismatch' warning
[[ $(cat demo/.archive-sha256) == "$digest" ]]
if compgen -G '.download.*' >/dev/null; then exit 1; fi
expect_failure expected_archive_sha256 libopus missing.tar.gz
expect_failure expected_archive_sha256 ffmpeg "ffmpeg-$FFMPEG_VERSION.tar.bz2"
FFMPEG_SOURCE_SHA256=invalid
expect_failure expected_archive_sha256 ffmpeg ffmpeg-8.0.tar.bz2
FFMPEG_SOURCE_SHA256=$digest
[[ $(expected_archive_sha256 ffmpeg ffmpeg-8.0.tar.bz2) == "$digest" ]]
echo "Archive pin, staged extraction and cache migration tests passed"
