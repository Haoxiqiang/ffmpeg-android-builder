#!/usr/bin/env bash
if [[ $FFMPEG_SOURCE_TYPE == TAR ]]; then
  source "$SCRIPTS_DIR/common-functions.sh"
  downloadTarArchive ffmpeg "https://www.ffmpeg.org/releases/ffmpeg-${FFMPEG_SOURCE_VALUE}.tar.bz2"
  SOURCE_REVISION=$FFMPEG_SOURCE_VALUE
else
  ref=tags
  if [[ $FFMPEG_SOURCE_TYPE == GIT_BRANCH ]]; then ref=heads; fi
  git check-ref-format "refs/$ref/$FFMPEG_SOURCE_VALUE"
  # Dedicated cache, separate from earlier mutable working checkouts.
  if [[ ! -d git-cache/.git ]]; then
    git clone --no-checkout https://git.ffmpeg.org/ffmpeg.git git-cache
  fi
  git -C git-cache fetch origin "refs/$ref/$FFMPEG_SOURCE_VALUE"
  SOURCE_REVISION=$(git -C git-cache rev-parse 'FETCH_HEAD^{commit}')
  git -C git-cache checkout --detach "$SOURCE_REVISION"
  export SOURCES_DIR_ffmpeg=$PWD/git-cache
fi
[[ -x $SOURCES_DIR_ffmpeg/configure && -f $SOURCES_DIR_ffmpeg/fftools/ffmpeg.c ]] ||
  fail "Incomplete FFmpeg tree: $SOURCES_DIR_ffmpeg"
