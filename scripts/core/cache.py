"""Rotate inactive per-ABI builds without changing absolute configure paths."""
import os
from pathlib import Path
import re
import shutil
import sys

stage, wanted, *trees = sys.argv[1:]
active = [Path(tree) for tree in trees]
slots = Path(os.environ["BUILD_DIR"]) / "cache" / stage / os.environ["ANDROID_ABI"]
limit = int(os.environ["CACHE_KEEP"])
stamp = active[0] / ".inputs"
current = stamp.read_text().strip() if stamp.is_file() else ""


def discard(path):
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


if wanted == "clean" or limit == 0:
    discard(slots)
    if wanted == "clean":
        for tree in active:
            discard(tree)
    sys.exit()

if current != wanted:
    # Move the stamp last so an interrupted rotation cannot activate a partial pair.
    if re.fullmatch("[0-9a-f]{64}", current) and all(t.is_dir() for t in active):
        previous = slots / current
        discard(previous)
        previous.mkdir(parents=True)
        for i in reversed(range(len(active))):
            active[i].rename(previous / str(i))
    saved = slots / wanted
    if saved.is_dir():
        if all((saved / str(i)).is_dir() for i in range(len(active))):
            for i in reversed(range(len(active))):
                discard(active[i])
                active[i].parent.mkdir(parents=True, exist_ok=True)
                (saved / str(i)).rename(active[i])
        discard(saved)

# The newest inactive entries are the ones most recently switched away from.
entries = sorted(slots.glob("*"), key=lambda path: path.stat().st_mtime_ns, reverse=True)
for entry in entries[limit:]:
    discard(entry)
