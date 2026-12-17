"""Neutralitätsprüfung: sucht verbotene Begriffe in allen Dateien des Repos.

Das Repository ist öffentlich und darf keine Hinweise auf die Organisation dahinter
enthalten (siehe CLAUDE.md). Die Liste der verbotenen Begriffe liegt deshalb **nicht**
im Repository, sondern

- lokal in ``.neutral-terms.txt`` (von Git ignoriert), oder
- in der Umgebungsvariable ``NEUTRAL_TERMS`` (in GitHub Actions als Secret).

Eine Zeile je Begriff, ohne Groß-/Kleinschreibung, ``#`` leitet Kommentare ein.
Gefundene Begriffe werden nur mit ihrer Nummer gemeldet, nie im Klartext, weil die
Ausgabe von GitHub Actions öffentlich ist.

Aufruf: ``python scripts/check_neutral.py [--commits BEREICH]``
Exit-Code 0 = nichts gefunden (oder keine Liste vorhanden), 1 = Treffer.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

TERMS_FILE = ".neutral-terms.txt"
TERMS_ENV = "NEUTRAL_TERMS"


def parse_terms(text: str) -> list[str]:
    """Begriffe aus einer Liste lesen: eine Zeile je Begriff, Kommentare mit ``#``."""
    terms = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            terms.append(line.casefold())
    return terms


def load_terms(root: Path) -> list[str]:
    if env := os.environ.get(TERMS_ENV):
        return parse_terms(env)
    path = root / TERMS_FILE
    if path.is_file():
        return parse_terms(path.read_text(encoding="utf-8"))
    return []


def find_hits(name: str, text: str, terms: Sequence[str]) -> Iterable[tuple[str, int, int]]:
    """Liefert (Name, Zeile, Nummer des Begriffs ab 1) für jeden Treffer."""
    for lineno, line in enumerate(text.splitlines(), start=1):
        folded = line.casefold()
        for index, term in enumerate(terms, start=1):
            if term in folded:
                yield name, lineno, index


def git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - feste Argumente, kein Shell-Aufruf
        ["git", *args],  # noqa: S607 - git aus PATH ist gewollt
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout


def tracked_files(root: Path) -> list[str]:
    return [p for p in git(root, "ls-files", "-z").split("\0") if p]


def scan_files(root: Path, terms: Sequence[str]) -> list[tuple[str, int, int]]:
    hits: list[tuple[str, int, int]] = []
    for name in tracked_files(root):
        path = root / name
        if name == TERMS_FILE or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # Binärdateien (Bilder, PDF) werden nicht durchsucht
        # Auch der Dateipfad selbst darf keinen Begriff enthalten
        hits.extend(find_hits(name, name, terms))
        hits.extend(find_hits(name, text, terms))
    return hits


def scan_commits(root: Path, rev_range: str, terms: Sequence[str]) -> list[tuple[str, int, int]]:
    hits: list[tuple[str, int, int]] = []
    for sha in git(root, "rev-list", rev_range).split():
        message = git(root, "log", "-1", "--format=%an%n%ae%n%B", sha)
        hits.extend(find_hits(f"Commit {sha[:10]}", message, terms))
    return hits


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Wurzel des Repositorys")
    parser.add_argument(
        "--commits", metavar="BEREICH", help="zusätzlich Commits prüfen, z. B. origin/main..HEAD"
    )
    args = parser.parse_args(argv)
    root: Path = args.root

    terms = load_terms(root)
    if not terms:
        print(f"Neutralitätsprüfung übersprungen: keine Liste ({TERMS_FILE} oder {TERMS_ENV}).")
        return 0

    hits = scan_files(root, terms)
    if args.commits:
        hits.extend(scan_commits(root, args.commits, terms))

    for name, lineno, index in hits:
        print(f"{name}:{lineno}: verbotener Begriff Nr. {index}", file=sys.stderr)
    if hits:
        print(f"Neutralitätsprüfung: {len(hits)} Treffer.", file=sys.stderr)
        return 1
    print(f"Neutralitätsprüfung: {len(terms)} Begriffe geprüft, keine Treffer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
