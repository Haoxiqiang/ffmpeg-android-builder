#!/usr/bin/env bash
if [[ ! -f $MBEDTLS_VERSION/CMakeLists.txt ]]; then
  stage=$(mktemp -d ./.mbedtls.XXXXXX)
  git clone --depth 1 --branch "$MBEDTLS_VERSION" --recursive \
    https://github.com/Mbed-TLS/mbedtls.git "$stage/tree"
  if [[ -e $MBEDTLS_VERSION ]]; then mv "$MBEDTLS_VERSION" "$stage/previous"; fi
  mv "$stage/tree" "$MBEDTLS_VERSION"
  rm -rf "$stage"
fi
export SOURCES_DIR_mbedtls=$PWD/$MBEDTLS_VERSION
