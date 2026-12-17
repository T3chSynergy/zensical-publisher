"""Verlauf der Läufe in ``portal.db`` schreiben (nur mit Abschnitt ``portal``).

Jeder Lauf kommt in den Verlauf, auch einer aus der Aufgabenplanung oder von der
Kommandozeile. Ist die Datenbank nicht erreichbar, wird nur gewarnt: Die Websites sind
dann trotzdem veröffentlicht.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from zensical_publisher import portal
from zensical_publisher.config import Config
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.runner import SiteResult

log = logging.getLogger("zensical_publisher.history")


def _record(result: SiteResult, area_ids: dict[str, int]) -> portal.SiteRecord:
    diff = result.diff
    return portal.SiteRecord(
        slug=result.slug or result.name,
        name=result.name,
        area_id=area_ids.get(result.entry.casefold()) if result.entry else None,
        status=str(result.status),
        message=result.message or None,
        warnings=tuple(result.warnings),
        added=len(diff.added) if diff else 0,
        changed=len(diff.changed) if diff else 0,
        removed=len(diff.removed) if diff else 0,
    )


def record(  # noqa: PLR0913 - alles nach config ist benannt
    config: Config,
    *,
    kind: str,
    trigger: str,
    selection: str | None,
    results: Sequence[SiteResult],
    code: ExitCode,
    summary: str,
    area_ids: dict[str, int] | None = None,
) -> int | None:
    """Schreibt einen Lauf in den Verlauf. Gibt seine ID zurück (``None`` ohne Portal)."""
    if config.portal is None:
        return None
    try:
        with portal.connect(config.portal.database) as conn:
            run_id = portal.start_run(conn, kind, trigger, selection)
            portal.finish_run(
                conn,
                run_id,
                exit_code=int(code),
                summary=summary,
                sites=[_record(r, area_ids or {}) for r in results],
            )
    except portal.PortalError as exc:
        log.warning("Verlauf nicht gespeichert: %s", exc)
        return None
    return run_id
