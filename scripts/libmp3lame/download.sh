#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libmp3lame" \
  "https://downloads.videolan.org/pub/contrib/lame/lame-${LAME_VERSION}.tar.gz"
