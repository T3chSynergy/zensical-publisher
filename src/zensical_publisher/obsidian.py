"""Obsidian-Schreibweisen beim Bauen in Zensical-Markdown übersetzen.

- Callouts ``> [!note] Titel`` (einklappbar mit ``-``/``+``) → Hinweisboxen ``!!!``/``???``
- eingebettete Anhänge (``![](datei.pdf)``, ``![[datei.pdf]]``) → normale Links
- Wikilinks ``[[Seite]]``, ``[[Seite#Abschnitt|Text]]`` → relative Markdown-Links
- Bilder ohne Beschreibungstext werden gemeldet (Barrierefreiheit)

Code-Blöcke und Inline-Code bleiben unverändert. Übersetzt wird nur im Arbeitsordner.
"""

from __future__ import annotations

import json
import posixpath
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from zensical_publisher.findings import Finding
from zensical_publisher.listfiles import link_path

IMAGE_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".bmp", ".ico", ".tif", ".tiff"}
)
MARKDOWN_EXTENSIONS = frozenset({".md", ".markdown"})
# Hinweisbox-Typen von Zensical (inkl. Aliasse); deckt alle Obsidian-Typen ab
ADMONITION_TYPES = frozenset(
    {
        "note", "abstract", "summary", "tldr", "info", "todo", "tip", "hint", "important",
        "success", "check", "done", "question", "help", "faq", "warning", "caution",
        "attention", "failure", "fail", "missing", "danger", "error", "bug", "example",
        "quote", "cite",
    }
)  # fmt: skip

CALLOUT = re.compile(
    r"^(?P<indent>[ \t]*)>[ \t]?\[!(?P<type>[^\]\s]+)\](?P<fold>[+-]?)[ \t]*(?P<title>.*)$"
)
QUOTE_LINE = re.compile(r"^(?P<indent>[ \t]*)>")
FENCE = re.compile(r"^[ \t>]*(?P<fence>`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(`+)(?:.+?)\1")
WIKI_EMBED = re.compile(r"!\[\[(?P<inner>[^\[\]\n]+)\]\]")
WIKI_LINK = re.compile(r"\[\[(?P<inner>[^\[\]\n]+)\]\]")
MD_EMBED = re.compile(
    r"!\[(?P<alt>[^\]\n]*)\]\((?P<target><[^>\n]+>|[^)\s]+)(?P<title>\s+\"[^\"\n]*\")?\)"
)


@dataclass
class Result:
    text: str
    findings: list[Finding] = field(default_factory=list)


def slugify(heading: str) -> str:
    """Anker einer Überschrift, wie Zensical ihn bildet (Python-Markdown-Standard)."""
    value = unicodedata.normalize("NFKD", heading).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


# ---------------------------------------------------------------- Callouts


def _admonition_head(ctype: str, fold: str, title: str) -> str:
    kind = ctype.casefold()
    if kind not in ADMONITION_TYPES:
        title = title or ctype.capitalize()
        kind = "note"
    marker = {"": "!!!", "-": "???", "+": "???+"}[fold]
    title = title.strip().replace('"', "&quot;")
    return f'{marker} {kind} "{title}"' if title else f"{marker} {kind}"


def convert_callouts(lines: list[str]) -> list[str]:
    out: list[str] = []
    fence: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if m := FENCE.match(line):
            token = m["fence"]
            if fence is None:
                fence = token[0] * 3
            elif token.startswith(fence):
                fence = None
        match = CALLOUT.match(line) if fence is None else None
        if not match:
            out.append(line)
            i += 1
            continue
        indent = match["indent"]
        body: list[str] = []
        i += 1
        while i < len(lines) and (q := QUOTE_LINE.match(lines[i])) and q["indent"] == indent:
            rest = lines[i][q.end() :]
            body.append(rest[1:] if rest.startswith(" ") else rest)
            i += 1
        if out and out[-1].strip():
            out.append("")
        out.append(indent + _admonition_head(match["type"], match["fold"], match["title"]))
        out.extend(f"{indent}    {b}" if b.strip() else "" for b in convert_callouts(body))
        if i < len(lines) and lines[i].strip():
            out.append("")
    return out


# ---------------------------------------------------------------- Links


class Resolver:
    """Löst Wikilink-Ziele wie Obsidian auf (Dateiname genügt, sonst Pfad)."""

    def __init__(self, files: Sequence[str]) -> None:
        self.files = list(files)
        self.by_name: dict[str, list[str]] = {}
        for f in self.files:
            self.by_name.setdefault(posixpath.basename(f).casefold(), []).append(f)

    def _candidates(self, target: str) -> list[str]:
        t = target.casefold().lstrip("/")
        if "/" in t:
            return [f for f in self.files if f.casefold() == t or f.casefold().endswith("/" + t)]
        return self.by_name.get(t, [])

    def resolve(self, target: str, md_rel: str) -> tuple[str | None, bool]:
        """Bereichs-relativer Pfad (oder ``None``) und ob das Ziel mehrdeutig war."""
        target = target.replace("\\", "/").strip()
        found = self._candidates(target)
        if not found and posixpath.splitext(target)[1].casefold() not in MARKDOWN_EXTENSIONS:
            found = self._candidates(target + ".md")
        if not found:
            return None, False
        md_dir = posixpath.dirname(md_rel)
        same_dir = [f for f in found if posixpath.dirname(f) == md_dir]
        best = sorted(same_dir or found, key=lambda f: (f.count("/"), len(f), f))[0]
        return best, len(found) > 1 and not same_dir


