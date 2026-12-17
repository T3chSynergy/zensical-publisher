"""Befehl ``new``: neuen Bereich aus der Vorlage anlegen.

Die Vorlage (``vorlage/``) enthält eine Startseite, Hilfeseiten für Autoren und die
empfohlenen Obsidian-Einstellungen. Der Befehl schreibt nur in einen neuen oder leeren
Ordner und überschreibt nichts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from zensical_publisher.discovery import slugify

TEMPLATE = "vorlage"
NAME_PLACEHOLDER = "{name}"
SUBSTITUTED = frozenset({"index.md"})
"""Nur in diesen Dateien (relativ zur Vorlage) wird ``{name}`` ersetzt."""

BLOG_INDEX = "# Neuigkeiten\n"
BLOG_POST = """\
---
categories:
  - Allgemein
---

# Der Blog ist da

Hier erscheinen ab sofort Neuigkeiten aus dem Bereich {name}.

<!-- more -->

Wie Beiträge geschrieben werden, steht unter [Blog](../../hilfe/6-blog.md).
"""


class ScaffoldError(Exception):
    """Zielordner ist nicht leer oder nicht beschreibbar."""


@dataclass(frozen=True)
class Created:
    path: Path
    files: list[str]
    slug: str


def _walk(node: Traversable, prefix: str = "") -> list[tuple[str, Traversable]]:
    out: list[tuple[str, Traversable]] = []
    for child in sorted(node.iterdir(), key=lambda c: c.name):
        rel = f"{prefix}{child.name}"
        if child.is_dir():
            if child.name != "__pycache__":
                out += _walk(child, rel + "/")
        else:
            out.append((rel, child))
    return out


def template_files() -> list[tuple[str, Traversable]]:
    return _walk(files("zensical_publisher").joinpath(TEMPLATE))


def create_area(
    target: Path, name: str, *, blog: bool = False, today: date | None = None
) -> Created:
    """Legt den Bereich ``name`` in ``target`` an (Ordner fehlt oder ist leer)."""
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ScaffoldError(f"Zielordner ist nicht leer: {target}")
    contents: dict[str, str] = {}
    for rel, node in template_files():
        text = node.read_text(encoding="utf-8")
        contents[rel] = text.replace(NAME_PLACEHOLDER, name) if rel in SUBSTITUTED else text
    if blog:
        day = (today or date.today()).isoformat()
        contents["blog/index.md"] = BLOG_INDEX
        contents[f"blog/posts/{day}-der-blog-ist-da.md"] = BLOG_POST.replace(NAME_PLACEHOLDER, name)
    try:
        for rel, text in contents.items():
            path = target / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ScaffoldError(f"Zielordner nicht beschreibbar: {target} ({exc})") from exc
    return Created(target, sorted(contents), slugify(name))
