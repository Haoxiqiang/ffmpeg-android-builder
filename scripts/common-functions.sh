#!/usr/bin/env bash

valid_source() {
  case $1 in
    ffmpeg) [[ -x $2/configure && -s $2/fftools/ffmpeg.c ]] ;;
    libx265) [[ -f $2/source/CMakeLists.txt ]] ;;
    *) [[ -f $2/configure || -f $2/CMakeLists.txt || -f $2/meson.build || -f $2/configure.ac ]] ;;
  esac
}

expected_archive_sha256() {
  local name=$1 archive=$2 expected
  expected=$(awk -v file="$archive" '$2 == file { print $1 }' "$BASE_DIR/config/archive-sha256.txt") || return 1
  if [[ $name == ffmpeg && -z $expected && $archive != "ffmpeg-$FFMPEG_VERSION.tar.bz2" ]]; then
    expected=${FFMPEG_SOURCE_SHA256:-}
    if [[ -z $expected ]]; then
      echo "Unpinned $archive. Set FFMPEG_SOURCE_SHA256 to verify this release." >&2
      return 0
    fi
  fi
  if [[ ! $expected =~ ^[[:xdigit:]]{64}$ ]]; then
    echo "Missing or invalid SHA-256 for $archive" >&2
    return 1
  fi
  printf '%s\n' "$expected" | tr A-F a-f
}

# Stage next to the cache so that only a successful extraction becomes visible.
function downloadTarArchive() {
  local name=$1 url=$2 extra=${3:-} archive root stage tree destination expected actual backup
  archive=${url##*/}
  root=${archive%.tar.*}
  [[ -n $root && $root != . && $root != .. ]] || return 1
  expected=$(expected_archive_sha256 "$name" "$archive") || return 1
  actual=
  if [[ -f $root/.archive-sha256 ]]; then actual=$(cat "$root/.archive-sha256") || return 1; fi
  if [[ ! $actual =~ ^[a-f0-9]{64}$ || (-n $expected && $actual != "$expected") ]] ||
     ! valid_source "$name" "$root"; then
    stage=$(mktemp -d "./.download.XXXXXX") || return 1
    tree=$stage/$root
    destination=$stage
    if [[ $extra == true ]]; then
      destination=$tree
      mkdir "$tree" || return 1
    fi
    if [[ -n ${FFMPEG_ARCHIVE_DIR:-} && -f $FFMPEG_ARCHIVE_DIR/$archive ]]; then
      cp "$FFMPEG_ARCHIVE_DIR/$archive" "$stage/archive" || { rm -rf "$stage"; return 1; }
    elif ! curl -fL --retry 3 -o "$stage/archive" "$url"; then
      rm -rf "$stage"
      return 1
    fi
    if ! actual=$(shasum -a 256 "$stage/archive"); then
      rm -rf "$stage"
      return 1
    fi
    actual=${actual%% *}
    if [[ -n $expected && $actual != "$expected" ]]; then
      echo "SHA-256 mismatch for $archive (expected $expected, got $actual)" >&2
      rm -rf "$stage"
      return 1
    fi
    if ! tar xf "$stage/archive" -C "$destination" || [[ -L $tree || -L $tree/.archive-sha256 ]] ||
       ! valid_source "$name" "$tree"; then
      echo "Incomplete source archive: $url" >&2
      rm -rf "$stage"
      return 1
    fi
    printf '%s\n' "$actual" > "$tree/.archive-sha256" || return 1
    if [[ -e $root || -L $root ]]; then
      backup=$(mktemp -d "./.previous.XXXXXX") || return 1
      mv "$root" "$backup/" || return 1
      echo "Previous source preserved at $PWD/${backup#./}/$root" >&2
    fi
    if ! mv "$tree" "$root"; then
      if [[ -n $backup ]]; then mv "$backup/$root" "$root"; fi
      rm -rf "$stage"
      return 1
    fi
    rm -rf "$stage"
  fi
  export "SOURCE_SHA256_$name=$actual"
  export "SOURCES_DIR_$name=$PWD/$root"
}
