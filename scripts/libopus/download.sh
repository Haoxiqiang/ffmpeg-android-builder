#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libopus" \
  "https://downloads.xiph.org/releases/opus/opus-${OPUS_VERSION}.tar.gz"
