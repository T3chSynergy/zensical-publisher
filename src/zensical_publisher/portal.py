"""Datenbank des Portals (``portal.db``, SQLite).

Das Portal (ASP.NET Core im IIS, siehe ``portal/``) und der Publisher teilen sich eine
SQLite-Datei. Die Aufteilung ist fest:

| Tabelle | schreibt | Inhalt |
| --- | --- | --- |
| ``areas`` | Portal | Bereiche: Ordner, Modus, Gruppen, Einstellungen |
| ``schedules`` | Portal | Zeitpläne (alle Websites oder ein Bereich) |
| ``jobs`` | Portal legt an, Publisher setzt Status | Aufträge (auch Vorschau, Rollback) |
| ``meta`` | Portal | Lebenszeichen der Zeitsteuerung |
| ``audit`` | Portal | wer hat wann was geändert oder ausgelöst |
| ``runs``, ``run_sites`` | Publisher | Verlauf je Lauf und Website |

Das Schema legt ``zensical-publisher portal init-db`` an bzw. hebt es an
(``PRAGMA user_version``). Das Portal prüft die Version beim Start.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from zensical_publisher.config import Config, SiteEntry

SCHEMA_VERSION = 1

_SCHEMA = files("zensical_publisher").joinpath("portal_schema.sql").read_text(encoding="utf-8")


class JobStatus:
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    DONE = "done"
    WARNINGS = "warnings"
    FAILED = "failed"
    BLOCKED = "blocked"
    ABORTED = "aborted"


class JobKind:
    RUN = "run"
    PREVIEW = "preview"
    ROLLBACK = "rollback"


class PortalError(Exception):
    """Die Portal-Datenbank fehlt, ist nicht lesbar oder hat eine unbekannte Version."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextmanager
def connect(path: str | Path, *, create: bool = False) -> Iterator[sqlite3.Connection]:
    """Verbindung mit WAL, Fremdschlüsseln und Wartezeit bei Sperren.

    Ohne ``create`` muss die Datei existieren und die erwartete Schema-Version haben.
    """
    file = Path(path)
    if not create and not file.is_file():
        raise PortalError(f"Portal-Datenbank nicht gefunden: {file} (anlegen mit 'portal init-db')")
    try:
        conn = sqlite3.connect(file, timeout=30, isolation_level=None)
    except sqlite3.Error as exc:
        raise PortalError(f"Portal-Datenbank nicht lesbar: {file}: {exc}") from exc
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        if not create:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version != SCHEMA_VERSION:
                raise PortalError(
                    f"Portal-Datenbank hat Schema-Version {version}, erwartet "
                    f"{SCHEMA_VERSION} (anheben mit 'portal init-db')"
                )
        yield conn
    except sqlite3.Error as exc:
        raise PortalError(f"Fehler in der Portal-Datenbank {file}: {exc}") from exc
    finally:
        conn.close()


