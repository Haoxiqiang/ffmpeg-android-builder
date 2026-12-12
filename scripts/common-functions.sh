#!/usr/bin/env bash

valid_source() {
  case $1 in
    ffmpeg) [[ -x $2/configure && -s $2/fftools/ffmpeg.c ]] ;;
    libx265) [[ -f $2/source/CMakeLists.txt ]] ;;
    *) [[ -f $2/configure || -f $2/CMakeLists.txt || -f $2/meson.build || -f $2/configure.ac ]] ;;
  esac
}

# Stage next to the cache so that only a successful extraction becomes visible.
function downloadTarArchive() {
  local name=$1 url=$2 extra=$3 archive root stage tree destination
  archive=${url##*/}
  root=${archive%.tar.*}
  [[ -n $root && $root != . && $root != .. ]] || return 1
  if ! valid_source "$name" "$root"; then
    stage=$(mktemp -d "./.download.XXXXXX") || return 1
    tree=$stage/$root
    destination=$stage
    if [[ $extra == true ]]; then
      destination=$tree
      mkdir "$tree" || return 1
    fi
    if ! curl -fL --retry 3 -o "$stage/archive" "$url" ||
       ! tar xf "$stage/archive" -C "$destination"; then
      rm -rf "$stage"
      return 1
    fi
    if ! valid_source "$name" "$tree"; then
      echo "Incomplete source archive: $url" >&2
      rm -rf "$stage"
      return 1
    fi
    if [[ -e $root ]]; then mv "$root" "$stage/previous"; fi
    mv "$tree" "$root" || return 1
    rm -rf "$stage"
  fi
  export "SOURCES_DIR_$name=$PWD/$root"
}
