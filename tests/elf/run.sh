#!/usr/bin/env bash
# Deterministic verifier checks that also run on hosts without an Android SDK.
set -eu
verify="$(cd "$(dirname "$0")/../.." && pwd)/tools/verify/elf.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

# The reader fixture can emit plausible output even on failure.
export LLVM_READELF="$work/reader"
cat > reader <<'READER'
#!/usr/bin/env bash
cat "${!#}"
exit "${READER_STATUS:-0}"
READER
chmod +x reader
cat > valid <<'REPORT'
  Class:                             ELF64
  Type:                              DYN (Shared object file)
  Machine:                           AArch64
  LOAD           0x000000 0x00000000 0x00000000 0x00200 0x00200 R E 0x4000
  LOAD           0x001000 0x00011000 0x00011000 0x00100 0x00100 RW  0x10000
  DYNAMIC        0x001000 0x00011000 0x00011000 0x00100 0x00100 RW  0x8
  0x00000001 (NEEDED)       Shared library: [libc.so]
  0x0000000e (SONAME)       Library soname: [libffmpeg.so]
REPORT

reject() {
  if "$verify" "$1" "${2:-arm64-v8a}" > report 2> error; then
    echo "Expected $1 to fail for ${2:-arm64-v8a}" >&2
    exit 1
  fi
  [[ -s error && ! -s report ]]
}

"$verify" valid arm64-v8a > report
grep -q NEEDED report
grep -q SONAME report
cp valid leaked
echo "$work/libavutil/version.h" >> leaked
BASE_DIR="$work" reject leaked
cp valid alias
echo "/tmp/sdk-check/fftools/ffmpeg.c" >> alias
BASE_DIR=/private/tmp/sdk-check reject alias
reject valid x86_64
reject valid arm
READER_STATUS=1 reject valid
reject missing
echo invalid > corrupt
reject corrupt
for dep in libswscale libswresample libavcodec libopus; do
  sed "s/libc.so/$dep.so/" valid > unexpected
  reject unexpected
done
for change in '/DYNAMIC/d' '/LOAD/d' '/NEEDED/d' '/SONAME/d' 's/libffmpeg/libfoo/' \
              's/0x10000/0x1000/' 's/0x4000/0x5000/' 's/ELF64/ELF32/' 's/DYN/EXEC/'; do
  sed "$change" valid > altered
  reject altered
done
for tag in '(TEXTREL)' '(FLAGS) TEXTREL' '(RUNPATH) [/opt/host]' '(RPATH) [/host]'; do
  cat valid > textrel
  echo "0x16 $tag" >> textrel
  reject textrel
done
echo "ELF verification tests passed"
sed 's/libffmpeg.so/libffmpeg_media3.so/g' valid > bridge
if "$verify" bridge arm64-v8a --media3 2>/dev/null; then exit 1; fi
echo '  0x01 (NEEDED) Shared library: [libffmpeg.so]' >> bridge
"$verify" bridge arm64-v8a --media3 > report
reject bridge
echo '  0x01 (NEEDED) Shared library: [libavcodec.so]' >> bridge
if "$verify" bridge arm64-v8a --media3 2>/dev/null; then exit 1; fi
echo "Media3 bridge verification tests passed"