def init_db(path: str | Path) -> int:
    """Schema anlegen oder anheben. Gibt die Schema-Version zurück."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path, create=True) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise PortalError(
                f"Portal-Datenbank ist neuer (Version {version}) als dieses Werkzeug "
                f"({SCHEMA_VERSION})"
            )
        conn.executescript(_SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return SCHEMA_VERSION


# --------------------------------------------------------------------------- #
# Bereiche
# --------------------------------------------------------------------------- #


def _json(value: str | None) -> Any:
    return None if value is None else json.loads(value)


def _area_data(row: sqlite3.Row) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": row["name"],
        "path": row["path"],
        "mode": row["mode"],
        "read_groups": _json(row["read_groups"]),
        "edit_groups": _json(row["edit_groups"]),
        "exclude": _json(row["exclude"]),
    }
    optional = {
        "slug": row["slug"] or None,
        "description": row["description"] or None,
        "ignore": _json(row["ignore"]),
        "strict": None if row["strict"] is None else bool(row["strict"]),
        "max_delete_ratio": row["max_delete_ratio"],
        "delete_guard_min_files": row["delete_guard_min_files"],
    }
    data.update({k: v for k, v in optional.items() if v is not None})
    return data


def _errors(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(Bereich)"
        out.append(f"{loc}: {str(err['msg']).removeprefix('Value error, ')}")
    return out


@dataclass
class Areas:
    config: Config
    """Konfiguration mit den gültigen Bereichen hinter den Einträgen aus ``config.yaml``."""
    ids: dict[str, int] = field(default_factory=dict)
    """Name des Eintrags (klein) → ID des Bereichs."""
    errors: list[str] = field(default_factory=list)
    """Ungültige Bereiche; sie werden nicht geladen."""


def merge_areas(config: Config, conn: sqlite3.Connection) -> Areas:
    """Eingeschaltete Bereiche aus dem Portal zu den Einträgen aus ``config.yaml`` legen.

    Jeder Bereich wird einzeln geprüft (Felder, doppelte Namen und slugs, überlappende
    Ordner). Ein ungültiger Bereich wird gemeldet und übersprungen, die übrigen laufen.
    """
    result = Areas(config)
    base = config.model_dump()
    for row in conn.execute("SELECT * FROM areas WHERE enabled = 1 ORDER BY id"):
        label = f"Bereich {row['name']!r} (ID {row['id']})"
        try:
            entry = SiteEntry.model_validate(_area_data(row))
            merged = Config.model_validate(base | {"sites": (*result.config.sites, entry)})
        except ValidationError as exc:
            result.errors += [f"{label}: {e}" for e in _errors(exc)]
            continue
        except ValueError as exc:  # JSON in einer Spalte defekt
            result.errors.append(f"{label}: Daten nicht lesbar: {exc}")
            continue
        result.config = merged
        result.ids[entry.name.casefold()] = row["id"]
    return result


def area_name(conn: sqlite3.Connection, area_id: int) -> str | None:
    row = conn.execute("SELECT name FROM areas WHERE id = ?", (area_id,)).fetchone()
    return None if row is None else str(row["name"])


# --------------------------------------------------------------------------- #
# Warteschlange
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Job:
    ids: tuple[int, ...]
    """Der Auftrag und gleiche, gleichzeitig wartende Aufträge (werden zusammen erledigt)."""
    kind: str
    area_id: int | None
    site: str | None
    release: str | None
    force: bool
    allow_mass_delete: bool
    requested_by: str
    trigger: str = "manual"

    @property
    def id(self) -> int:
        return self.ids[0]


def _in(ids: Sequence[int]) -> str:
    return ", ".join("?" * len(ids))


def reset_stale_jobs(conn: sqlite3.Connection) -> int:
    """Aufträge, die noch als „läuft“ stehen, obwohl kein Lauf aktiv ist (Absturz).

    Nur aufrufen, während die Sperre gehalten wird.
    """
    cur = conn.execute(
        "UPDATE jobs SET status = ?, finished_at = ?, message = ? WHERE status IN (?, ?)",
        (
            JobStatus.ABORTED,
            now(),
            "Lauf wurde unterbrochen",
            JobStatus.RUNNING,
            JobStatus.CANCELLING,
        ),
    )
    return cur.rowcount


def claim_next_job(conn: sqlite3.Connection) -> Job | None:
    """Ältesten offenen Auftrag nehmen und auf „läuft“ setzen.

    Weitere offene Aufträge mit demselben Ziel werden mit erledigt, sie würden nur
    dasselbe noch einmal tun. ``force`` und ``allow_mass_delete`` gelten dann, wenn
    einer der Aufträge sie verlangt.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT * FROM jobs WHERE status = ? ORDER BY id LIMIT 1", (JobStatus.QUEUED,)
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        same = conn.execute(
            "SELECT id, force, allow_mass_delete FROM jobs WHERE status = ? AND kind = ? "
            "AND area_id IS ? AND site IS ? AND release IS ? ORDER BY id",
            (JobStatus.QUEUED, row["kind"], row["area_id"], row["site"], row["release"]),
        ).fetchall()
        ids = tuple(r["id"] for r in same)
        conn.execute(
            f"UPDATE jobs SET status = ?, started_at = ?, pid = ?, message = NULL "  # noqa: S608
            f"WHERE id IN ({_in(ids)})",
            (JobStatus.RUNNING, now(), os.getpid(), *ids),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return Job(
        ids=ids,
        kind=row["kind"],
        area_id=row["area_id"],
        site=row["site"],
        release=row["release"],
        force=any(r["force"] for r in same),
        allow_mass_delete=any(r["allow_mass_delete"] for r in same),
        requested_by=row["requested_by"],
        trigger=row["trigger"],
    )


def finish_job(
    conn: sqlite3.Connection, job: Job, status: str, run_id: int | None, message: str | None
) -> None:
    conn.execute(
        f"UPDATE jobs SET status = ?, finished_at = ?, run_id = ?, message = ? "  # noqa: S608
        f"WHERE id IN ({_in(job.ids)}) AND status IN (?, ?)",
        (
            status,
            now(),
            run_id,
            message[:2000] if message else None,
            *job.ids,
            JobStatus.RUNNING,
            JobStatus.CANCELLING,
        ),
    )


def set_job_progress(path: str | Path, job: Job, text: str) -> None:
    """Groben Stand des laufenden Auftrags fürs Portal speichern (Spalte ``message``)."""
    try:
        with connect(path) as conn:
            conn.execute(
                f"UPDATE jobs SET message = ? WHERE id IN ({_in(job.ids)}) "  # noqa: S608
                "AND status IN (?, ?)",
                (text[:2000], *job.ids, JobStatus.RUNNING, JobStatus.CANCELLING),
            )
    except PortalError:
        pass  # nur Anzeige; der Lauf selbst bleibt korrekt


def cancel_requested(path: str | Path, job: Job) -> bool:
    """Wurde im Portal „Abbrechen“ für diesen Auftrag gedrückt?"""
    try:
        with connect(path) as conn:
            row = conn.execute(
                f"SELECT 1 FROM jobs WHERE id IN ({_in(job.ids)}) AND status = ? "  # noqa: S608
                "LIMIT 1",
                (*job.ids, JobStatus.CANCELLING),
            ).fetchone()
    except PortalError:
        return False  # im Zweifel weiterlaufen
    return row is not None


def enqueue(  # noqa: PLR0913 - für Tests und die Kommandozeile, das Portal schreibt selbst
    conn: sqlite3.Connection,
    *,
    kind: str = JobKind.RUN,
    area_id: int | None = None,
    site: str | None = None,
    release: str | None = None,
    requested_by: str = "zensical-publisher",
    trigger: str = "manual",
) -> int:
    cur = conn.execute(
        "INSERT INTO jobs (kind, area_id, site, release, trigger, requested_by, requested_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kind, area_id, site, release, trigger, requested_by, now()),
    )
    assert cur.lastrowid is not None  # noqa: S101
    return cur.lastrowid


# --------------------------------------------------------------------------- #
# Verlauf
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SiteRecord:
    slug: str
    name: str
    area_id: int | None
    status: str
    message: str | None = None
    warnings: tuple[str, ...] = ()
    added: int = 0
    changed: int = 0
    removed: int = 0


def start_run(conn: sqlite3.Connection, kind: str, trigger: str, selection: str | None) -> int:
    cur = conn.execute(
        "INSERT INTO runs (kind, started_at, trigger, selection) VALUES (?, ?, ?, ?)",
        (kind, now(), trigger, selection),
    )
    assert cur.lastrowid is not None  # noqa: S101
    return cur.lastrowid


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    exit_code: int,
    summary: str,
    sites: Sequence[SiteRecord],
) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE runs SET finished_at = ?, exit_code = ?, summary = ? WHERE id = ?",
            (now(), exit_code, summary, run_id),
        )
        existing = {r[0] for r in conn.execute("SELECT id FROM areas")}
        for s in sites:
            conn.execute(
                "INSERT OR REPLACE INTO run_sites (run_id, slug, name, area_id, status, "
                "message, warnings, added, changed, removed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    s.slug,
                    s.name,
                    s.area_id if s.area_id in existing else None,
                    s.status,
                    s.message,
                    json.dumps(list(s.warnings[:200]), ensure_ascii=False),
                    s.added,
                    s.changed,
                    s.removed,
                ),
            )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------- #
