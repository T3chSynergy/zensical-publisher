"""Alten und neuen Stand im Parallelbetrieb vergleichen (``compare``).

Im Parallelbetrieb veröffentlicht der Publisher in einen Unterpfad der bestehenden
Site (z. B. ``_neu``), die alte Lösung läuft weiter. ``compare`` stellt je Website
gegenüber:

- Seiten (``.html``) und Anhänge (alle übrigen Dateien außer dem, was Zensical und
  der Publisher selbst erzeugen) aus dem alten Ordner, die im neuen fehlen,
- Verweise im neuen Stand, die ins Leere zeigen.

Gelesen wird nur; geschrieben wird nichts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from zensical_publisher.mermaid import ASSET_DIR
from zensical_publisher.publish import MARKER

# Erzeugt von Zensical oder vom Publisher, kein Inhalt der Autoren
GENERATED_DIRS = frozenset({"assets", "search", "stylesheets", "javascripts", ASSET_DIR})
GENERATED_FILES = frozenset({"web.config", MARKER, "sitemap.xml", "sitemap.xml.gz", "objects.inv"})
SKIP_DIRS = frozenset({"_releases", "_vorschau"})
MAX_LIST = 20


@dataclass
class SiteComparison:
    slug: str
    old: Path | None
    new: Path
    old_pages: int = 0
    new_pages: int = 0
    old_files: int = 0
    new_files: int = 0
    missing_pages: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    broken_links: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.old is not None and not (
            self.missing_pages or self.missing_files or self.broken_links
        )


def _content(root: Path) -> tuple[set[str], set[str]]:
    """Seiten und Anhänge als relative Pfade (klein geschrieben, wie der IIS sie findet)."""
    pages: set[str] = set()
    files: set[str] = set()
    for item in root.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(root)
        if rel.parts[0] in GENERATED_DIRS or item.name in GENERATED_FILES:
            continue
        key = rel.as_posix().casefold()
        (pages if item.suffix.casefold() in {".html", ".htm"} else files).add(key)
    return pages, files


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        wanted = {"a": "href", "link": "href", "img": "src", "script": "src", "source": "src"}
        name = wanted.get(tag)
        for key, value in attrs:
            if key == name and value:
                self.links.append(value)


def _target(page: PurePosixPath, link: str) -> PurePosixPath | None:
    """Ziel eines relativen Verweises (relativ zur Website), sonst ``None``."""
    parts = urlsplit(link)
    if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
        return None
    path = unquote(parts.path)
    resolved: list[str] = []
    for part in (page.parent / path).parts:
        if part == "..":
            if not resolved:
                return PurePosixPath("..")  # zeigt aus der Website hinaus
            resolved.pop()
        elif part != ".":
            resolved.append(part)
    target = PurePosixPath(*resolved) if resolved else PurePosixPath()
    if path.endswith("/") or not target.name:
        target = target / "index.html"
    return target


def broken_links(root: Path) -> list[str]:
    """Relative Verweise in den HTML-Seiten, deren Ziel im Ordner fehlt."""
    existing = {p.relative_to(root).as_posix().casefold() for p in root.rglob("*") if p.is_file()}
    dirs = {p.relative_to(root).as_posix().casefold() for p in root.rglob("*") if p.is_dir()}
    found: list[str] = []
    for page in sorted(root.rglob("*.html")):
        rel = PurePosixPath(page.relative_to(root).as_posix())
        if rel.parts[0] in GENERATED_DIRS:
            continue
        parser = _Links()
        parser.feed(page.read_text(encoding="utf-8", errors="replace"))
        for link in dict.fromkeys(parser.links):
            target = _target(rel, link)
            if target is None:
                continue
            key = target.as_posix().casefold()
            if key in existing or (key in dirs and f"{key}/index.html" in existing):
                continue
            found.append(f"{rel}: {link}")
    return found


def _find(parent: Path, name: str) -> Path | None:
    exact = parent / name
    if exact.is_dir():
        return exact
    if parent.is_dir():
        for child in parent.iterdir():
            if child.is_dir() and child.name.casefold() == name.casefold():
                return child
    return None


def old_targets(plan: Path) -> dict[str, Path]:
    """slug → alter Zielordner aus dem Plan von ``import``."""
    data = json.loads(plan.read_text(encoding="utf-8-sig"))
    return {a["slug"]: Path(a["old_target"]) for a in data.get("areas", []) if a.get("old_target")}


def new_sites(root: Path) -> list[str]:
    """Websites im neuen Stand (Ordner mit Versionsmarkierung des Publishers)."""
    if not root.is_dir():
        return []
    return sorted(
        d.name
        for d in root.iterdir()
        if d.is_dir() and d.name not in SKIP_DIRS and (d / MARKER).is_file()
    )


def compare_site(slug: str, new: Path, old: Path | None) -> SiteComparison:
    result = SiteComparison(slug, old, new)
    new_pages, new_files = _content(new)
    result.new_pages, result.new_files = len(new_pages), len(new_files)
    result.broken_links = broken_links(new)
    if old is not None:
        old_pages, old_files = _content(old)
        result.old_pages, result.old_files = len(old_pages), len(old_files)
        result.missing_pages = sorted(old_pages - new_pages)
        result.missing_files = sorted(old_files - new_files)
    return result


def compare(
    new_root: Path, old_root: Path | None, targets: dict[str, Path], only: str | None = None
) -> list[SiteComparison]:
    results = []
    for slug in new_sites(new_root):
        if only is not None and slug != only:
            continue
        old = targets.get(slug)
        if old is None and old_root is not None:
            old = _find(old_root, slug)
        if old is not None and not old.is_dir():
            old = None
        results.append(compare_site(slug, new_root / slug, old))
    return results


def _limited(items: list[str]) -> list[str]:
    more = len(items) - MAX_LIST
    return items[:MAX_LIST] + ([f"... und {more} weitere"] if more > 0 else [])


def report(results: list[SiteComparison]) -> list[str]:
    lines: list[str] = []
    for r in results:
        state = "OK" if r.ok else "prüfen"
        if r.old is None:
            lines.append(f"[{state}] {r.slug}: kein alter Ordner gefunden")
        else:
            lines.append(
                f"[{state}] {r.slug}: Seiten alt {r.old_pages} / neu {r.new_pages}, "
                f"Anhänge alt {r.old_files} / neu {r.new_files}"
            )
        sections = (
            ("Seite fehlt im neuen Stand", r.missing_pages),
            ("Anhang fehlt im neuen Stand", r.missing_files),
            ("Verweis ins Leere", r.broken_links),
        )
        for title, items in sections:
            lines.extend(f"    {title}: {item}" for item in _limited(items))
    return lines
