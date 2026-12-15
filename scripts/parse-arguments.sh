#!/usr/bin/env bash
# All validation happens before the build touches the workspace.
SCRIPTS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$SCRIPTS_DIR/../config/versions.sh"
source "$SCRIPTS_DIR/../config/profiles.sh"
source "$SCRIPTS_DIR/../config/libraries.sh"

fail() { echo "Error: $*" >&2; exit 2; }

ABIS_TO_BUILD=()
EXTERNAL_LIBRARIES=()
API_LEVEL=
SOURCE_TYPE=
SOURCE_VALUE=
FFMPEG_GPL_ENABLED=false
FFMPEG_BUILD_PROFILE=
FFMPEG_PROFILE_CONFIGURATION_FLAGS=
BUILD_TARGET=
DRY_RUN=false
CLEAN=
REBUILD=
ASM_MODE=auto
ABI_JOBS=1
JOBS=
export CACHE_KEEP=2
EXPORT_STATIC=false
export USE_CCACHE=false THIN_LTO=false COMPACT_JNI=false

for argument in "$@"; do
  value=${argument#*=}
  case "$argument" in
  -h|--help)
    cat <<'HELP'
./build.sh [--target=android|static|shared|aar] [-abis=arm64-v8a,x86_64]
  --profile=default|cloak-remux|cloak-remux-min|quetta-tv  -android=API
  --source-tar=VERSION | --source-git-tag=TAG | --source-git-branch=BRANCH
  --enable-libopus (or another supported component)  -all-free  -all-gpl
  --dry-run | --print-config    Print configuration without building
  --clean | --clean-all         Clean selected ABIs or all generated builds, then build
  --rebuild=ffmpeg|jni          Force a stage to rebuild
  --jobs=N --abi-jobs=N         Total compile jobs and simultaneous ABIs (default 1 ABI)
  --cache-keep=N                Inactive configurations per stage and ABI (default 2)
  --export-static               Also publish static libraries for android or aar
  --ccache                      Use ccache for FFmpeg C and JNI compilation
  --thin-lto                    Experimental ThinLTO for Android or AAR builds
  --compact-jni                 Limit exported symbols and fold identical sections
  --asm=auto|on|off             Static FFmpeg assembly (auto keeps safe defaults)
