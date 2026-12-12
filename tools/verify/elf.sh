#!/usr/bin/env bash
# Validate the final, stripped Android SDK library. Print a report only on success.
set -eu
export LC_ALL=C

fail() {
  echo "ELF verification failed ($file): $*" >&2
  exit 1
}

if [[ $# != 2 && ( $# != 3 || ${3:-} != --media3 ) ]]; then
  echo "Usage: $0 FILE ABI [--media3]" >&2
  exit 2
fi
file=$1
case "$2" in
  arm64-v8a)   class=ELF64; machine=AArch64 ;;
  armeabi-v7a) class=ELF32; machine=ARM ;;
  x86)         class=ELF32; machine="Intel 80386" ;;
  x86_64)      class=ELF64; machine="Advanced Micro Devices X86-64" ;;
  *) fail "unsupported ABI $2" ;;
esac
[[ -f "$file" && -s "$file" ]] || fail "missing or empty library"

# A stripped binary can still embed configure paths and __FILE__ strings.
for host_path in "${BASE_DIR:-}" "${ANDROID_NDK_HOME:-}" "${ANDROID_SDK_HOME:-}"; do
  case "$host_path" in
    /private/tmp/*|/private/var/*) host_path=${host_path#/private} ;;
  esac
  if [[ $host_path == /* && $host_path != / ]] && grep -aFq -- "$host_path/" "$file"; then
    fail "embedded host path: $host_path"
  fi
done

if [[ -z ${LLVM_READELF:-} ]]; then
  : "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME or LLVM_READELF}"
  : "${HOST_TAG:?Set HOST_TAG or LLVM_READELF}"
  LLVM_READELF="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/$HOST_TAG/bin/llvm-readelf"
fi

# Keep the command separate from all filtering so that an inspection error is fatal.
report=$("$LLVM_READELF" --wide --file-header --program-headers --dynamic "$file") ||
  fail "llvm-readelf failed"

awk -v mode="${3:-core}" -v file="$file" -v class="$class" -v machine="$machine" '
  function reject(reason) {
    print "ELF verification failed (" file "): " reason > "/dev/stderr"
    failed = 1
    exit 1
  }
  $1 == "Class:" && $2 == class { correct_class = 1 }
  $1 == "Machine:" {
    sub(/^[[:space:]]*Machine:[[:space:]]*/, "")
    correct_machine = ($0 == machine)
  }
  $1 == "Type:" && $2 == "DYN" { shared = 1 }
  $1 == "LOAD" {
    loads++
    # A hexadecimal power of two >= 0x4000 (16 KiB).
    if ($NF !~ /^0x0*([48]000|[1248]0000+)$/)
      reject("invalid LOAD alignment " $NF)
  }
  $1 == "DYNAMIC" { dynamic = 1 }
  /TEXTREL/ { reject("text relocations") }
  $2 == "(RPATH)" || $2 == "(RUNPATH)" { reject("unexpected runtime search path") }
  $2 == "(SONAME)" {
    expected = (mode == "--media3") ? "[libffmpeg_media3.so]" : "[libffmpeg.so]"
    if ($NF != expected) reject("unexpected SONAME " $NF)
    soname = 1
    summary = summary $0 "\n"
  }
  $2 == "(NEEDED)" {
    if (mode == "--media3" && $NF == "[libffmpeg.so]") core++
    else if ($NF !~ /^\[lib(android|log|mediandk|z|m|dl|c)\.so\]$/)
      reject("unexpected dependency " $NF)
    dependencies++
    summary = summary $0 "\n"
  }
  END {
    if (failed) exit 1
    if (!correct_class || !correct_machine || !shared)
      reject("expected " class " shared object for " machine)
    if (!loads || !dynamic || !soname || !dependencies)
      reject("incomplete LOAD or dynamic information")
    if (mode == "--media3" && core != 1) reject("expected exactly one libffmpeg.so dependency")
    printf "%s", summary
  }
' <<< "$report"
