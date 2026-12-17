"""Mermaid-Diagramme ohne Internet.

Zensical lädt die Mermaid-Bibliothek beim Anzeigen eines Diagramms aus dem Internet,
außer sie ist schon auf der Seite geladen. Ist ``zensical.mermaid_js`` gesetzt,
kopiert der Publisher diese Datei in jede Website mit Diagrammen und bindet sie über
``extra_javascript`` ein. Die Datei stammt aus dem npm-Paket ``mermaid``
(``dist/mermaid.min.js``, MIT-Lizenz) und wird bei der Installation bereitgestellt.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

ASSET_DIR = "_zensical-publisher"
FILE_NAME = "mermaid.min.js"
BLOCK = re.compile(r"^[ \t>]*(?:`{3,}|~{3,})[ \t]*mermaid\b", re.MULTILINE)
MARKDOWN_SUFFIXES = frozenset({".md", ".markdown"})


def uses_mermaid(docs: Path) -> bool:
    return any(
        BLOCK.search(path.read_text(encoding="utf-8-sig", errors="replace"))
        for path in docs.rglob("*")
        if path.suffix.casefold() in MARKDOWN_SUFFIXES and path.is_file()
    )


def install(docs: Path, script: Path) -> str:
    """Kopiert ``script`` in den Arbeitsordner; Rückgabe: Pfad für ``extra_javascript``."""
    target = docs / ASSET_DIR / FILE_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(script, target)
    return f"{ASSET_DIR}/{FILE_NAME}"


def version_key(script: Path | None) -> str:
    """Teil des Fingerabdrucks: neue Bibliothek → Websites neu bauen."""
    if script is None:
        return ""
    try:
        info = script.stat()
    except OSError:
        return "fehlt"
    return f"{info.st_size}|{info.st_mtime_ns}"
