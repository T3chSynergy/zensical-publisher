"""Bereiche der Vorgängerlösung übernehmen (``import``).

Die Vorgängerlösung hat je Bereich einen Projektordner mit ``sync.config.json``
(Quellordner ``source_docs``, Ziel ``deploy_site_target``) und ``zensical.toml``.
Der Import läuft in zwei Schritten, dazwischen prüft ein Admin den Plan:

1. ``import PROJEKTORDNER --plan bereiche.json`` liest die Projektordner und schreibt
   einen Plan (JSON) mit Name, Quellordner, slug und Hinweisen je Bereich. Die
   Lese- und Bearbeitungsgruppen ergänzt ``Get-ZpLegacyGroups.ps1`` aus den
   NTFS-Rechten (Webserver bzw. Quelle).
2. ``import --apply bereiche.json`` legt die Bereiche **ausgeschaltet** im Portal an.

Der slug ist der Name des bisherigen Zielordners, damit die Adressen gleich bleiben.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from zensical_publisher import portal
from zensical_publisher.config import RESERVED_SLUGS, SLUG_PATTERN, Config, SiteEntry
from zensical_publisher.discovery import slugify

PLAN_VERSION = 1
SYNC_CONFIG = "sync.config.json"
NEW = "neu"
EXISTS = "vorhanden"
PROBLEM = "Problem"

# Schlüssel aus [project] der alten zensical.toml, die die neuen Vorgaben abdecken
_COVERED = frozenset(
    {
        "site_name",
        "site_description",
        "site_author",
        "site_url",
        "copyright",
        "language",
        "extra_css",
        "theme",
        "docs_dir",
        "site_dir",
    }
)


class LegacyImportError(Exception):
    """Plan oder Projektordner nicht lesbar."""


@dataclass
class Candidate:
    project: str
    """Name des alten Projektordners."""
    name: str
    path: str
    """Quellordner."""
    slug: str
    old_target: str
    """Bisheriger Zielordner im Webserver (dort liest das Rechte-Skript die Leser)."""
    description: str | None = None
    read_groups: list[str] = field(default_factory=list)
    edit_groups: list[str] = field(default_factory=list)
    status: str = NEW
    notes: list[str] = field(default_factory=list)


def _norm(value: str) -> str:
    return value.replace("\\", "/").rstrip("/").casefold()


def _parent_and_name(value: str) -> tuple[str, str]:
    norm = value.replace("\\", "/").rstrip("/")
    parent, _, name = norm.rpartition("/")
    return parent, name


def _resolve(value: str, workspace: Path) -> str:
    resolved = value.strip().replace("{workspace_root}", str(workspace))
    if (
        resolved.startswith("\\\\")
        or Path(resolved).is_absolute()
        or re.match(r"^[A-Za-z]:", resolved)
    ):
        return resolved
    return str(workspace / resolved)


def _targets(raw: Any) -> list[str]:
    values = raw if isinstance(raw, list) else [raw]
    return [str(v).strip() for v in values if v is not None and str(v).strip()]


def _read_json(file: Path) -> Any:
    try:
        return json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise LegacyImportError(f"{file} nicht lesbar: {exc}") from exc


def _project_settings(folder: Path, notes: list[str]) -> dict[str, Any]:
    toml = folder / "zensical.toml"
    if not toml.is_file():
        return {}
    try:
        data = tomllib.loads(toml.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        notes.append(f"zensical.toml nicht lesbar: {exc}")
        return {}
    project = data.get("project", {})
    if not isinstance(project, dict):
        return {}
    extra = sorted(set(project) - _COVERED)
    if extra:
        notes.append(f"nicht übernommen aus zensical.toml: {', '.join(extra)}")
    return project


def _choose_target(targets: list[str], publish_root: str | None, notes: list[str]) -> str:
    if publish_root is not None:
        root = _norm(publish_root)
        below = [t for t in targets if _norm(_parent_and_name(t)[0]) == root]
        if below:
            if len(targets) > 1:
                others = [t for t in targets if t not in below[:1]]
                notes.append(f"weitere Ziele entfallen: {', '.join(others)}")
            return below[0]
        notes.append(f"Ziel liegt nicht direkt unter publish.root: {targets[0]} (Adresse prüfen)")
    elif len(targets) > 1:
        notes.append(f"weitere Ziele entfallen: {', '.join(targets[1:])}")
    return targets[0]


def _candidate(folder: Path, workspace: Path, publish_root: str | None) -> Candidate:
    notes: list[str] = []
    sync = _read_json(folder / SYNC_CONFIG)
    if not isinstance(sync, dict):
        raise LegacyImportError(f"{folder / SYNC_CONFIG}: erwartet ein JSON-Objekt")
    project = _project_settings(folder, notes)
    title = project.get("site_name")
    name = title if isinstance(title, str) and title and "{" not in title else folder.name
    desc = project.get("site_description")
    description = (
        desc if isinstance(desc, str) and desc and desc != name and "{" not in desc else None
    )

    status = NEW
    source = sync.get("source_docs")
    path = _resolve(str(source), workspace) if source else ""
    if not path:
        status = PROBLEM
        notes.append("source_docs fehlt")
    elif not Path(path).is_dir():
        status = PROBLEM
        notes.append(f"Quellordner nicht gefunden: {path}")
    elif (Path(path) / "blog" / "posts").is_dir():
        notes.append("Blog: vor dem Umschalten mit migrate-blog umstellen")

    targets = [_resolve(t, workspace) for t in _targets(sync.get("deploy_site_target"))]
    if not targets:
        return Candidate(
            folder.name,
            name,
            path,
            slugify(folder.name),
            "",
            description,
            status=PROBLEM,
            notes=[*notes, "deploy_site_target fehlt"],
        )
    target = _choose_target(targets, publish_root, notes)
    old = _parent_and_name(target)[1]
    slug = old.casefold()  # IIS unterscheidet in Adressen keine Groß- und Kleinschreibung
    if not re.match(SLUG_PATTERN, slug) or slug in RESERVED_SLUGS:
        slug = slugify(old) or slugify(folder.name)
        notes.append(f"Adresse ändert sich: /{old}/ wird /{slug}/")
    if sync.get("enable_bulk_sync_and_build") is False:
        notes.append("war im alten Gesamtlauf ausgeschaltet")
    return Candidate(folder.name, name, path, slug, target, description, status=status, notes=notes)


def scan(
    projects: Path, workspace: Path, config: Config, existing: list[SiteEntry]
) -> list[Candidate]:
    """Projektordner mit ``sync.config.json`` lesen und gegen den Bestand prüfen."""
    if not projects.is_dir():
        raise LegacyImportError(f"Projektordner nicht gefunden: {projects}")
    root = str(config.publish.root)
    found = [
        _candidate(folder, workspace, root)
        for folder in sorted(projects.iterdir(), key=lambda p: p.name.casefold())
        if folder.is_dir() and (folder / SYNC_CONFIG).is_file()
    ]
    names = {e.name.casefold() for e in existing}
    slugs = {e.slug for e in existing if e.slug}
    paths = {_norm(str(e.path)) for e in existing}
    seen: dict[str, str] = {}
    for c in found:
        if c.name.casefold() in names or c.slug in slugs or _norm(c.path) in paths:
            c.status = EXISTS
            c.notes.append("gibt es schon (Name, slug oder Quellordner)")
        elif c.slug in seen:
            c.status = PROBLEM
            c.notes.append(f"slug '{c.slug}' doppelt (auch bei {seen[c.slug]})")
        seen.setdefault(c.slug, c.project)
    return found


def write_plan(file: Path, candidates: list[Candidate]) -> None:
    data = {"version": PLAN_VERSION, "areas": [asdict(c) for c in candidates]}
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_plan(file: Path) -> list[Candidate]:
    data = _read_json(file)
    if not isinstance(data, dict) or data.get("version") != PLAN_VERSION:
        raise LegacyImportError(f"{file}: kein Plan von 'import' (Version {PLAN_VERSION})")
    try:
        return [Candidate(**item) for item in data.get("areas", [])]
    except TypeError as exc:
        raise LegacyImportError(f"{file}: Eintrag nicht lesbar: {exc}") from exc


def existing_entries(config: Config, conn: sqlite3.Connection | None) -> list[SiteEntry]:
    """Einträge aus ``config.yaml`` und alle Bereiche im Portal (auch ausgeschaltete)."""
    entries = list(config.sites)
    if conn is not None:
        for row in conn.execute("SELECT * FROM areas ORDER BY id"):
            try:
                entries.append(SiteEntry.model_validate(portal.area_data(row)))
            except ValidationError, ValueError:
                continue
    return entries


@dataclass
class ApplyResult:
    created: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _entry(c: Candidate) -> SiteEntry:
    return SiteEntry.model_validate(
        {
            "name": c.name,
            "path": c.path,
            "slug": c.slug,
            "description": c.description,
            "read_groups": c.read_groups,
            "edit_groups": c.edit_groups,
            "enabled": False,
        }
    )


def apply(
    config: Config, conn: sqlite3.Connection, plan: list[Candidate], user: str
) -> ApplyResult:
    """Bereiche mit Status ``neu`` ausgeschaltet im Portal anlegen (alles oder nichts)."""
    result = ApplyResult()
    current = Config.model_validate(config.model_dump() | {"sites": existing_entries(config, conn)})
    rows: list[SiteEntry] = []
    for c in plan:
        label = f"{c.name} ({c.project})"
        if c.status != NEW:
            result.skipped.append(f"{label}: {c.status}")
            continue
        try:
            entry = _entry(c)
            current = Config.model_validate(
                current.model_dump() | {"sites": (*current.sites, entry)}
            )
        except ValidationError as exc:
            msgs = "; ".join(str(e["msg"]).removeprefix("Value error, ") for e in exc.errors())
            result.errors.append(f"{label}: {msgs}")
            continue
        rows.append(entry)
    if result.errors:
        return result
    conn.execute("BEGIN IMMEDIATE")
    try:
        stamp = portal.now()
        for e in rows:
            values = {
                "name": e.name,
                "path": str(e.path),
                "mode": "folder",
                "slug": e.slug,
                "description": e.description,
                "read_groups": list(e.read_groups),
                "edit_groups": list(e.edit_groups),
                "exclude": [],
                "ignore": None,
                "strict": None,
                "max_delete_ratio": None,
                "delete_guard_min_files": None,
                "enabled": False,
            }
            cur = conn.execute(
                "INSERT INTO areas (name, path, mode, slug, description, read_groups, edit_groups,"
                " enabled, created_at, updated_at, updated_by) VALUES (?, ?, 'folder', ?, ?, ?, ?,"
                " 0, ?, ?, ?)",
                (
                    e.name,
                    str(e.path),
                    e.slug,
                    e.description,
                    json.dumps(list(e.read_groups), ensure_ascii=False),
                    json.dumps(list(e.edit_groups), ensure_ascii=False),
                    stamp,
                    stamp,
                    user,
                ),
            )
            conn.execute(
                "INSERT INTO audit (at, user, area_id, action, details) VALUES (?, ?, ?, ?, ?)",
                (stamp, user, cur.lastrowid, "area.create", json.dumps(values, ensure_ascii=False)),
            )
            result.created.append(e.name)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return result
