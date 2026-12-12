"""Stage only the verified SDK version and ABIs, never the whole local repository."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

REPO = Path("android/ffmpeg/build/repo")
GROUP = "com.haoxiqiang.ffmpeg"
CORE = "ffmpeg-android"
MEDIA = "ffmpeg-media3"


def digest(path):
    hasher = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def publications(out, version, abis):
    modules = {}
    with ZipFile(out / f"maven-{version}.zip", "w") as archive:
        for name in (CORE, MEDIA):
            directory = REPO / GROUP.replace(".", "/") / name / version
            prefix = f"{name}-{version}"
            modules[name] = directory / (prefix + ".aar")
            suffixes = [".aar", ".pom", ".module", "-sources.jar"]
            if name == CORE:
                suffixes.extend(f"-{abi}.aar" for abi in abis)
            for suffix in suffixes:
                path = directory / (prefix + suffix)
                archive.write(path, path.relative_to(REPO))
                if suffix.endswith(".aar"):
                    shutil.copyfile(path, out / path.name)

    pom = ElementTree.parse(modules[MEDIA].with_suffix(".pom"))
    deps = {f"{d.findtext('{*}groupId')}:{d.findtext('{*}artifactId')}": d.findtext("{*}version")
            for d in pom.findall("{*}dependencies/{*}dependency")}
    if deps.pop(f"{GROUP}:{CORE}", None) != version:
        raise ValueError("Media3 POM must depend on the same core SDK version")
    return modules, deps


def native_inputs(abis):
    # Retain provenance, omitting absolute paths and the raw configure line.
    result = {}
    for abi in abis:
        info = json.loads(Path(f"output/android/{abi}/manifest.json").read_text())
        root = Path("build/ffmpeg-static")
        if (root / abi / ".inputs").read_text().strip() != info["cacheKey"]:
            raise ValueError(f"Rebuild {abi} to restore its matching FFmpeg license metadata")
        header = (root / "build" / abi / "config.h").read_text()
        license_name = re.search(r'^#define FFMPEG_LICENSE "([^"]+)"', header, re.MULTILINE)
        if not license_name:
            raise ValueError(f"Missing FFMPEG_LICENSE for {abi}")
        fields = ("profile", "androidApi", "ndkVersion", "ffmpegVersion", "revision",
                  "sourceSha256", "externalSources", "externalSha256", "gpl", "assembly")
        settings = {key: info.get(key) for key in fields}
        settings["thinLto"] = info.get("thinLto", False)
        settings["compactJni"] = info.get("compactJni", False)
        settings["ffmpegLicense"] = license_name[1]
        if result and settings != result:
            raise ValueError(f"Inconsistent native configuration for {abi}")
        result = settings
    return result, info


def notices(out, version, modules, info):
    sources = {"ffmpeg": Path(info["sourceDir"])}
    for name, folder in info["externalSources"].items():
        sources[name] = Path("sources") / name / folder
    with ZipFile(out / f"notices-{version}.zip", "w", ZIP_DEFLATED) as archive:
        for name, directory in sources.items():
            files = sorted(p for p in directory.iterdir() if p.is_file() and
                           p.name.upper().startswith(("COPYING", "COPYRIGHT", "LICENSE", "NOTICE", "PATENTS")))
            if name == "libfreetype":
                files.extend(directory / "docs" / f for f in ("LICENSE.TXT", "FTL.TXT", "GPLv2.TXT"))
            if not files:
                raise ValueError(f"No license documents found for {name}")
            for path in files:
                archive.write(path, f"{name}/{path.name}")
        for name, aar in modules.items():
            with ZipFile(aar) as sdk:
                for path in sdk.namelist():
                    if path.startswith("assets/") and path.endswith(".txt"):
                        archive.writestr(f"{name}/{Path(path).name}", sdk.read(path))
        archive.write(Path(info["ndk"]) / "NOTICE", "ndk/NOTICE")
        return archive.namelist()


def main(version, *abis):
    if not abis or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?", version):
        sys.exit("Usage: bundle.py X.Y.Z[-qualifier] ABI ...")
    destination = Path("android/build/releases") / version
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        out = Path(work)
        native, info = native_inputs(abis)
        modules, deps = publications(out, version, abis)
        files = notices(out, version, modules, info)
        inventory = dict(sdkVersion=version, abis=abis, native=native,
                         directMavenDependencies=deps, licenseFiles=files)
        (out / "dependencies.json").write_text(json.dumps(inventory, indent=2) + "\n")
        checksums = "".join(f"{digest(p)}  {p.name}\n" for p in sorted(out.iterdir()))
        (out / "SHA256SUMS").write_text(checksums)
        if destination.exists():
            shutil.rmtree(destination)
        out.rename(destination)
    print(f"Prepared {destination}")


if __name__ == "__main__":
    main(*sys.argv[1:])
