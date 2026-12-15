#!/usr/bin/env bash
# Keep active paths stable for configure, CMake and downstream consumers.
activate_cache() {
  local stage=$1 key=$2
  shift 2
  python3 "$SCRIPTS_DIR/core/cache.py" "$stage" "$key" "$@"
}

mark_time() {
  local now
  # Python <3.10 on macOS uses a separate monotonic() epoch per process.
  now=$(python3 -c 'import time; print(time.clock_gettime(time.CLOCK_MONOTONIC))')
  export "TIME_$1=$now"
}

# External scripts share an install prefix and append flags for FFmpeg.
# Store the two strings as data, never source generated shell code.
build_external() {
  local component variable key CMAKE_BUILD_DIR work file
  key=$(python3 "$SCRIPTS_DIR/core/metadata.py" external)
  activate_cache external "$key" "$INSTALL_DIR"
  export EXTERNAL_HIT=false
  if [[ -s $INSTALL_DIR/.inputs && $(cat "$INSTALL_DIR/.inputs") == "$key" ]] &&
     shasum -a 256 -c "$INSTALL_DIR/.checksums" >/dev/null; then
    EXTERNAL_HIT=true
    FFMPEG_EXTRA_LD_FLAGS=$(cat "$INSTALL_DIR/.ldflags")
    EXTRA_BUILD_CONFIGURATION_FLAGS+=$(cat "$INSTALL_DIR/.flags")
    return
  fi
  rm -rf "$INSTALL_DIR"
  mkdir -p "$INSTALL_DIR/lib"
  for component in "${EXTERNAL_LIBRARIES[@]}"; do
    variable=SOURCES_DIR_$component
    # Autotools and several component scripts write into their source trees.
    work=$BUILD_DIR/work/$ANDROID_ABI/$component
    rm -rf "$work"
    mkdir -p "$work"
    cp -R "${!variable}/." "$work/"
    cd "$work"
    source "$SCRIPTS_DIR/$component/build.sh"
    cd "$BASE_DIR"
    rm -rf "$work"
  done

  cd "$BASE_DIR"
  printf '%s' "$FFMPEG_EXTRA_LD_FLAGS" > "$INSTALL_DIR/.ldflags"
  printf '%s' "${EXTRA_BUILD_CONFIGURATION_FLAGS#"$FFMPEG_PROFILE_CONFIGURATION_FLAGS"}" > "$INSTALL_DIR/.flags"
  local files=("$INSTALL_DIR/.flags" "$INSTALL_DIR/.ldflags")
  if (( ${#EXTERNAL_LIBRARIES[@]} )); then
    files+=("$INSTALL_DIR"/lib/*.a)
    while IFS= read -r file; do
      files+=("$file")
    done < <(find "$INSTALL_DIR" -type f \( -name '*.h' -o -name '*.pc' \) | LC_ALL=C sort)
  fi
  shasum -a 256 "${files[@]}" > "$INSTALL_DIR/.checksums"
  echo "$key" > "$INSTALL_DIR/.inputs"
}

# Keep the generated headers and CLI resources
# together with the archives. A failed rebuild never leaves a valid stamp.
build_native() {
  local build_tree=$family/build/$ANDROID_ABI
  local stamp=$FFMPEG_ROOT/.inputs
  mark_time start
  build_external
  mark_time external
  NATIVE_KEY=$(python3 "$SCRIPTS_DIR/core/metadata.py" key)
  export NATIVE_KEY
  activate_cache "${family##*/}" "$NATIVE_KEY" "$FFMPEG_ROOT" "$build_tree"
  export CACHE_HIT=false
  if [[ $REBUILD != ffmpeg && -s $stamp && $(cat "$stamp") == "$NATIVE_KEY" &&
        -s $build_tree/config.h && -s $FFMPEG_ROOT/include/libavutil/avutil.h ]] &&
     (cd "$BASE_DIR" && shasum -a 256 -c "$FFMPEG_ROOT/.checksums" >/dev/null); then
    echo "Reusing FFmpeg $ANDROID_ABI"
    CACHE_HIT=true
    return
  fi
  rm -rf "$FFMPEG_ROOT" "$build_tree"
  cd "$SOURCES_DIR_ffmpeg"
  if [[ $BUILD_TARGET == shared ]]; then
    source "$SCRIPTS_DIR/ffmpeg/build.sh"
  else
    source "$SCRIPTS_DIR/ffmpeg/build-static.sh"
  fi
  cd "$BASE_DIR"
  if [[ $FFMPEG_BUILD_PROFILE == quetta-tv ]]; then
    # Include the AV1 dependency in the same checksum and publication contract.
    cp "$INSTALL_DIR/lib/libdav1d.a" "$FFMPEG_ROOT/lib/"
    cp -R "$INSTALL_DIR/include/dav1d" "$FFMPEG_ROOT/include/"
  fi
  local files=("$FFMPEG_ROOT"/lib/*."$extension" "$build_tree/config.h")
  files+=("$FFMPEG_ROOT"/include/*/*.h)
  if [[ -f $build_tree/config_components.h ]]; then files+=("$build_tree/config_components.h"); fi
  files+=("$build_tree/ffbuild/config.mak" "$build_tree/libavutil/ffversion.h")
  if [[ $extension == a && -d $build_tree/fftools/resources ]]; then
    files+=("$build_tree"/fftools/resources/*.c)
  fi
  shasum -a 256 "${files[@]}" > "$FFMPEG_ROOT/.checksums"
  echo "$NATIVE_KEY" > "$stamp"
}

publish_native() {
  local dest="$OUTPUT_DIR" report="$STATS_DIR/$ANDROID_ABI.relocations"
  if [[ $BUILD_TARGET == shared ]]; then
    "$FAM_READELF" --dynamic "$FFMPEG_ROOT"/lib/*.so > "$STATS_DIR/$ANDROID_ABI.dynamic"
    grep -E 'File:|TEXTREL' "$STATS_DIR/$ANDROID_ABI.dynamic" > "$report"
    if grep -q TEXTREL "$STATS_DIR/$ANDROID_ABI.dynamic"; then fail "TEXTREL in $ANDROID_ABI"; fi
  else
    dest+=/static
    if [[ $BUILD_TARGET != static && $EXPORT_STATIC == false ]]; then
      echo "Skipped static export for $ANDROID_ABI" > "$report"
      return
    fi
    echo "Static archives for $ANDROID_ABI" > "$report"
  fi
  if [[ $FFMPEG_BUILD_PROFILE == quetta-tv ]]; then
    python3 "$SCRIPTS_DIR/ffmpeg/verify-quetta.py" "$family/build/$ANDROID_ABI" "$FFMPEG_ROOT"
  fi
  if python3 "$SCRIPTS_DIR/core/metadata.py" published "$dest"; then
    echo "Reusing published libraries $ANDROID_ABI"
    return
  fi
  rm -rf "$dest/lib/$ANDROID_ABI" "$dest/include/$ANDROID_ABI"
  mkdir -p "$dest/lib/$ANDROID_ABI" "$dest/include/$ANDROID_ABI"
  cp "$FFMPEG_ROOT"/lib/*."$extension" "$dest/lib/$ANDROID_ABI/"
  cp -R "$FFMPEG_ROOT/include/." "$dest/include/$ANDROID_ABI/"
}