HELP
    exit 0 ;;
  --dry-run|--print-config) DRY_RUN=true ;;
  --jobs=*|--abi-jobs=*)
    [[ $value =~ ^[1-9][0-9]{0,3}$ ]] || fail "Invalid job count: $value"
    if [[ $argument == --abi-jobs=* ]]; then ABI_JOBS=$value; else JOBS=$value; fi ;;
  --cache-keep=*)
    [[ $value =~ ^(0|[1-9][0-9]{0,2})$ ]] || fail "Invalid cache count: $value"
    CACHE_KEEP=$value ;;
  --export-static) EXPORT_STATIC=true ;;
  --ccache) USE_CCACHE=true ;;
  --thin-lto) THIN_LTO=true ;;
  --compact-jni) COMPACT_JNI=true ;;
  --clean|--clean-all) CLEAN=$argument ;;
  --rebuild=ffmpeg|--rebuild=jni) REBUILD=$value ;;
  --asm=on|--asm=off|--asm=auto) ASM_MODE=$value ;;
  --target=android|--target=static|--target=shared|--target=aar)
    [[ -z $BUILD_TARGET || $BUILD_TARGET == "$value" ]] || fail "Conflicting targets"
    BUILD_TARGET=$value ;;
  --target-abis=*|-abis=*)
    [[ $value =~ ^[a-zA-Z0-9_-]+(,[a-zA-Z0-9_-]+)*$ ]] || fail "Invalid ABI list: $value"
    IFS=',' read -ra ABIS <<<"$value"
    for abi in "${ABIS[@]}"; do
      case "$abi" in
        arm) abi=armeabi-v7a ;;
        arm64) abi=arm64-v8a ;;
        x86|x86_64|arm64-v8a|armeabi-v7a) ;;
        *) fail "Unknown ABI: $abi" ;;
      esac
      [[ " ${ABIS_TO_BUILD[*]} " == *" $abi "* ]] || ABIS_TO_BUILD+=("$abi")
    done ;;
  --android-api-level=*|-android=*)
    [[ $value =~ ^[2-9][0-9]$ && $value -ge 21 ]] || fail "Invalid Android API: $value"
    API_LEVEL=$value ;;
  --profile=*)
    case "$value" in
      cloak) value=cloak-remux ;;
      cloak-min) value=cloak-remux-min ;;
      default|cloak-remux|cloak-remux-min|quetta-tv) ;;
      *) fail "Unknown profile: $value" ;;
    esac
    [[ -z $FFMPEG_BUILD_PROFILE || $FFMPEG_BUILD_PROFILE == "$value" ]] || fail "Conflicting profiles"
    FFMPEG_BUILD_PROFILE=$value ;;
  --source-tar=*|--source-git-tag=*|--source-git-branch=*)
    [[ -z $SOURCE_TYPE ]] || fail "Specify only one FFmpeg source"
    [[ $value =~ ^[a-zA-Z0-9_][a-zA-Z0-9._/+~-]*$ && $value != *..* ]] || fail "Invalid source: $value"
    case "$argument" in
      --source-tar=*)
        [[ $value =~ ^[0-9]+(\.[0-9]+)+$ ]] || fail "Invalid release: $value"
        SOURCE_TYPE=TAR ;;
      --source-git-tag=*) SOURCE_TYPE=GIT_TAG ;;
      --source-git-branch=*) SOURCE_TYPE=GIT_BRANCH ;;
    esac
    if [[ $SOURCE_TYPE != TAR ]]; then
      git check-ref-format "refs/heads/$value" || fail "Invalid Git ref: $value"
    fi
    SOURCE_VALUE=$value ;;
  --enable-libaom | -aom)
    EXTERNAL_LIBRARIES+=("libaom")
    ;;
  --enable-libdav1d | -dav1d)
    EXTERNAL_LIBRARIES+=("libdav1d")
    ;;
  --enable-libmp3lame | -mp3lame | -lame)
    EXTERNAL_LIBRARIES+=("libmp3lame")
    ;;
  --enable-libopus | -opus)
    EXTERNAL_LIBRARIES+=("libopus")
    ;;
  --enable-libwebp | -webp)
    EXTERNAL_LIBRARIES+=("libwebp")
    ;;
  --enable-libtwolame | -twolame)
    EXTERNAL_LIBRARIES+=("libtwolame")
    ;;
  --enable-libspeex | -speex)
    EXTERNAL_LIBRARIES+=("libspeex")
    ;;
  --enable-libvpx | -vpx)
    EXTERNAL_LIBRARIES+=("libvpx")
    ;;
  --enable-libfreetype | -freetype)
    EXTERNAL_LIBRARIES+=("libfreetype")
    ;;
  --enable-libfribidi | -fribidi)
    EXTERNAL_LIBRARIES+=("libfribidi")
    ;;
  --enable-libx264 | -x264)
    EXTERNAL_LIBRARIES+=("libx264")
    FFMPEG_GPL_ENABLED=true
    ;;
  --enable-libx265 | -x265)
    EXTERNAL_LIBRARIES+=("libx265")
    FFMPEG_GPL_ENABLED=true
    ;;
  --enable-mbedtls | -mbedtls)
    EXTERNAL_LIBRARIES+=("mbedtls")
    ;;
  --enable-libbluray | -bluray)
    EXTERNAL_LIBRARIES+=("libbluray")
    ;;
  --enable-libxml2 | -xml2)
    EXTERNAL_LIBRARIES+=("libxml2")
    ;;
  --enable-all-free|-all-free) EXTERNAL_LIBRARIES+=("${SUPPORTED_LIBRARIES_FREE[@]}") ;;
  --enable-all-gpl|-all-gpl)
    EXTERNAL_LIBRARIES+=("${SUPPORTED_LIBRARIES_GPL[@]}")
    FFMPEG_GPL_ENABLED=true ;;
  *) fail "Unknown argument: $argument" ;;
  esac
