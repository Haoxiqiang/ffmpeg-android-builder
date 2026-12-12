#!/usr/bin/env bash

source ${SCRIPTS_DIR}/common-functions.sh

downloadTarArchive \
  "libaom" \
  "https://storage.googleapis.com/aom-releases/libaom-${AOM_VERSION#v}.tar.gz"
