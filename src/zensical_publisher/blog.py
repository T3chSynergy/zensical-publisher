"""Blog über das native Blog-Plugin von Zensical.

Ein Bereich hat einen Blog, sobald es den Ordner ``blog/posts/`` gibt. Der Publisher
schaltet dann das Plugin ein und ergänzt im Arbeitsordner das Datum aus dem Dateinamen
(``2026-04-15-titel.md``), wenn ``date:`` im Kopf fehlt. Beiträge ganz ohne Datum
würden den Bau abbrechen; sie werden nicht veröffentlicht und gemeldet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from zensical_publisher.findings import Finding

BLOG_DIR = "blog"
POSTS_DIR = "posts"
FRONT_MATTER = re.compile(r"\A---[ \t]*\n(?P<yaml>.*?\n)?(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.DOTALL)
NAME_DATE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})(?:[-_ ]|$)")


def posts_dir(docs: Path) -> Path:
    return docs / BLOG_DIR / POSTS_DIR


def has_blog(docs: Path) -> bool:
    return posts_dir(docs).is_dir()


def split_front_matter(text: str) -> tuple[dict[str, Any] | None, str]:
    """``(Kopfdaten, Rest)``; Kopfdaten ``None`` ohne Kopf, ``{}`` bei ungültigem YAML."""
    match = FRONT_MATTER.match(text)
    if not match:
        return None, text
    try:
        data = yaml.safe_load(match["yaml"] or "")
    except yaml.YAMLError:
        data = {}
    return (data if isinstance(data, dict) else {}), text[match.end() :]


def date_from_name(name: str) -> str | None:
    match = NAME_DATE.match(Path(name).stem)
    return match["date"] if match else None


def with_date(text: str, date: str) -> str:
    """Setzt ``date:`` an den Anfang des Kopfs (legt ihn bei Bedarf an)."""
    if FRONT_MATTER.match(text):
        return re.sub(r"\A---[ \t]*\n", f"---\ndate: {date}\n", text, count=1)
    return f"---\ndate: {date}\n---\n\n{text}"


@dataclass
class Prepared:
    findings: list[Finding] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def prepare(docs: Path) -> Prepared:
    """Beiträge im Arbeitsordner vorbereiten (nur im Arbeitsordner aufrufen!)."""
    result = Prepared()
    root = posts_dir(docs)
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(docs).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        meta, _ = split_front_matter(text)
        if meta is not None and meta.get("date"):
            continue
        if date := date_from_name(path.name):
            path.write_text(with_date(text, date), encoding="utf-8")
            continue
        path.unlink()
        result.removed.append(rel)
        result.findings.append(
            Finding(
                rel,
                1,
                "Blogbeitrag ohne Datum nicht veröffentlicht "
                "(date: im Kopf ergänzen oder Dateiname mit JJJJ-MM-TT beginnen)",
            )
        )
    return result


def plugin_config(defaults: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Trennt Blog-Einstellungen aus den Vorgaben ab: ``(Vorgaben ohne Blog, Blog)``.

    Das Plugin soll nur in Bereichen mit Blog laufen, sonst legt Zensical überall eine
    leere Blogseite an. Einstellungen aus ``[project.plugins.blog]`` gelten dort.
    """
    project = defaults.get("project")
    if not isinstance(project, dict):
        return defaults, None
    plugins = project.get("plugins")
    if not isinstance(plugins, dict) or "blog" not in plugins:
        return defaults, None
    rest = {k: v for k, v in plugins.items() if k != "blog"}
    settings = plugins["blog"] if isinstance(plugins["blog"], dict) else {}
    new_project = {k: v for k, v in project.items() if k != "plugins"}
    if rest:
        new_project["plugins"] = rest
    return {**defaults, "project": new_project}, dict(settings)