# Zeitsteuerung (Wächter)
# --------------------------------------------------------------------------- #

HEARTBEAT_KEY = "scheduler_heartbeat"


@dataclass(frozen=True)
class SchedulerState:
    enabled_schedules: int
    heartbeat: datetime | None
    oldest_queued: datetime | None
    """Ältester Auftrag, der noch wartet (``None``, wenn keiner wartet)."""


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def scheduler_state(conn: sqlite3.Connection) -> SchedulerState:
    enabled = conn.execute("SELECT COUNT(*) FROM schedules WHERE enabled = 1").fetchone()[0]
    beat = conn.execute("SELECT value FROM meta WHERE key = ?", (HEARTBEAT_KEY,)).fetchone()
    queued = conn.execute(
        "SELECT MIN(requested_at) FROM jobs WHERE status = ?", (JobStatus.QUEUED,)
    ).fetchone()[0]
    return SchedulerState(enabled, _parse_time(beat[0] if beat else None), _parse_time(queued))


def with_areas(config: Config) -> Areas:
    """Konfiguration samt Bereichen aus dem Portal (ohne Abschnitt ``portal`` unverändert)."""
    if config.portal is None:
        return Areas(config)
    with connect(config.portal.database) as conn:
        return merge_areas(config, conn)


def _valid_time(value: str) -> bool:
    try:
        datetime.strptime(value, "%H:%M")
    except ValueError:
        return False
    return len(value) == len("HH:MM")


def ensure_full_schedule(
    conn: sqlite3.Connection, times: Sequence[str], *, enabled: bool, user: str
) -> bool:
    """Zeitpläne für alle Websites anlegen, falls es noch keinen gibt.

    Für den Umzug der Windows-Aufgabe "Veroeffentlichen" ins Portal: je Uhrzeit ein
    täglicher Zeitplan. Gibt ``True`` zurück, wenn Zeitpläne angelegt wurden.
    """
    bad = [t for t in times if not _valid_time(t)]
    if bad or not times:
        raise PortalError(f"Uhrzeit ungültig: {', '.join(bad) or '(keine)'}; erwartet HH:MM")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM schedules WHERE area_id IS NULL").fetchone():
            conn.execute("ROLLBACK")
            return False
        stamp = now()
        for time in dict.fromkeys(times):
            conn.execute(
                "INSERT INTO schedules (area_id, time, weekdays, enabled, created_at, "
                "updated_at, updated_by) VALUES (NULL, ?, 127, ?, ?, ?, ?)",
                (time, int(enabled), stamp, stamp, user),
            )
            details = {
                "target": "alle Websites",
                "time": time,
                "weekdays": "täglich",
                "enabled": enabled,
            }
            conn.execute(
                "INSERT INTO audit (at, user, area_id, action, details) VALUES (?, ?, NULL, ?, ?)",
                (stamp, user, "schedule.create", json.dumps(details, ensure_ascii=False)),
            )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return True
