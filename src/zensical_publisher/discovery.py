r"""Aus den Einträgen der Konfiguration die konkreten Websites bilden.

Modus ``folder``: der Ordner selbst. Modus ``subfolders``: jeder Unterordner der ersten
Ebene, außer Verknüpfungen, den in ``ignore`` (z. B. ``.obsidian``) und den in ``exclude``
genannten. Ist der konfigurierte Ordner nicht erreichbar, wird der ganze Eintrag mit
einer Meldung übersprungen; seine Websites bleiben unverändert.
"""

from __future__ import annotations

import errno
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from zensical_publisher.config import (
    RESERVED_SLUGS,
    SLUG_PATTERN,
    SUBFOLDER,
    Config,
    Mode,
    SiteEntry,
)
from zensical_publisher.stage import is_ignored

# Häufige Windows-Fehler beim Zugriff auf eine Freigabe → Hinweis für Admins
_WIN_HINTS = {
    2: "Ordner nicht gefunden: Pfad prüfen.",
    3: "Pfad nicht gefunden: Pfad prüfen.",
    5: "Zugriff verweigert: dem Dienstkonto Leserechte auf Freigabe und Ordner geben.",
    53: "Server oder Freigabe nicht gefunden: Namen, DNS und Erreichbarkeit prüfen.",
    64: "Netzwerkverbindung abgebrochen: Server erreichbar?",
    67: "Freigabe gibt es nicht: Freigabenamen prüfen.",
    86: "Anmeldung am Fileserver fehlgeschlagen: Kennwort des Dienstkontos prüfen.",
    1326: "Anmeldung am Fileserver fehlgeschlagen: Konto oder Kennwort prüfen.",
}
_POSIX_HINTS = {
    errno.ENOENT: "Ordner nicht gefunden: Pfad prüfen.",
    errno.EACCES: "Zugriff verweigert: dem Dienstkonto Leserechte geben.",
}
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def root_problem(root: Path) -> str | None:
    """Warum ein Quellordner nicht nutzbar ist (mit Hinweis), sonst ``None``."""
    try:
        info = root.stat()
    except OSError as exc:
        winerror = getattr(exc, "winerror", None)
        detail = exc.strerror or str(exc)
        if winerror:
            detail = f"{detail} (Windows-Fehler {winerror})"
            hint = _WIN_HINTS.get(winerror)
        else:
            hint = _POSIX_HINTS.get(exc.errno or 0)
        hint = hint or "Pfad prüfen und dem Dienstkonto Leserechte auf Freigabe und Ordner geben."
        return f"Quellordner nicht erreichbar: {root}: {detail}. {hint}"
    if not stat.S_ISDIR(info.st_mode):
        return f"Quellordner ist eine Datei, kein Ordner: {root}"
    return None


def slugify(name: str) -> str:
    """Ordnername → slug: Kleinbuchstaben, Umlaute ausgeschrieben, sonst ``-``."""
    value = name.casefold().translate(_UMLAUTS)
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:64].rstrip("-")


@dataclass(frozen=True)
class Target:
    """Eine konkrete Website."""

    entry: SiteEntry
    name: str
    slug: str
    path: Path
    subfolder: str | None = None


@dataclass(frozen=True)
class Problem:
    """Ein Eintrag oder Unterordner, der keine Website werden kann."""

    entry: SiteEntry
    label: str
    message: str


def _subfolders(entry: SiteEntry, ignore: tuple[str, ...]) -> list[str]:
    names = []
    with os.scandir(entry.path) as it:
        for item in it:
            if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
                continue
            if not item.is_dir(follow_symlinks=False):
                continue
            if is_ignored(item.name, ignore) or is_ignored(item.name, entry.exclude):
                continue
            names.append(item.name)
    return sorted(names, key=str.casefold)


def discover(config: Config, entries: list[SiteEntry]) -> tuple[list[Target], list[Problem]]:
    targets: list[Target] = []
    problems: list[Problem] = []
    for entry in entries:
        if problem := root_problem(entry.path):
            problems.append(Problem(entry, entry.name, problem))
            continue
        if entry.mode is Mode.FOLDER:
            # slug ist im Modus folder Pflicht (von config geprüft)
            targets.append(Target(entry, entry.name, entry.slug or "", entry.path))
            continue
        try:
            names = _subfolders(entry, config.site_value(entry, "ignore"))
        except OSError as exc:
            problems.append(Problem(entry, entry.name, f"Unterordner nicht lesbar: {exc}"))
            continue
        for sub in names:
            slug = entry.slug_template().replace(SUBFOLDER, slugify(sub))
            name = entry.name.replace(SUBFOLDER, sub)
            if not re.match(SLUG_PATTERN, slug) or slug in RESERVED_SLUGS:
                problems.append(Problem(entry, name, f"Kein gültiger slug aus '{sub}': '{slug}'"))
                continue
            targets.append(Target(entry, name, slug, entry.path / sub, sub))

    # Doppelte slugs (z. B. "Ä-Team" und "Ae Team") → keine der beiden veröffentlichen
    by_slug: dict[str, list[Target]] = {}
    for target in targets:
        by_slug.setdefault(target.slug, []).append(target)
    unique = []
    for target in targets:
        same = by_slug[target.slug]
        if len(same) == 1:
            unique.append(target)
        else:
            others = ", ".join(t.name for t in same if t is not target)
            problems.append(
                Problem(target.entry, target.name, f"slug '{target.slug}' doppelt (auch {others})")
            )
    return unique, problems
