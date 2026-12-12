"""Attribute Android lld -Map input sections to archives, objects and symbols.

Sizes estimate contributions after stripping. They exclude ELF headers, padding
between inputs, debug tables and zero-fill storage. Symbols can alias each other
and never contribute a second time to object or archive totals.
"""
from collections import Counter
from heapq import nlargest
from pathlib import Path
import re


ROW = re.compile(r"^\s*[\da-f]+\s+[\da-f]+\s+([\da-f]+)\s+\d+( +)(\S.*)$", re.I)
MEMBER = re.compile(r"(.+\.a)\((.+)\)")
EXCLUDE = (".bss", ".tbss", ".relro_padding", ".debug", ".zdebug", ".comment",
           ".symtab", ".strtab", ".shstrtab")


def summarize(path: Path) -> dict:
    archives = Counter()
    objects = Counter()
    symbols = []
    other = 0
    section = owner = None
    with path.open() as stream:
        if next(stream, "").split() != "VMA LMA Size Align Out In Symbol".split():
            raise ValueError(f"{path}: expected an ELF lld map")
        for number, line in enumerate(stream, 2):
            if not line.strip():
                continue
            match = ROW.fullmatch(line.rstrip())
            if not match:
                raise ValueError(f"{path}:{number}: invalid lld row")
            raw_size, padding, label = match.groups()
            size = int(raw_size, 16)
            # lld prints Out, In and Symbol at successive 8-character stops.
            # Use padding after Align because 32- and 64-bit VMA widths differ.
            if len(padding) == 1:
                section, owner = label, None
            elif len(padding) == 9 and section:
                source, sep, suffix = label.rpartition(":(")
                if not source or not sep or not suffix.endswith(")"):
                    raise ValueError(f"{path}:{number}: missing input section")
                member = MEMBER.fullmatch(source)
                owner = Path(source).name
                if member:
                    archive = Path(member[1]).name
                    owner = f"{archive}({member[2]})"
                if size and not section.startswith(EXCLUDE):
                    if member:
                        archives[archive] += size
                    else:
                        other += size
                    if source != "<internal>":
                        objects[owner] += size
            elif len(padding) == 17 and owner:
                if size and not section.startswith(EXCLUDE):
                    symbols.append(dict(name=label, object=owner, bytes=size))
            else:
                raise ValueError(f"{path}:{number}: unexpected lld column or row order")
    if not objects:
        raise ValueError(f"{path}: no linked object contributions")
    return dict(archive_bytes=dict(archives.most_common()), non_archive_bytes=other,
                top_objects=[dict(name=n, bytes=b) for n, b in objects.most_common(20)],
                top_symbols=nlargest(20, symbols, key=lambda s: s["bytes"]))
