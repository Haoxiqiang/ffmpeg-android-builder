#!/usr/bin/env bash

MBEDTLS_VERSION=v3.6.3

if [ ! -d "$MBEDTLS_VERSION" ]; then
  git clone \
   --depth 1 \
   --branch $MBEDTLS_VERSION \
   --recursive \
   https://github.com/Mbed-TLS/mbedtls.git \
   $MBEDTLS_VERSION
fi

LIBRARY_NAME=mbedtls
export SOURCES_DIR_${LIBRARY_NAME}=$(pwd)/${MBEDTLS_VERSION}
