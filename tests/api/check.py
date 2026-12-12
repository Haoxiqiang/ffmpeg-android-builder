"""Compare the public Java API of the core and Media3 release AARs."""
import argparse
import difflib
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
ANDROID = HERE.parents[1] / "android"
BASELINE = HERE / "public.txt"


def signatures(module, directory):
    aar = ANDROID / module / "build/outputs/aar" / f"{module}-release.aar"
    if not aar.is_file():
        sys.exit(f"Missing {aar}. Run ./android/gradlew -p android :{module}:assembleRelease")
    jar = directory / f"{module}.jar"
    with ZipFile(aar) as archive:
        jar.write_bytes(archive.read("classes.jar"))
    with ZipFile(jar) as archive:
        classes = sorted(name[:-6].replace("/", ".") for name in archive.namelist()
                         if name.endswith(".class"))
    # javap prints package-private classes too. Keep only public types, including
    # nested classes and callback interfaces. No Android runtime is needed.
    output = subprocess.check_output(
        ["javap", "-J-Duser.language=en", "-public", "-constants",
         "-classpath", str(jar), *classes], text=True)
    blocks = re.findall(r"^public .*?^}", output, re.MULTILINE | re.DOTALL)
    if not blocks:
        sys.exit(f"No public Java classes found in {aar}")
    return f"# {module}\n" + "\n".join(blocks) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="replace the reviewed baseline")
    args = parser.parse_args()
    with TemporaryDirectory() as work:
        actual = "\n".join(signatures(module, Path(work)) for module in ("ffmpeg", "ffmpeg-media3"))
    if args.update:
        BASELINE.write_text(actual)
        print(f"Review API changes in {BASELINE}")
        return
    expected = BASELINE.read_text()
    if expected != actual:
        sys.stderr.writelines(difflib.unified_diff(
            expected.splitlines(True), actual.splitlines(True), "tests/api/public.txt", "release AARs"))
        sys.exit("Public API changed. Review compatibility before updating the baseline.")
    print("Core and Media3 public APIs match tests/api/public.txt")


if __name__ == "__main__":
    main()