def _relative(target: str, md_rel: str) -> str:
    return link_path(posixpath.relpath(target, posixpath.dirname(md_rel) or "."))


def _split_inner(inner: str) -> tuple[str, str, str | None]:
    """``Seite#Abschnitt|Text`` → (Seite, Abschnitt, Text)."""
    target, _, alias = inner.partition("|")
    page, _, heading = target.partition("#")
    return page.strip(), heading.strip(), alias.strip() or None


class InlineConverter:
    def __init__(self, md_rel: str, files: Sequence[str]) -> None:
        self.md_rel = md_rel
        self.resolver = Resolver(files)
        self.findings: list[Finding] = []
        self.line = 0

    def _note(self, message: str) -> None:
        self.findings.append(Finding(self.md_rel, self.line, message))

    def _anchor(self, heading: str) -> str:
        if not heading or heading.startswith("^"):
            return ""  # Blockverweise (#^id) kennt Zensical nicht
        return "#" + slugify(heading)

    def wiki_link(self, m: re.Match[str]) -> str:
        page, heading, alias = _split_inner(m["inner"])
        name = page[:-3] if page.casefold().endswith(".md") else page
        shown = alias or " > ".join(p for p in (name, heading) if p)
        if not page:
            return f"[{shown}]({self._anchor(heading)})"
        path, ambiguous = self.resolver.resolve(page, self.md_rel)
        if path is None:
            self._note(f"Wikilink-Ziel nicht gefunden: [[{m['inner']}]]")
            return shown
        if ambiguous:
            self._note(f"Wikilink mehrdeutig, verwendet: {path}")
        return f"[{shown}]({_relative(path, self.md_rel)}{self._anchor(heading)})"

    def wiki_embed(self, m: re.Match[str]) -> str:
        page, _, alias = _split_inner(m["inner"])
        path, _ = self.resolver.resolve(page, self.md_rel)
        if path is None:
            self._note(f"Eingebettete Datei nicht gefunden: ![[{m['inner']}]]")
            return alias or page
        ext = posixpath.splitext(path)[1].casefold()
        rel = _relative(path, self.md_rel)
        if ext in IMAGE_EXTENSIONS:
            alt = "" if alias is None or re.fullmatch(r"\d+(x\d+)?", alias) else alias
            if not alt:
                self._note(f"Bild ohne Beschreibungstext: {page}")
            return f"![{alt}]({rel})"
        if ext in MARKDOWN_EXTENSIONS:
            self._note(f"Einbetten von Seiten wird nicht unterstützt, als Link dargestellt: {page}")
        return f"[{alias or posixpath.basename(page)}]({rel})"

    def md_embed(self, m: re.Match[str]) -> str:
        target = m["target"].strip("<>")
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            return m[0]  # externe Adresse (https:, data: …) bleibt
        path = target.split("#", 1)[0].split("?", 1)[0]
        ext = posixpath.splitext(path)[1].casefold()
        if ext in IMAGE_EXTENSIONS or not ext:
            if not m["alt"].strip():
                self._note(f"Bild ohne Beschreibungstext: {path}")
            return m[0]
        text = m["alt"].strip() or posixpath.basename(unquote(path))
        return f"[{text}]({m['target']}{m['title'] or ''})"

    def convert_text(self, text: str) -> str:
        text = MD_EMBED.sub(self.md_embed, text)
        text = WIKI_EMBED.sub(self.wiki_embed, text)
        return WIKI_LINK.sub(self.wiki_link, text)

    def convert_line(self, line: str) -> str:
        parts, last = [], 0
        for code in CODE_SPAN.finditer(line):
            parts.append(self.convert_text(line[last : code.start()]))
            parts.append(code[0])
            last = code.end()
        parts.append(self.convert_text(line[last:]))
        return "".join(parts)


def convert(text: str, md_rel: str, files: Sequence[str]) -> Result:
    """Übersetzt eine Markdown-Datei (``md_rel`` relativ zum Bereich)."""
    lines = convert_callouts(text.split("\n"))
    inline = InlineConverter(md_rel, files)
    out = []
    fence: str | None = None
    for number, line in enumerate(lines, start=1):
        inline.line = number
        if m := FENCE.match(line):
            token = m["fence"]
            if fence is None:
                fence = token[0] * 3
            elif token.startswith(fence):
                fence = None
            out.append(line)
            continue
        out.append(line if fence else inline.convert_line(line))
    return Result("\n".join(out), inline.findings)


# ---------------------------------------------------------------- Einstellungen

RECOMMENDED = {
    "useMarkdownLinks": (True, "Markdown-Links statt Wikilinks"),
    "newLinkFormat": ("relative", "relative Pfade für neue Links"),
}


def check_settings(source: Path) -> list[str]:
    """Abweichungen der Obsidian-Einstellungen eines Bereichs von der Vorgabe."""
    app = source / ".obsidian" / "app.json"
    try:
        data = json.loads(app.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except OSError, ValueError:
        return [".obsidian/app.json ist nicht lesbar"]
    if not isinstance(data, dict):
        return [".obsidian/app.json ist nicht lesbar"]
    return [
        f".obsidian/app.json: {key} sollte {json.dumps(value)} sein ({why})"
        for key, (value, why) in RECOMMENDED.items()
        if data.get(key) != value
    ]
