"""Fingerabdruck je Website: unveränderte Bereiche werden nicht neu gebaut.

Der Fingerabdruck umfasst Pfad, Größe und Änderungszeit aller Dateien der Quelle (ohne
Inhalte zu lesen, das wäre über SMB teuer), die Einstellungen des Eintrags, die
Vorgabedatei und die Versionen von zensical-publisher und Zensical. Gespeichert wird er
erst nach einem erfolgreichen Lauf. Weicht die ausgelieferte Version vom gespeicherten
Stand ab (Rollback, von Hand gelöscht), wird trotzdem gebaut.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from zensical_publisher import __version__
from zensical_publisher.stage import ALWAYS_BLOCKED, is_ignored

STATE_FILE = "state.json"


@dataclass(frozen=True)
class SiteState:
    fingerprint: str
    release: str | None


def _zensical_version() -> str:
    try:
        return version("zensical")
    except PackageNotFoundError:  # pragma: no cover
        return "?"


def fingerprint(source: Path, ignore: Sequence[str], settings: object) -> str:
    h = hashlib.sha256()
    h.update(f"{__version__}|{_zensical_version()}|{settings}".encode())
    stack = [source]
    while stack:
        current = stack.pop()
        with os.scandir(current) as it:
            entries = sorted(it, key=lambda e: e.name)
        for entry in entries:
            if is_ignored(entry.name, ignore) or is_ignored(entry.name, ALWAYS_BLOCKED):
                continue
            if entry.is_symlink():
                continue
            rel = Path(entry.path).relative_to(source).as_posix()
            if entry.is_dir(follow_symlinks=False):
                h.update(f"D|{rel}\n".encode())
                stack.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                info = entry.stat(follow_symlinks=False)
                h.update(f"F|{rel}|{info.st_size}|{info.st_mtime_ns}\n".encode())
    return h.hexdigest()


class StateStore:
    def __init__(self, state_dir: Path) -> None:
        self.file = state_dir / STATE_FILE
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            raw = {}
        self.sites: dict[str, SiteState] = {}
        for slug, data in (raw.get("sites", {}) if isinstance(raw, dict) else {}).items():
            if isinstance(data, dict) and isinstance(data.get("fingerprint"), str):
                self.sites[slug] = SiteState(data["fingerprint"], data.get("release"))

    def get(self, slug: str) -> SiteState | None:
        return self.sites.get(slug)

    def set(self, slug: str, state: SiteState) -> None:
        self.sites[slug] = state
        self.save()

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        data = {"sites": {slug: asdict(s) for slug, s in sorted(self.sites.items())}}
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.file)
