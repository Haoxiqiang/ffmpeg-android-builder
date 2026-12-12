#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libspeex" \
  "https://ftp.osuosl.org/pub/xiph/releases/speex/speex-${SPEEX_VERSION}.tar.gz"
