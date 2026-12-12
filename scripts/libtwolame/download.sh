#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libtwolame" \
  "https://downloads.videolan.org/pub/contrib/twolame/twolame-${TWOLAME_VERSION}.tar.gz"
