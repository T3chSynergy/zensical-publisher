"""Markdown im Arbeitsordner aufbereiten: Obsidian übersetzen, Dateilisten erzeugen."""

from __future__ import annotations

from pathlib import Path

from zensical_publisher import listfiles, obsidian
from zensical_publisher.findings import Finding

MARKDOWN_SUFFIXES = frozenset({".md", ".markdown"})


def transform(docs: Path) -> list[Finding]:
    """Bearbeitet alle Markdown-Dateien unter ``docs`` (nur im Arbeitsordner aufrufen!)."""
    files = listfiles.site_files(docs)
    findings: list[Finding] = []
    for rel in files:
        if Path(rel).suffix.casefold() not in MARKDOWN_SUFFIXES:
            continue
        path = docs / rel
        try:
            original = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            findings.append(Finding(rel, 1, "keine UTF-8-Datei, unverändert übernommen"))
            continue
        text = original.replace("\r\n", "\n")
        converted = obsidian.convert(text, rel, files)
        expanded = listfiles.expand(converted.text, rel, files)
        findings += converted.findings + expanded.findings
        if expanded.text != original:
            path.write_text(expanded.text, encoding="utf-8")
    return findings
