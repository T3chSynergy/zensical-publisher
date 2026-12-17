"""Quelle gefiltert in den Arbeitsordner kopieren.

Die Quelle wird nur gelesen. Verknüpfungen (Symlinks, Junctions) werden nicht verfolgt,
damit nichts außerhalb des Quellordners veröffentlicht wird.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

# Nie aus der Quelle übernehmen: Eine web.config von Autoren könnte Zugriffsregeln aushebeln.
ALWAYS_BLOCKED = ("web.config",)


class StageError(Exception):
    """Quelle fehlt, ist kein Ordner oder ist leer."""


@dataclass
class StageResult:
    files: int = 0
    bytes: int = 0
    skipped_links: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)


def is_ignored(name: str, patterns: Sequence[str]) -> bool:
    """Datei- oder Ordnername passt auf ein Muster (ohne Groß-/Kleinschreibung)."""
    folded = name.casefold()
    return any(fnmatch.fnmatchcase(folded, p.casefold()) for p in patterns)


def _is_link(entry: os.DirEntry[str]) -> bool:
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)
    return bool(is_junction and is_junction())


def stage(source: Path, target: Path, ignore: Sequence[str]) -> StageResult:
    """Kopiert ``source`` nach ``target`` (wird vorher geleert) und filtert ``ignore``."""
    if not source.is_dir():
        raise StageError(f"Quellordner nicht erreichbar oder kein Ordner: {source}")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    result = StageResult()
    stack = [(source, target)]
    while stack:
        src_dir, dst_dir = stack.pop()
        try:
            entries = sorted(os.scandir(src_dir), key=lambda e: e.name)
        except OSError:
            result.unreadable.append(str(src_dir.relative_to(source)))
            continue
        for entry in entries:
            if is_ignored(entry.name, ignore):
                continue
            rel = Path(entry.path).relative_to(source).as_posix()
            if is_ignored(entry.name, ALWAYS_BLOCKED):
                result.blocked.append(rel)
                continue
            if _is_link(entry):
                result.skipped_links.append(rel)
                continue
            dst = dst_dir / entry.name
            if entry.is_dir(follow_symlinks=False):
                dst.mkdir()
                stack.append((Path(entry.path), dst))
            elif entry.is_file(follow_symlinks=False):
                try:
                    shutil.copy2(entry.path, dst)
                except OSError:
                    result.unreadable.append(rel)
                    continue
                result.files += 1
                result.bytes += dst.stat().st_size

    if result.files == 0:
        raise StageError(f"Quellordner ist leer (nach Filter): {source}")
    return result
