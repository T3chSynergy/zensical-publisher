"""Aufträge aus dem Portal abarbeiten (``run --queued``).

Das Portal legt je Klick („Jetzt veröffentlichen“, „Vorschau“, „Zurückschalten“) und
je fälligem Zeitplan einen Auftrag in ``portal.db`` an und startet
``zensical-publisher run --queued`` als eigenen Prozess unter dem Dienstkonto (ein
Recycling des App-Pools bricht den Lauf also nicht ab):

1. Sperre holen; läuft gerade ein anderer Lauf, bis ``wait`` Sekunden warten.
2. Aufträge, die noch als „läuft“ stehen (Absturz), als abgebrochen markieren.
3. Offene Aufträge der Reihe nach ausführen, Ergebnis und Verlauf zurückschreiben.
   Aufträge, die währenddessen dazukommen, werden im selben Aufruf mit erledigt.

Die Bereiche werden vor jedem Auftrag neu gelesen; Änderungen im Portal gelten also
sofort.
"""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TextIO

from zensical_publisher import history, portal
from zensical_publisher.alerts import Alert, Alerter, EventId, Severity
from zensical_publisher.config import Config
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.runner import (
    Options,
    Runner,
    SiteResult,
    Status,
    UnknownSiteError,
    exit_code,
    summarize,
    summary_alert,
)
from zensical_publisher.runtime import LOCK_FILE, LockError, RunLock
from zensical_publisher.siteconfig import SiteConfigError

log = logging.getLogger("zensical_publisher.jobqueue")

POLL_SECONDS = 15.0


@dataclass(frozen=True)
class Outcome:
    status: str
    code: ExitCode
    message: str | None
    run_id: int | None = None


def job_status(results: Sequence[SiteResult], code: ExitCode, cancelled: bool) -> str:
    if cancelled:
        return portal.JobStatus.CANCELLED
    if any(r.status is Status.GUARDED for r in results):
        return portal.JobStatus.BLOCKED
    if code >= ExitCode.PARTIAL_FAILURE:
        return portal.JobStatus.FAILED
    if code == ExitCode.WARNINGS:
        return portal.JobStatus.WARNINGS
    return portal.JobStatus.DONE


def _message(results: Sequence[SiteResult], summary: str) -> str:
    lines = [summary]
    lines += [f"{r.slug or r.name}: {r.message.splitlines()[0]}" for r in results if r.message]
    return "\n".join(lines)


def _acquire(lock: RunLock, wait: float, sleep: Callable[[float], None]) -> bool:
    deadline = time.monotonic() + wait
    while True:
        try:
            lock.__enter__()
        except LockError:
            if time.monotonic() >= deadline:
                return False
            log.info("Anderer Lauf aktiv, warte auf die Sperre …")
            sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        else:
            return True


class JobQueue:
    def __init__(self, config: Config, out: TextIO, alerter: Alerter) -> None:
        if config.portal is None:
            raise ValueError("Abschnitt 'portal' fehlt")
        self.config = config
        self.db = config.portal.database
        self.out = out
        self.alerter = alerter

    def process(
        self, wait: float = 3600.0, sleep: Callable[[float], None] = time.sleep
    ) -> ExitCode:
        """Alle offenen Aufträge abarbeiten. Gibt den schlechtesten Exit-Code zurück."""
        lock = RunLock(self.config.runtime.state_dir / LOCK_FILE)
        if not _acquire(lock, wait, sleep):
            log.warning("Sperre nicht frei geworden; Aufträge bleiben in der Warteschlange")
            self.out.write("Ein anderer Lauf ist aktiv; Aufträge bleiben in der Warteschlange\n")
            return ExitCode.WARNINGS
        worst = ExitCode.OK
        try:
            with portal.connect(self.db) as conn:
                if stale := portal.reset_stale_jobs(conn):
                    log.warning(
                        "%d unterbrochene(r) Auftrag/Aufträge als abgebrochen markiert", stale
                    )
            while True:
                with portal.connect(self.db) as conn:
                    job = portal.claim_next_job(conn)
                if job is None:
                    break
                outcome = self.execute(job)
                with portal.connect(self.db) as conn:
                    portal.finish_job(conn, job, outcome.status, outcome.run_id, outcome.message)
                worst = max(worst, outcome.code)
        except portal.PortalError as exc:
            log.error("Warteschlange nicht lesbar: %s", exc)
            self.out.write(f"Fehler: Warteschlange nicht lesbar: {exc}\n")
            return ExitCode.ABORTED
        finally:
            lock.__exit__(None, None, None)
        return worst

    def _aborted(self, message: str) -> Outcome:
        self.out.write(f"Auftrag abgebrochen: {message}\n")
        return Outcome(portal.JobStatus.ABORTED, ExitCode.ABORTED, message)

    def execute(self, job: portal.Job) -> Outcome:
        """Einen Auftrag ausführen. Fehler im Auftrag stoppen die Warteschlange nicht."""
        with portal.connect(self.db) as conn:
            areas = portal.merge_areas(self.config, conn)
            name = portal.area_name(conn, job.area_id) if job.area_id is not None else None
        for error in areas.errors:
            self.alerter.send(Alert(Severity.ERROR, EventId.SITE_INVALID, error))
        if job.area_id is not None:
            if name is None:
                return self._aborted("Bereich gibt es nicht mehr")
            if name.casefold() not in areas.ids:
                return self._aborted(f"Bereich '{name}' ist ausgeschaltet oder fehlerhaft")
        site = job.site or name
        what = f"'{site}'" if site else "alle Websites"
        self.out.write(f"Auftrag {job.id} ({job.kind}, {what}) von {job.requested_by}\n")
        log.info("Auftrag %d: %s für %s, von %s", job.id, job.kind, what, job.requested_by)
        options = Options(
            preview=job.kind == portal.JobKind.PREVIEW,
            force=job.force,
            allow_mass_delete=job.allow_mass_delete,
            site=site,
        )
        runner = Runner(
            areas.config,
            options,
            self.out,
            self.alerter,
            cancel=functools.partial(portal.cancel_requested, self.db, job),
            progress=functools.partial(portal.set_job_progress, self.db, job),
        )
        try:
            if job.kind == portal.JobKind.ROLLBACK:
                if not site:
                    return self._aborted("Rollback braucht eine Website")
                results = [runner.rollback(job.release)]
            elif job.kind == portal.JobKind.PREVIEW and not site:
                return self._aborted("Vorschau braucht einen Bereich oder eine Website")
            else:
                results = runner.run()
        except (UnknownSiteError, SiteConfigError) as exc:
            return self._aborted(str(exc))
        code = exit_code(results)
        summary = summarize(results, code)
        if runner.cancelled:
            summary = f"Abgebrochen auf Wunsch. {summary}"
        if job.kind == portal.JobKind.RUN:
            self.alerter.send(summary_alert(results, code))
        run_id = history.record(
            areas.config,
            kind=job.kind,
            trigger=job.trigger,
            selection=site,
            results=results,
            code=code,
            summary=summary,
            area_ids=areas.ids,
        )
        status = job_status(results, code, runner.cancelled)
        return Outcome(status, code, _message(results, summary), run_id)
