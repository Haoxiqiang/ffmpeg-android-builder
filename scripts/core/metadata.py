"""Build input fingerprints and per-ABI reports. Only uses the Python standard library."""
import hashlib
import json
import os
from pathlib import Path
import sys

env = os.environ
base = Path(env["BASE_DIR"])
abi = env["ANDROID_ABI"]
target = env["BUILD_TARGET"]
libraries = env["FFMPEG_EXTERNAL_LIBRARIES"].split()
ndk = Path(env["ANDROID_NDK_HOME"])
inputs = dict(abi=abi, androidApi=int(env["ANDROID_PLATFORM"]),
              profile=env["FFMPEG_BUILD_PROFILE"], sourceDir=env["SOURCES_DIR_ffmpeg"],
              sourceType=env["FFMPEG_SOURCE_TYPE"], source=env["FFMPEG_SOURCE_VALUE"],
              revision=env["SOURCE_REVISION"], ndk=str(ndk),
              ndkVersion=(ndk / "source.properties").read_text().split("Pkg.Revision = ")[1].splitlines()[0],
              sourceSha256=env.get("SOURCE_SHA256_ffmpeg") if env["FFMPEG_SOURCE_TYPE"] == "TAR" else None,
              externalSha256={lib: env.get("SOURCE_SHA256_" + lib) for lib in libraries},
              externalLibraries=libraries,
              externalSources={lib: Path(env["SOURCES_DIR_" + lib]).name for lib in libraries},
              gpl=env["FFMPEG_GPL_ENABLED"] == "true",
              thinLto=env["THIN_LTO"] == "true",
              assembly=env["ASM_MODE"], mode="shared" if target == "shared" else "static",
              profileFlags=env["FFMPEG_PROFILE_CONFIGURATION_FLAGS"].split())


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(data, paths):
    files = {str(p.relative_to(base)): digest(p) for p in paths if p.is_file()}
    return hashlib.sha256(json.dumps([data, files], sort_keys=True).encode()).hexdigest()


if sys.argv[1] in ("key", "external"):
    scripts = base / "scripts"
    # Key the resolved options above, not unrelated versions and profile definitions.
    paths = [scripts / "export-build-variables.sh", scripts / "export-host-variables.sh",
             scripts / "core/native.sh"]
    if sys.argv[1] == "external":
        inputs = {k: inputs[k] for k in ("abi", "androidApi", "ndk", "ndkVersion",
                                         "externalLibraries", "externalSources", "externalSha256")}
    else:
        builder = "build.sh" if target == "shared" else "build-static.sh"
        paths.extend([scripts / "ffmpeg" / builder, scripts / "ffmpeg/prepare-config.sh"])
        inputs["externalChecksums"] = digest(Path(env["INSTALL_DIR"]) / ".checksums")
    for component in libraries:
        paths.extend((scripts / component).glob("*.sh"))
        paths.extend((scripts / component).glob("*.cmake"))
    print(fingerprint(inputs, paths))
elif sys.argv[1] == "jni":
    paths = [base / "scripts/core/android.sh"]
    paths.extend((base / "cmake/ffmpeg-shared").rglob("*"))
    checksums = Path(env["FFMPEG_ROOT"]) / ".checksums"
    print(fingerprint([env["NATIVE_KEY"], digest(checksums), env["COMPACT_JNI"]], paths))
elif sys.argv[1] == "published":
    root = Path(env["FFMPEG_ROOT"])
    dest = Path(sys.argv[2])
    expected = {}
    for line in (root / ".checksums").read_text().splitlines():
        checksum, name = line.split(maxsplit=1)
        path = Path(name.lstrip("*"))
        if root in path.parents:
            group, *parts = path.relative_to(root).parts
            expected[dest / group / abi / Path(*parts)] = checksum
    actual = {p for group in ("lib", "include") for p in (dest / group / abi).rglob("*")
              if p.is_file() or p.is_symlink()}
    if not expected or actual != expected.keys() or any(
            p.is_symlink() or digest(p) != checksum for p, checksum in expected.items()):
        sys.exit(1)
else:
    root = Path(env["FFMPEG_ROOT"])
    version_header = root / "include/libavutil/ffversion.h"
    inputs["ffmpegVersion"] = next(line.split('"')[1] for line in version_header.read_text().splitlines()
                                   if line.startswith("#define FFMPEG_VERSION "))
    if inputs["sourceType"] == "TAR" and inputs["ffmpegVersion"] != inputs["source"]:
        sys.exit(f"Installed FFmpeg version does not match {inputs['source']}")
    artifacts = sorted((root / "lib").glob("*.so" if target == "shared" else "*.a"))
    inputs.update(ccache=env["USE_CCACHE"] == "true", compactJni=env["COMPACT_JNI"] == "true",
                  target=target, cacheKey=env["NATIVE_KEY"], installRoot=str(root),
                  elapsedSeconds=int(sys.argv[2]), cacheHit=env["CACHE_HIT"] == "true",
                  artifacts={p.name: p.stat().st_size for p in artifacts})
    stages = ["external", "ffmpeg", "publish"]
    hits = {"external": env["EXTERNAL_HIT"] == "true", "ffmpeg": inputs["cacheHit"]}
    if target in ("android", "aar"):
        stages.extend(["jni", "verify"])
        hits["jni"] = env["JNI_HIT"] == "true"
    times = [float(env["TIME_" + name]) for name in ["start"] + stages]
    inputs.update(cache=hits, timings={name: round(end - start, 3)
                                     for name, start, end in zip(stages, times, times[1:])})
    config = root.parent / "build" / abi / "ffbuild/config.mak"
    inputs["configure"] = next(line.partition("=")[2] for line in config.read_text().splitlines()
                               if line.startswith("FFMPEG_CONFIGURATION="))
    if target in ("android", "aar"):
        library = Path(env["CMAKE_OUTPUT_DIR"]) / "libffmpeg.so"
        inputs.update(sha256=digest(library), sizeBytes=library.stat().st_size,
                      dependencies=Path(env["DYNAMIC_REPORT"]).read_text().splitlines(),
                      jniKey=env["JNI_KEY"])
    print(json.dumps(inputs, indent=2))
