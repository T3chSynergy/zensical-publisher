"""Direktive ``[listfiles: …]``: Dateilisten beim Bauen erzeugen.

Syntax (wie im Vorgängerprojekt, damit vorhandene Seiten weiter funktionieren)::

    [listfiles: protokolle/*.{pdf,docx}]
    [listfiles: {*,**/*} | exclude={*,**/*}.md | exclude={assets/**,**/assets/**}]
    [listfiles: {*,**/*} | view=tree | sort=desc]

Globs gelten relativ zur Markdown-Datei: ``*`` und ``?`` innerhalb eines Ordners,
``**`` über Ordner hinweg, ``{a,b}`` als Alternativen. ``..`` ist erlaubt, solange der
Pfad im Bereichsordner bleibt; absolute Pfade werden abgelehnt. Die Direktive wird nur
im Arbeitsordner ersetzt, nie in der Quelle.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from zensical_publisher.findings import Finding

# Direktive, optional gefolgt von einem früher erzeugten Block (wird ersetzt), oder ein
# erzeugter Block allein (Vorgängerprojekt hat die Direktive durch den Block ersetzt).
BLOCK = (
    r"<!-- auto-listfiles:(?:spec|pattern) (?P<{name}>[^\n]+?) -->\n"
    r"<!-- auto-listfiles:start -->.*?<!-- auto-listfiles:end -->[ \t]*$"
)
DIRECTIVE = re.compile(
    r"^[ \t]*\[listfiles:\s*(?P<spec>[^\]\r\n]+?)\s*\][ \t]*$"
    r"(?:\n(?:" + BLOCK.format(name="old") + r"|<!-- auto-listfiles:start -->.*?"
    r"<!-- auto-listfiles:end -->[ \t]*$))?"
    r"|^" + BLOCK.format(name="legacy"),
    re.MULTILINE | re.DOTALL,
)
BRACES = re.compile(r"^(?P<prefix>.*)\{(?P<items>[^{}]+)\}(?P<suffix>.*)$")


@dataclass(frozen=True)
class Spec:
    glob: str
    excludes: tuple[str, ...] = ()
    sort_desc: bool = False
    tree: bool = False

    def normalized(self) -> str:
        parts = [self.glob, *(f"exclude={e}" for e in self.excludes)]
        if self.tree:
            parts.append("view=tree")
        if self.sort_desc:
            parts.append("sort=desc")
        return " | ".join(parts)


@dataclass(frozen=True)
class Entry:
    name: str
    rel: str
    """Pfad relativ zur Markdown-Datei, mit ``/``."""


@dataclass
class Result:
    text: str
    findings: list[Finding] = field(default_factory=list)


def parse_spec(text: str) -> Spec:
    glob, *options = (p.strip() for p in text.replace("\n", "").split("|"))
    excludes: list[str] = []
    sort_desc = tree = False
    for option in options:
        key, _, value = option.partition("=")
        key, value = key.strip().casefold(), value.strip()
        if key == "exclude" and value:
            excludes.append(value)
        elif key == "view":
            tree = value.casefold() == "tree"
        elif key in {"sort", "order"}:
            if value.casefold() in {"desc", "ab", "absteigend", "descending"}:
                sort_desc = True
            elif value.casefold() in {"asc", "auf", "aufsteigend", "ascending"}:
                sort_desc = False
    return Spec(glob, tuple(excludes), sort_desc, tree)


def expand_braces(pattern: str) -> list[str]:
    """``a/*.{pdf,docx}`` → ``a/*.pdf``, ``a/*.docx`` (auch mehrere Klammern)."""
    match = BRACES.match(pattern)
    if not match:
        return [pattern]
    out: list[str] = []
    for item in match.group("items").split(","):
        out.extend(expand_braces(match.group("prefix") + item.strip() + match.group("suffix")))
    return out


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    normalized = pattern.replace("\\", "/").strip().removeprefix("./")
    out, i = ["^"], 0
    while i < len(normalized):
        ch = normalized[i]
        if normalized.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        out.append("[^/]*" if ch == "*" else "[^/]" if ch == "?" else re.escape(ch))
        i += 1
    out.append("$")
    return re.compile("".join(out), re.IGNORECASE)


def _literal_prefix(pattern: str) -> str:
    segments = []
    for segment in pattern.replace("\\", "/").strip().split("/"):
        if "*" in segment or "?" in segment:
            break
        segments.append(segment)
    return "/".join(segments)


def _within(path: str, root: str) -> bool:
    """Beide Pfade normalisiert und relativ zum Bereich (``/``-getrennt)."""
    return root in {"", "."} or path == root or path.startswith(root + "/")


def _norm(path: str) -> str | None:
    """Normalisiert einen Bereichs-relativen Pfad; ``None``, wenn er den Bereich verlässt."""
    normalized = posixpath.normpath(path)
    if normalized == ".":
        return ""
    if normalized == ".." or normalized.startswith("../") or normalized.startswith("/"):
        return None
    return normalized


def find_entries(md_rel: str, all_files: Sequence[str], spec: Spec) -> list[Entry] | None:
    """Passende Dateien; ``None``, wenn ein Glob den Bereich verlässt."""
    md_dir = posixpath.dirname(md_rel)
    includes = []
    for pattern in expand_braces(spec.glob.strip()):
        clean = pattern.replace("\\", "/").strip()
        if not clean or clean.startswith("/") or re.match(r"^[A-Za-z]:", clean):
            return None
        root = _norm(posixpath.join(md_dir, _literal_prefix(clean)))
        if root is None:
            return None
        includes.append((glob_to_regex(clean), root.casefold()))
    excludes = [glob_to_regex(p) for e in spec.excludes for p in expand_braces(e.strip()) if p]

    found: dict[str, Entry] = {}
    for file_rel in all_files:
        rel = posixpath.relpath(file_rel, md_dir or ".")
        for regex, root in includes:
            if _within(file_rel.casefold(), root) and regex.match(rel):
                if not any(x.match(rel) for x in excludes):
                    found.setdefault(rel, Entry(posixpath.basename(file_rel), rel))
                break
    entries = sorted(found.values(), key=lambda e: (e.name.casefold(), e.rel.casefold()))
    return entries[::-1] if spec.sort_desc else entries


def link_path(rel: str) -> str:
    return "/".join(quote(s, safe="") for s in rel.split("/") if s)


def intro_line(glob: str) -> str:
    pattern = glob.strip().replace("\\", "/")
    if m := re.match(r"^(?P<dir>.+)/\*\.(?P<ext>[A-Za-z0-9]+)$", pattern):
        return f"Dateien in `{m['dir']}` vom Typ `.{m['ext'].lower()}`:"
    if m := re.match(r"^(?P<dir>.+)/\*\.\{(?P<exts>[A-Za-z0-9,\s]+)\}$", pattern):
        exts = ", ".join(f"`.{e.strip().lower()}`" for e in m["exts"].split(",") if e.strip())
        return f"Dateien in `{m['dir']}` vom Typ {exts}:"
    return f"Dateien passend zu `{pattern}`:"


def tree_lines(entries: Sequence[Entry], desc: bool, parent: str = "", depth: int = 0) -> list[str]:
    nodes: dict[str, tuple[str, str, Entry | None]] = {}
    for entry in entries:
        rest = entry.rel
        while rest.startswith("../"):
            rest = rest[3:]
        if parent:
            if not rest.casefold().startswith(parent.casefold() + "/"):
                continue
            rest = rest[len(parent) + 1 :]
        head, sep, _ = rest.partition("/")
        if sep:
            nodes.setdefault(f"d:{head.casefold()}", (head, "directory", None))
        else:
            nodes[f"f:{entry.rel}"] = (entry.name, "file", entry)
    ordered = sorted(nodes.values(), key=lambda n: (n[0].casefold(), n[1]), reverse=desc)
    indent = "    " * depth
    lines = []
    for name, _kind, node in ordered:
        if node is None:
            lines.append(f"{indent}- **{name}/**")
            child = f"{parent}/{name}" if parent else name
            lines.extend(tree_lines(entries, desc, child, depth + 1))
        else:
            lines.append(f"{indent}- [{node.name}]({link_path(node.rel)})")
    return lines


def render(md_rel: str, all_files: Sequence[str], spec_text: str) -> tuple[str, bool]:
    """Erzeugter Markdown-Block und ob der Glob gültig war."""
    spec = parse_spec(spec_text)
    entries = find_entries(md_rel, all_files, spec)
    lines = [
        f"<!-- auto-listfiles:spec {spec.normalized()} -->",
        "<!-- auto-listfiles:start -->",
        intro_line(spec.glob),
        "",
    ]
    if not entries:
        lines.append("- Keine Dateien gefunden.")
    elif spec.tree:
        lines.extend(tree_lines(entries, spec.sort_desc))
    else:
        lines.extend(f"- [{e.name}]({link_path(e.rel)})" for e in entries)
    lines += ["", "<!-- auto-listfiles:end -->"]
    return "\n".join(lines), entries is not None


FENCE = re.compile(r"^[ \t>]*(?P<fence>`{3,}|~{3,})")


def _segments(text: str) -> list[tuple[bool, str]]:
    """Text in Abschnitte ``(ist_code, text)`` zerlegen; Code-Blöcke bleiben unberührt."""
    segments: list[tuple[bool, list[str]]] = [(False, [])]
    fence: str | None = None
    for line in text.split("\n"):
        match = FENCE.match(line)
        if fence is None and match:
            fence = match["fence"][0] * 3
            segments.append((True, [line]))
        elif fence is not None:
            segments[-1][1].append(line)
            if match and match["fence"].startswith(fence):
                fence = None
                segments.append((False, []))
        else:
            segments[-1][1].append(line)
    return [(code, "\n".join(lines)) for code, lines in segments if lines]


def expand(text: str, md_rel: str, all_files: Sequence[str]) -> Result:
    """Ersetzt alle Direktiven (und alte erzeugte Blöcke) außerhalb von Code-Blöcken."""
    if "listfiles" not in text:
        return Result(text)
    result = Result(text)
    parts: list[str] = []
    offset = 0
    for is_code, chunk in _segments(text):

        def replace(match: re.Match[str], start: int = offset) -> str:
            spec = match.group("spec") or match.group("legacy")
            block, valid = render(md_rel, all_files, spec)
            if not valid:
                line = text.count("\n", 0, start + match.start()) + 1
                result.findings.append(
                    Finding(md_rel, line, f"listfiles: Pfad verlässt den Bereich: {spec}")
                )
            return block

        parts.append(chunk if is_code else DIRECTIVE.sub(replace, chunk))
        offset += len(chunk) + 1
    result.text = "\n".join(parts)
    return result


def site_files(docs: Path) -> list[str]:
    """Alle Dateien im Arbeitsordner, relativ und mit ``/``."""
    return sorted(p.relative_to(docs).as_posix() for p in docs.rglob("*") if p.is_file())
