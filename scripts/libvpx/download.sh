#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libvpx" \
  "https://storage.googleapis.com/downloads.webmproject.org/releases/webm/libvpx-${VPX_VERSION#v}.tar.gz"
