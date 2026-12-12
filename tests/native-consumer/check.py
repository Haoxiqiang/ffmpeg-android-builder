"""Cross-link a standalone C consumer against existing Android SDK artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TARGETS = {"arm64-v8a": "aarch64-linux-android", "armeabi-v7a": "armv7a-linux-androideabi",
           "x86": "i686-linux-android", "x86_64": "x86_64-linux-android"}
PUBLIC = {"avcodec_alloc_context3", "avformat_alloc_context", "avfilter_graph_alloc",
          "av_frame_alloc", "swr_alloc", "sws_alloc_context", "avdevice_version",
          "av_blowfish_alloc", "ffmpeg_android_wrapper_version"}
JNI = "Java_com_haoxiqiang_ffmpeg_"


def verify_exports(exports, compact, native_only):
    required = PUBLIC | {"JNI_OnLoad"}
    if not native_only:
        java = ROOT / "java/com/haoxiqiang/ffmpeg/FFmpeg.java"
        methods = re.findall(r"\bstatic\s+native\s+\S+\s+(\w+)\s*\(", java.read_text())
        if "version" not in methods:
            raise ValueError("cannot read JNI contract")
        required.update(JNI + "FFmpeg_" + method for method in methods)
    if required - exports:
        raise ValueError(f"missing exports {sorted(required - exports)}")
    if compact:
        leaks = sorted(s for s in exports - {"JNI_OnLoad", "ffmpeg_android_wrapper_version"}
                       if not s.startswith(("av", "sws", "swr", JNI)))
        if leaks:
            raise ValueError(f"unexpected compact exports {leaks[:10]}")


def verify_inputs(info, abi, core, install):
    if info["abi"] != abi or type(info["compactJni"]) is not bool:
        raise ValueError("invalid ABI or compactJni")
    if core.stat().st_size != info["sizeBytes"] or hashlib.sha256(core.read_bytes()).hexdigest() != info["sha256"]:
        raise ValueError("core does not match manifest")
    if (install / ".inputs").read_text().strip() != info["cacheKey"]:
        raise ValueError("headers and core have different cache keys")
    include = install / "include"
    expected = {}
    for line in (install / ".checksums").read_text().splitlines():
        digest, path = line.split("  ", 1)
        if path.startswith(str(include) + "/"):
            expected[Path(path)] = digest
    actual = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in include.rglob("*.h")}
    if not expected or actual != expected:
        raise ValueError("header checksums do not match")


def check(args, abi):
    root = args.root.resolve()
    output = root / "output/android" / abi
    core = output / "libffmpeg.so"
    info = json.loads((output / "manifest.json").read_text())
    install = root / "build/ffmpeg-static" / abi
    verify_inputs(info, abi, core, install)
    if args.require_compact and not info["compactJni"]:
        raise ValueError("expected compact JNI build")
    ndk = args.ndk or Path(info["ndk"])
    tools, = (ndk / "toolchains/llvm/prebuilt").glob("*/bin")
    env = dict(os.environ, ANDROID_NDK_HOME=str(ndk), LLVM_READELF=str(tools / "llvm-readelf"),
               BASE_DIR=str(root))
    for name in ("CPATH", "C_INCLUDE_PATH", "LIBRARY_PATH"):
        env.pop(name, None)

    def run(*cmd):
        return subprocess.check_output(cmd, env=env, text=True)

    def symbols(file, mode):
        lines = run(tools / "llvm-nm", "-D", "--format=just-symbols", mode, file)
        return {line.split("@")[0] for line in lines.splitlines()}

    run(ROOT / "tools/verify/elf.sh", core, abi)
    with tempfile.TemporaryDirectory(prefix="ffmpeg-consumer-") as tmp:
        client = Path(tmp) / "libconsumer.so"
        run(tools / "clang", f"--target={TARGETS[abi]}{info['androidApi']}", "-std=c11",
            "-fPIC", "-Werror", "-shared", "-Wl,--no-undefined,-z,max-page-size=16384",
            "-I", install / "include", HERE / "consumer.c", core, "-o", client)
        if "[libffmpeg.so]" not in run(tools / "llvm-readelf", "-d", client):
            raise ValueError("missing DT_NEEDED libffmpeg.so")
        missing = PUBLIC - symbols(client, "--undefined-only")
        if missing:
            raise ValueError(f"consumer lost imports {sorted(missing)}")
    print(f"{abi} C link passed ({info['profile']}, compact={info['compactJni']})", flush=True)
    verify_exports(symbols(core, "--defined-only"), info["compactJni"], args.native_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="project with generated outputs")
    parser.add_argument("--ndk", type=Path, help="override NDK path from manifest")
    parser.add_argument("--require-compact", action="store_true")
    parser.add_argument("--native-only", action="store_true", help="skip current Java method checks")
    parser.add_argument("abis", nargs="*", metavar="ABI", help="default all Android ABIs")
    args = parser.parse_args()
    if set(args.abis) - TARGETS.keys():
        parser.error(f"supported ABIs {list(TARGETS)}")
    if args.native_only:
        print("Skipping current Java method checks", flush=True)
    failed = False
    for abi in args.abis or TARGETS:
        try:
            check(args, abi)
        except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
            print(f"{abi} FAILED {error}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
