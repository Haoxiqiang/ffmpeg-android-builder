#!/usr/bin/env bash

if $THIN_LTO; then EXTRA_BUILD_CONFIGURATION_FLAGS+=" --enable-lto=thin"; fi

# Opt into assembly per ABI only after linker and device verification.
if [[ $ASM_MODE != on ]]; then
  EXTRA_BUILD_CONFIGURATION_FLAGS+=" --disable-asm"
elif [[ $ANDROID_ABI == x86* ]]; then
  EXTRA_BUILD_CONFIGURATION_FLAGS+=" --x86asmexe=${NASM_EXECUTABLE}"
fi

if [ "$FFMPEG_GPL_ENABLED" = true ] ; then
    EXTRA_BUILD_CONFIGURATION_FLAGS="$EXTRA_BUILD_CONFIGURATION_FLAGS --enable-gpl"
fi

# Preparing flags for enabling requested libraries
ADDITIONAL_COMPONENTS=
for LIBARY_NAME in ${FFMPEG_EXTERNAL_LIBRARIES[@]}
do
  ADDITIONAL_COMPONENTS+=" --enable-$LIBARY_NAME"
done

# Referencing dependencies without pkgconfig
DEP_CFLAGS="-I${BUILD_DIR_EXTERNAL}/${ANDROID_ABI}/include"
if [[ $FFMPEG_BUILD_PROFILE == quetta-tv ]]; then
  DEP_CFLAGS+=" -ffunction-sections -fdata-sections"
fi
DEP_LD_FLAGS="-L${BUILD_DIR_EXTERNAL}/${ANDROID_ABI}/lib $FFMPEG_EXTRA_LD_FLAGS"

# Android 15 with 16 kb page size support
# https://developer.android.com/guide/practices/page-sizes#compile-r27
EXTRA_LDFLAGS="-Wl,-z,max-page-size=16384 $DEP_LD_FLAGS"

FFMPEG_STATIC_BUILD_DIR=${BUILD_DIR_FFMPEG_STATIC}/build/${ANDROID_ABI}
FFMPEG_STATIC_INSTALL_DIR=${BUILD_DIR_FFMPEG_STATIC}/${ANDROID_ABI}

mkdir -p ${FFMPEG_STATIC_BUILD_DIR}
cd ${FFMPEG_STATIC_BUILD_DIR}

"${SOURCES_DIR_ffmpeg}/configure" \
  --prefix=${FFMPEG_STATIC_INSTALL_DIR} \
  --enable-cross-compile \
  --target-os=android \
  --arch=${TARGET_TRIPLE_MACHINE_ARCH} \
  --sysroot=${SYSROOT_PATH} \
  --cc=${FAM_CC} \
  --cxx=${FAM_CXX} \
  --ld=${FAM_LD} \
  --ar=${FAM_AR} \
  --as=${FAM_CC} \
  --nm=${FAM_NM} \
  --ranlib=${FAM_RANLIB} \
  --strip=${FAM_STRIP} \
  --extra-cflags="-O3 -fPIC -ffile-prefix-map=$BASE_DIR=. $DEP_CFLAGS" \
  --extra-ldflags="$EXTRA_LDFLAGS" \
  --disable-shared \
  --enable-static \
  --enable-pic \
  --disable-vulkan \
  --pkg-config=${PKG_CONFIG_EXECUTABLE} \
  ${EXTRA_BUILD_CONFIGURATION_FLAGS} \
  $ADDITIONAL_COMPONENTS || exit 1

source "$SCRIPTS_DIR/ffmpeg/prepare-config.sh"
${MAKE_EXECUTABLE} clean
make_args=()
if $USE_CCACHE; then make_args+=("CC=ccache $FAM_CC"); fi
"$MAKE_EXECUTABLE" -j"$HOST_NPROC" "${make_args[@]}"
"$MAKE_EXECUTABLE" "${make_args[@]}" install
