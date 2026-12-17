"""Befehl ``migrate-blog``: Blog aus dem Vorgängerprojekt aufs native Blog-Plugin umstellen.

Das Vorgängerprojekt hat Beiträge aus ``blog/posts/`` selbst aufbereitet: Monatsordner
``blog/JJJJ-MM/`` mit Kopien der Beiträge, eine erzeugte Übersicht in ``blog/index.md``
und eine Teaser-Tabelle auf der Startseite. Die Migration räumt das auf und lässt nur
übrig, was das Blog-Plugin von Zensical braucht.

Die Quelle bleibt unverändert: Das Ergebnis entsteht in einem neuen Zielordner. Nach
einer Prüfung ersetzt die Administration den alten Ordner durch den neuen.
"""

from __future__ import annotations

import posixpath
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from zensical_publisher.blog import (
    BLOG_DIR,
    POSTS_DIR,
    date_from_name,
    split_front_matter,
    with_date,
)

ARCHIVE_DIR = re.compile(r"^\d{4}-\d{2}$")
ARCHIVE_FILE = re.compile(r"^\d{4}-\d{2}\.md$")
TEASERS = re.compile(
    r"<!-- auto-blog-teasers:start -->.*?<!-- auto-blog-teasers:end -->"
    r"|\{\{\s*latest_teasers\(\s*\d*\s*\)\s*\}\}",
    re.DOTALL,
)
GENERATED_INDEX = ("## Monatsarchive", "# Blog-Archiv")
ARCHIVE_LINK = re.compile(
    r"(?P<pre>\]\((?:[^)\s]*/)?)blog/(?P<month>\d{4}-\d{2})/(?P<file>[^)\s/]+\.md)"
)
DEFAULT_TITLE = "# Blog\n"


class MigrationError(Exception):
    """Quelle ohne Blog oder Zielordner schon vorhanden."""


@dataclass
class Report:
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _relative_link(from_file: str, to_file: str) -> str:
    return posixpath.relpath(to_file, posixpath.dirname(from_file) or ".")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def migrate(source: Path, target: Path) -> Report:
    """Kopiert ``source`` nach ``target`` und stellt dort den Blog um."""
    if not (source / BLOG_DIR / POSTS_DIR).is_dir():
        raise MigrationError(f"Kein Blog gefunden (Ordner {BLOG_DIR}/{POSTS_DIR} fehlt): {source}")
    if target.exists():
        raise MigrationError(f"Zielordner gibt es schon: {target}")
    shutil.copytree(source, target, symlinks=True)
    report = Report()
    _remove_archives(target, report)
    _date_posts(target, report)
    _reset_index(target, report)
    _rewrite_pages(target, report)
    _check_more(target, report)
    return report


def _remove_archives(target: Path, report: Report) -> None:
    blog = target / BLOG_DIR
    for child in sorted(blog.iterdir()):
        if child.is_dir() and ARCHIVE_DIR.match(child.name):
            shutil.rmtree(child)
            report.changes.append(
                f"Monatsarchiv entfernt (erzeugt Zensical selbst): {BLOG_DIR}/{child.name}/"
            )
    for folder in (blog, blog / POSTS_DIR):
        for child in sorted(folder.glob("*.md")):
            if ARCHIVE_FILE.match(child.name):
                child.unlink()
                rel = child.relative_to(target).as_posix()
                report.changes.append(f"Monatsarchiv entfernt (erzeugt Zensical selbst): {rel}")


def _date_posts(target: Path, report: Report) -> None:
    for path in sorted((target / BLOG_DIR / POSTS_DIR).rglob("*.md")):
        rel = path.relative_to(target).as_posix()
        text = _read(path)
        meta, _ = split_front_matter(text)
        if meta is not None and meta.get("date"):
            continue
        if day := date_from_name(path.name):
            path.write_text(with_date(text, day), encoding="utf-8", newline="\n")
            report.changes.append(f"Datum {day} aus dem Dateinamen eingetragen: {rel}")
        else:
            report.warnings.append(f"Beitrag ohne Datum (wird nicht veröffentlicht): {rel}")


def _reset_index(target: Path, report: Report) -> None:
    index = target / BLOG_DIR / "index.md"
    if not index.exists():
        index.write_text(DEFAULT_TITLE, encoding="utf-8", newline="\n")
        report.changes.append(f"{BLOG_DIR}/index.md angelegt")
    elif any(marker in _read(index) for marker in GENERATED_INDEX):
        index.write_text(DEFAULT_TITLE, encoding="utf-8", newline="\n")
        report.changes.append(
            f"Erzeugte Übersicht in {BLOG_DIR}/index.md durch Überschrift ersetzt"
        )


def _rewrite_pages(target: Path, report: Report) -> None:
    blog_index = f"{BLOG_DIR}/index.md"
    for path in sorted(target.rglob("*.md")):
        rel = path.relative_to(target).as_posix()
        if rel.startswith((".obsidian/", ".trash/")):
            continue
        text = _read(path)
        link = f"[Alle Beiträge im Blog]({_relative_link(rel, blog_index)})"
        new, teasers = TEASERS.subn(link, text)
        new, links = ARCHIVE_LINK.subn(rf"\g<pre>{BLOG_DIR}/{POSTS_DIR}/\g<file>", new)
        if new == text:
            continue
        path.write_text(new, encoding="utf-8", newline="\n")
        if teasers:
            report.changes.append(f"Teaser-Liste durch Link auf den Blog ersetzt: {rel}")
        if links:
            report.changes.append(f"{links} Link(s) auf Monatsarchive umgestellt: {rel}")


def _check_more(target: Path, report: Report) -> None:
    without_more = [
        p
        for p in sorted((target / BLOG_DIR / POSTS_DIR).rglob("*.md"))
        if "<!-- more -->" not in _read(p)
    ]
    if without_more:
        report.warnings.append(
            f"{len(without_more)} Beitrag/Beiträge ohne <!-- more -->: "
            "erscheinen vollständig auf der Blog-Übersicht"
        )
