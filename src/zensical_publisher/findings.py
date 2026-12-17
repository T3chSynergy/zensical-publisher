"""Hinweise an Autoren mit Datei und Zeile (z. B. nicht auflösbarer Wikilink)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    file: str
    """Pfad relativ zum Bereich, mit ``/``."""
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.message}"
