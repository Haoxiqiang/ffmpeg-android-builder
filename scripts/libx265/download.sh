#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libx265" \
  "https://bitbucket.org/multicoreware/x265_git/downloads/x265_${LIBX265_VERSION}.tar.gz"