done

requested=("${EXTERNAL_LIBRARIES[@]}")
EXTERNAL_LIBRARIES=()
for library in "${requested[@]}"; do
  [[ " ${EXTERNAL_LIBRARIES[*]} " == *" $library "* ]] || EXTERNAL_LIBRARIES+=("$library")
done
BUILD_TARGET=${BUILD_TARGET:-android}
FFMPEG_BUILD_PROFILE=${FFMPEG_BUILD_PROFILE:-default}
if [[ $FFMPEG_BUILD_PROFILE == default ]]; then
  API_LEVEL=${API_LEVEL:-21}
  if (( ! ${#ABIS_TO_BUILD[@]} )); then ABIS_TO_BUILD=(x86 x86_64 armeabi-v7a arm64-v8a); fi
elif [[ $FFMPEG_BUILD_PROFILE == quetta-tv ]]; then
  [[ $BUILD_TARGET == static ]] || fail "quetta-tv requires --target=static"
  [[ -z ${EXTERNAL_LIBRARIES[*]} || ${EXTERNAL_LIBRARIES[*]} == libdav1d ]] || fail "quetta-tv only supports libdav1d"
  EXTERNAL_LIBRARIES=(libdav1d)
  API_LEVEL=${API_LEVEL:-28}
  if (( ! ${#ABIS_TO_BUILD[@]} )); then ABIS_TO_BUILD=(armeabi-v7a arm64-v8a); fi
  if [[ $ASM_MODE == auto ]]; then ASM_MODE=on; fi
  FFMPEG_PROFILE_CONFIGURATION_FLAGS=$QUETTA_TV_FLAGS
else
  API_LEVEL=${API_LEVEL:-26}
  if (( ! ${#ABIS_TO_BUILD[@]} )); then ABIS_TO_BUILD=(armeabi-v7a arm64-v8a); fi
  FFMPEG_PROFILE_CONFIGURATION_FLAGS=$CLOAK_REMUX_BASE_CONFIGURATION_FLAGS
  if [[ $FFMPEG_BUILD_PROFILE == cloak-remux-min ]]; then
    FFMPEG_PROFILE_CONFIGURATION_FLAGS+=$CLOAK_REMUX_MIN_CONFIGURATION_FLAGS
  fi
fi
if [[ $BUILD_TARGET == shared || $BUILD_TARGET == static ]]; then
  [[ $THIN_LTO == false && $COMPACT_JNI == false ]] || fail "Link optimizations require android or aar"
  [[ $REBUILD != jni ]] || fail "JNI requires android or aar"
fi
[[ $BUILD_TARGET != aar || $API_LEVEL -le 36 ]] || fail "AAR API exceeds compileSdk 36"
[[ $BUILD_TARGET != shared || $ASM_MODE == auto ]] || fail "--asm only applies to static FFmpeg"
[[ $BUILD_TARGET != shared || $EXPORT_STATIC == false ]] || fail "--export-static requires a static build"
export FFMPEG_ABIS_TO_BUILD="${ABIS_TO_BUILD[*]}"
export FFMPEG_EXTERNAL_LIBRARIES="${EXTERNAL_LIBRARIES[*]}"
export FFMPEG_SOURCE_TYPE=${SOURCE_TYPE:-TAR}
export FFMPEG_SOURCE_VALUE=${SOURCE_VALUE:-$FFMPEG_VERSION}
export FFMPEG_BUILD_PROFILE FFMPEG_PROFILE_CONFIGURATION_FLAGS FFMPEG_GPL_ENABLED
export DESIRED_ANDROID_API_LEVEL=$API_LEVEL
