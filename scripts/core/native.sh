#!/usr/bin/env bash
# External scripts share an install prefix and append flags for FFmpeg.
# Store the two strings as data, never source generated shell code.
build_external() {
  local component variable key CMAKE_BUILD_DIR
  key=$(python3 "$SCRIPTS_DIR/core/metadata.py" external)
  if [[ -s $INSTALL_DIR/.inputs && $(cat "$INSTALL_DIR/.inputs") == "$key" ]] &&
     shasum -a 256 -c "$INSTALL_DIR/.checksums" >/dev/null; then
    FFMPEG_EXTRA_LD_FLAGS=$(cat "$INSTALL_DIR/.ldflags")
    EXTRA_BUILD_CONFIGURATION_FLAGS+=$(cat "$INSTALL_DIR/.flags")
    return
  fi
  rm -rf "$INSTALL_DIR"
  mkdir -p "$INSTALL_DIR/lib"
  for component in "${EXTERNAL_LIBRARIES[@]}"; do
    variable=SOURCES_DIR_$component
    cd "${!variable}"
    source "$SCRIPTS_DIR/$component/build.sh"
  done

  cd "$BASE_DIR"
  printf '%s' "$FFMPEG_EXTRA_LD_FLAGS" > "$INSTALL_DIR/.ldflags"
  printf '%s' "${EXTRA_BUILD_CONFIGURATION_FLAGS#"$FFMPEG_PROFILE_CONFIGURATION_FLAGS"}" > "$INSTALL_DIR/.flags"
  local files=("$INSTALL_DIR/.flags" "$INSTALL_DIR/.ldflags")
  if (( ${#EXTERNAL_LIBRARIES[@]} )); then files+=("$INSTALL_DIR"/lib/*.a); fi
  shasum -a 256 "${files[@]}" > "$INSTALL_DIR/.checksums"
  echo "$key" > "$INSTALL_DIR/.inputs"
}

# One configuration per ABI. Keep the generated headers and CLI resources
# together with the archives. A failed rebuild never leaves a valid stamp.
build_native() {
  local build_tree=$family/build/$ANDROID_ABI
  local stamp=$FFMPEG_ROOT/.inputs
  build_external
  NATIVE_KEY=$(python3 "$SCRIPTS_DIR/core/metadata.py" key)
  export NATIVE_KEY
  export CACHE_HIT=false
  if [[ $REBUILD != ffmpeg && -s $stamp && $(cat "$stamp") == "$NATIVE_KEY" &&
        -s $build_tree/config.h && -s $FFMPEG_ROOT/include/libavutil/avutil.h ]] &&
     (cd "$BASE_DIR" && shasum -a 256 -c "$FFMPEG_ROOT/.checksums" >/dev/null); then
    echo "Reusing FFmpeg $ANDROID_ABI"
    CACHE_HIT=true
    return
  fi
  rm -rf "$FFMPEG_ROOT" "$build_tree"
  if [[ $BUILD_TARGET != shared ]]; then rm -rf "$CMAKE_BUILD_DIR"; fi
  cd "$SOURCES_DIR_ffmpeg"
  if [[ -f config.h ]]; then "$MAKE_EXECUTABLE" distclean; fi
  if [[ $BUILD_TARGET == shared ]]; then
    source "$SCRIPTS_DIR/ffmpeg/build.sh"
  else
    source "$SCRIPTS_DIR/ffmpeg/build-static.sh"
  fi
  cd "$BASE_DIR"
  local files=("$FFMPEG_ROOT"/lib/*."$extension" "$build_tree/config.h")
  files+=("$FFMPEG_ROOT"/include/*/*.h)
  files+=("$build_tree/ffbuild/config.mak" "$build_tree/libavutil/ffversion.h")
  if [[ $extension == a && -d $build_tree/fftools/resources ]]; then
    files+=("$build_tree"/fftools/resources/*.c)
  fi
  shasum -a 256 "${files[@]}" > "$FFMPEG_ROOT/.checksums"
  echo "$NATIVE_KEY" > "$stamp"
}

publish_native() {
  local dest="$OUTPUT_DIR" report="$STATS_DIR/text-relocations.txt"
  if [[ $BUILD_TARGET == shared ]]; then
    "$FAM_READELF" --dynamic "$FFMPEG_ROOT"/lib/*.so > "$STATS_DIR/$ANDROID_ABI.dynamic"
    grep -E 'File:|TEXTREL' "$STATS_DIR/$ANDROID_ABI.dynamic" >> "$report"
    if grep -q TEXTREL "$STATS_DIR/$ANDROID_ABI.dynamic"; then fail "TEXTREL in $ANDROID_ABI"; fi
  else
    dest+=/static
    echo "Static archives for $ANDROID_ABI" >> "$STATS_DIR/text-relocations-static.txt"
  fi
  rm -rf "$dest/lib/$ANDROID_ABI" "$dest/include/$ANDROID_ABI"
  mkdir -p "$dest/lib/$ANDROID_ABI" "$dest/include/$ANDROID_ABI"
  cp "$FFMPEG_ROOT"/lib/*."$extension" "$dest/lib/$ANDROID_ABI/"
  cp -R "$FFMPEG_ROOT/include/." "$dest/include/$ANDROID_ABI/"
}
