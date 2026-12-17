"""Ablauf von ``plan`` und ``run``: je Website kopieren, aufbereiten, bauen, prüfen,
veröffentlichen."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, TextIO

from zensical_publisher import __version__, access, blog, content, mermaid
from zensical_publisher.alerts import Alert, Alerter, EventId, RecordingAlerter, Severity
from zensical_publisher.build import run_build
from zensical_publisher.config import Access, Config, SiteEntry
from zensical_publisher.discovery import Problem, Target, discover
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.obsidian import check_settings
from zensical_publisher.publish import (
    Diff,
    PublishError,
    compare,
    delete_guard,
    new_release_id,
    publish,
    read_marker,
    replace_dir,
    rollback,
)
from zensical_publisher.siteconfig import (
    build_site_config,
    load_defaults,
    site_url,
    write_site_config,
)
from zensical_publisher.stage import StageError, stage
from zensical_publisher.state import SiteState, StateStore, fingerprint

log = logging.getLogger("zensical_publisher.runner")

PREVIEW_DIR = "_vorschau"


class Status(StrEnum):
    PUBLISHED = "veröffentlicht"
    PLANNED = "bereit (nicht veröffentlicht)"
    UNCHANGED = "unverändert"
    GUARDED = "Löschschutz"
    FAILED = "fehlgeschlagen"
    PREVIEWED = "Vorschau aktualisiert"
    ROLLED_BACK = "zurückgeschaltet"


@dataclass
class SiteResult:
    name: str
    slug: str | None
    status: Status
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    diff: Diff | None = None
    entry: str | None = None
    """Name des Eintrags (bei ``subfolders`` mit ``{subfolder}``)."""

    @property
    def failed(self) -> bool:
        return self.status in {Status.FAILED, Status.GUARDED}


@dataclass(frozen=True)
class Options:
    dry_run: bool = False
    """Nur bauen und vergleichen (``plan``), nichts veröffentlichen, keinen Zustand schreiben."""
    allow_mass_delete: bool = False
    force: bool = False
    """Auch bauen, wenn sich die Quelle seit dem letzten Lauf nicht geändert hat."""
    site: str | None = None
    """Nur diese Website bzw. diesen Eintrag (Name oder slug)."""
    preview: bool = False
    """Vorschau bauen (``_vorschau/<slug>/``, nur für Bearbeiter), nichts veröffentlichen."""


class UnknownSiteError(Exception):
    pass


def _matches(wanted: str, *names: str | None) -> bool:
    return any(n is not None and n.casefold() == wanted for n in names)


class Runner:
    def __init__(  # noqa: PLR0913 - Rückmeldewege für Portal-Aufträge sind benannt
        self,
        config: Config,
        options: Options,
        out: TextIO,
        alerter: Alerter | None = None,
        state: StateStore | None = None,
        *,
        cancel: Callable[[], bool] | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.options = options
        self.out = out
        self.alerter: Alerter = alerter or RecordingAlerter()
        self.state = state or StateStore(config.runtime.state_dir)
        self.cancel = cancel or (lambda: False)
        self.progress = progress
        self.cancelled = False
        """Wurde der Lauf auf Wunsch abgebrochen (nur zwischen zwei Websites)?"""

    def _log(self, slug: str, text: str, level: int = logging.INFO) -> None:
        self.out.write(f"[{slug}] {text}\n")
        self.out.flush()
        log.log(level, text, extra={"site": slug})
        if self.progress is not None:
            self.progress(f"{slug}: {text}")

    def _alert(self, severity: Severity, event: EventId, message: str, site: str) -> None:
        self.alerter.send(Alert(severity, event, message, site))

    def select(self) -> tuple[list[Target], list[Problem]]:
        entries = [e for e in self.config.sites if e.enabled]
        wanted = self.options.site.casefold() if self.options.site else None
        if wanted:
            entries = list(self.config.sites)
        targets, problems = discover(self.config, entries)
        if wanted is None:
            return targets, problems
        by_entry = [e for e in entries if _matches(wanted, e.name, e.slug)]
        if by_entry:
            keep = {id(e) for e in by_entry}
            return (
                [t for t in targets if id(t.entry) in keep],
                [p for p in problems if id(p.entry) in keep],
            )
        chosen = [t for t in targets if _matches(wanted, t.name, t.slug)]
        chosen_problems = [p for p in problems if _matches(wanted, p.label)]
        if not chosen and not chosen_problems:
            raise UnknownSiteError(f"Website '{self.options.site}' ist nicht konfiguriert")
        return chosen, chosen_problems

    def run(self) -> list[SiteResult]:
        defaults = load_defaults(self.config.zensical.defaults_file)
        targets, problems = self.select()
        results = []
        for problem in problems:
            self._log(problem.label, problem.message, logging.ERROR)
            self._alert(Severity.ERROR, EventId.SOURCE_UNREACHABLE, problem.message, problem.label)
            results.append(SiteResult(problem.label, None, Status.FAILED, problem.message))
        for target in targets:
            if self.cancel():
                self.cancelled = True
                self._log(target.slug, "Abgebrochen auf Wunsch, übrige Websites unverändert")
                break
            if self.options.preview:
                result = self.preview_target(target, defaults)
            else:
                result = self.run_target(target, defaults)
            result.entry = target.entry.name
            self._report(result)
            results.append(result)
        return results

    def _report(self, result: SiteResult) -> None:
        slug = result.slug or result.name
        if result.status is Status.FAILED:
            self._alert(Severity.ERROR, EventId.SITE_FAILED, result.message, slug)
        elif result.status is Status.GUARDED:
            self._alert(Severity.ERROR, EventId.DELETE_GUARD, result.message, slug)
        for warning in result.warnings:
            log.warning(warning, extra={"site": slug})

    def _settings_key(self, entry: SiteEntry, defaults: dict[str, Any]) -> str:
        cfg = self.config
        return repr(
            (
                entry.model_dump(mode="json"),
                defaults,
                cfg.zensical.base_url,
                cfg.publish.access,
                mermaid.version_key(cfg.zensical.mermaid_js),
            )
        )

    def _prepare_work(
        self,
        target: Target,
        defaults: dict[str, Any],
        warnings: list[str],
        url_path: str | None = None,
    ) -> int:
        """Quelle kopieren, Obsidian und Dateilisten aufbereiten, zensical.toml schreiben."""
        work = self.config.runtime.work_dir / target.slug
        self._log(target.slug, f"Quelle einlesen: {target.path}")
        staged = stage(target.path, work / "docs", self.config.site_value(target.entry, "ignore"))
        warnings += [f"Verknüpfung übersprungen: {p}" for p in staged.skipped_links]
        warnings += [f"Nicht lesbar: {p}" for p in staged.unreadable]
        warnings += [f"Nicht übernommen (Zugriffsregeln setzt der Publisher): {p}"
                     for p in staged.blocked]  # fmt: skip
        warnings += check_settings(target.path)
        warnings += [str(f) for f in content.transform(work / "docs")]
        has_blog = blog.has_blog(work / "docs")
        if has_blog:
            warnings += [str(f) for f in blog.prepare(work / "docs").findings]
        scripts: tuple[str, ...] = ()
        script = self.config.zensical.mermaid_js
        if script and mermaid.uses_mermaid(work / "docs"):
            if script.is_file():
                scripts = (mermaid.install(work / "docs", script),)
            else:
                warnings.append(f"zensical.mermaid_js fehlt ({script}), Diagramme laden online")
        site_config = build_site_config(
            self.config,
            defaults,
            name=target.name,
            slug=target.slug,
            description=target.entry.description,
            blog=has_blog,
            scripts=scripts,
            url_path=url_path,
        )
        write_site_config(work / "zensical.toml", site_config)
        return staged.files

    def run_target(  # noqa: PLR0911, PLR0912 - eine Rückgabe je Abbruchgrund ist lesbarer
        self, target: Target, defaults: dict[str, Any]
    ) -> SiteResult:
        cfg, entry, slug = self.config, target.entry, target.slug
        work = cfg.runtime.work_dir / slug
        live = cfg.publish.root / slug
        ignore = cfg.site_value(entry, "ignore")
        warnings: list[str] = []

        def result(status: Status, message: str = "", diff: Diff | None = None) -> SiteResult:
            return SiteResult(target.name, slug, status, message, warnings, diff)

        try:
            fp = fingerprint(target.path, ignore, self._settings_key(entry, defaults))
        except OSError as exc:
            return result(Status.FAILED, f"Quelle nicht lesbar: {exc}")
        saved = self.state.get(slug)
        live_release = read_marker(live).get("release")
        if (
            not self.options.force
            and saved
            and saved.fingerprint == fp
            and saved.release == live_release
        ):
            self._log(slug, "Quelle seit dem letzten Lauf unverändert, kein Build")
            return result(Status.UNCHANGED, "Quelle unverändert")

        try:
            files = self._prepare_work(target, defaults, warnings)
        except (StageError, OSError) as exc:
            return result(Status.FAILED, str(exc))

        strict: bool = cfg.site_value(entry, "strict")
        self._log(slug, f"Bauen ({files} Dateien){' im strikten Modus' if strict else ''}")
        build = run_build(work, strict=strict)
        warnings += [str(w) for w in build.warnings]
        if not build.ok:
            msg = f"Build fehlgeschlagen (Exit-Code {build.exit_code})"
            if strict and build.warnings:
                msg += ": strikter Modus, Warnungen verhindern die Veröffentlichung"
            return result(Status.FAILED, f"{msg}\n{build.tail()}")

        site_out = work / "site"
        try:
            access.prepare_site(cfg.publish.access, site_out, entry.read_groups)
            access.verify_site(cfg.publish.access, site_out)
            diff = compare(site_out, live)
        except (access.AccessError, OSError) as exc:
            return result(Status.FAILED, f"Zugriffsregel oder Ziel: {exc}")
        self._log(slug, f"Gebaut in {build.seconds:.1f} s, Änderungen: {diff.summary()}")

        if diff.live_exists and not (diff.added or diff.changed or diff.removed):
            if not self.options.dry_run:
                self.state.set(slug, SiteState(fp, live_release))
            return result(Status.UNCHANGED, "Website ist bereits aktuell", diff)
        guard = delete_guard(
            diff,
            cfg.site_value(entry, "max_delete_ratio"),
            cfg.site_value(entry, "delete_guard_min_files"),
        )
        if guard and not self.options.allow_mass_delete:
            return result(Status.GUARDED, guard, diff)
        if self.options.dry_run:
            return result(Status.PLANNED, f"Ziel: {live}", diff)

        releases_root = cfg.publish.root / cfg.publish.releases_dir
        try:
            access.prepare_releases(cfg.publish.access, releases_root)
            published = publish(
                site_out,
                root=cfg.publish.root,
                slug=slug,
                releases_dir=cfg.publish.releases_dir,
                keep_releases=cfg.publish.keep_releases,
                release_id=new_release_id(),
                meta={"publisher": __version__},
            )
        except (PublishError, OSError) as exc:
            return result(Status.FAILED, str(exc), diff)
        if published.method == "mirror":
            msg = "Umschalten nicht möglich (Datei gesperrt?), stattdessen gespiegelt"
            warnings.append(msg)
            self._alert(Severity.WARNING, EventId.PUBLISH_FALLBACK, msg, slug)
        self.state.set(slug, SiteState(fp, published.release_id))
        msg = f"Version {published.release_id} unter {live}"
        if published.previous_release:
            msg += f" (vorher {published.previous_release})"
        return result(Status.PUBLISHED, msg, diff)

    def preview_groups(self, entry: SiteEntry) -> tuple[str, ...]:
        extra = self.config.portal.preview_groups if self.config.portal else ()
        return tuple(dict.fromkeys((*entry.edit_groups, *extra)))

    def preview_target(self, target: Target, defaults: dict[str, Any]) -> SiteResult:
        """Baut die Website nach ``_vorschau/<slug>/``; nur Bearbeiter dürfen sie sehen.

        Ohne Löschschutz und Fingerabdruck, Warnungen verhindern die Vorschau nicht.
        """
        cfg, slug = self.config, target.slug
        warnings: list[str] = []

        def result(status: Status, message: str = "") -> SiteResult:
            return SiteResult(target.name, slug, status, message, warnings)

        groups = self.preview_groups(target.entry)
        if cfg.publish.access is Access.WEBCONFIG and not groups:
            return result(
                Status.FAILED,
                "Vorschau nicht möglich: keine Bearbeitergruppen (edit_groups) und keine "
                "portal.preview_groups eingetragen",
            )
        url_path = f"{PREVIEW_DIR}/{slug}"
        try:
            self._prepare_work(target, defaults, warnings, url_path=url_path)
        except (StageError, OSError) as exc:
            return result(Status.FAILED, str(exc))
        self._log(slug, "Vorschau bauen")
        build = run_build(cfg.runtime.work_dir / slug, strict=False)
        warnings += [str(w) for w in build.warnings]
        if not build.ok:
            return result(
                Status.FAILED, f"Build fehlgeschlagen (Exit-Code {build.exit_code})\n{build.tail()}"
            )
        site_out = cfg.runtime.work_dir / slug / "site"
        previews = cfg.publish.root / PREVIEW_DIR
        try:
            access.prepare_site(cfg.publish.access, site_out, groups)
            access.verify_site(cfg.publish.access, site_out)
            access.prepare_previews(cfg.publish.access, previews)
            replace_dir(site_out, previews / slug)
        except (access.AccessError, OSError) as exc:
            return result(Status.FAILED, f"Vorschau nicht abgelegt: {exc}")
        where = site_url(cfg.zensical.base_url, url_path) or str(previews / slug)
        return result(Status.PREVIEWED, f"Vorschau unter {where}")

    def rollback(self, release: str | None) -> SiteResult:
        """Schaltet eine Website auf eine frühere Version zurück.

        Die Zugriffsregel kommt dabei aus dem heutigen Eintrag (nicht aus der alten
        Version). Der Fingerabdruck der Quelle wird gespeichert: Der nächste Lauf baut
        erst wieder, wenn sich die Quelle ändert.
        """
        targets, problems = self.select()
        if problems:
            raise UnknownSiteError(problems[0].message)
        if len(targets) != 1:
            names = ", ".join(t.slug for t in targets) or "keine"
            raise UnknownSiteError(f"Rollback braucht genau eine Website (gefunden: {names})")
        target = targets[0]
        cfg, entry, slug = self.config, target.entry, target.slug
        warnings: list[str] = []

        def prepare(site_dir: Path) -> None:
            access.prepare_site(cfg.publish.access, site_dir, entry.read_groups)
            access.verify_site(cfg.publish.access, site_dir)

        try:
            done = rollback(
                root=cfg.publish.root,
                slug=slug,
                releases_dir=cfg.publish.releases_dir,
                release_id=release,
                prepare=prepare,
            )
        except (PublishError, access.AccessError, OSError) as exc:
            failed = SiteResult(target.name, slug, Status.FAILED, str(exc), warnings)
            failed.entry = entry.name
            self._report(failed)
            return failed
        defaults = load_defaults(cfg.zensical.defaults_file)
        ignore = cfg.site_value(entry, "ignore")
        try:
            fp = fingerprint(target.path, ignore, self._settings_key(entry, defaults))
        except OSError as exc:
            fp = ""
            warnings.append(f"Quelle nicht lesbar ({exc}): der nächste Lauf baut neu")
        self.state.set(slug, SiteState(fp, done.release_id))
        msg = f"Version {done.release_id} ist wieder online"
        if done.previous_release:
            msg += f" (bisherige Version als {done.previous_release} aufbewahrt)"
        self._log(slug, msg)
        ok = SiteResult(target.name, slug, Status.ROLLED_BACK, msg, warnings, entry=entry.name)
        return ok


SUMMARY = {
    ExitCode.OK: (Severity.INFO, EventId.RUN_OK, "Lauf erfolgreich"),
    ExitCode.WARNINGS: (Severity.WARNING, EventId.RUN_WARNINGS, "Lauf mit Warnungen"),
    ExitCode.PARTIAL_FAILURE: (
        Severity.ERROR,
        EventId.RUN_FAILED,
        "Mindestens eine Website wurde nicht veröffentlicht",
    ),
}


def summarize(results: Sequence[SiteResult], code: ExitCode) -> str:
    counts: dict[str, int] = {}
    for r in results:
        counts[str(r.status)] = counts.get(str(r.status), 0) + 1
    detail = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
    return f"{SUMMARY[code][2]}: {detail or 'keine Website'}"


def summary_alert(results: Sequence[SiteResult], code: ExitCode) -> Alert:
    severity, event, _ = SUMMARY[code]
    return Alert(severity, event, summarize(results, code))


def exit_code(results: Sequence[SiteResult]) -> ExitCode:
    if any(r.failed for r in results):
        return ExitCode.PARTIAL_FAILURE
    if any(r.warnings for r in results):
        return ExitCode.WARNINGS
    return ExitCode.OK


def print_report(results: Sequence[SiteResult], out: TextIO) -> None:
    out.write("\nZusammenfassung\n")
    for r in results:
        label = f"{r.name} ({r.slug})" if r.slug else r.name
        out.write(f"- {label}: {r.status}")
        if r.message:
            first, *rest = r.message.splitlines()
            out.write(f" – {first}")
            for line in rest:
                out.write(f"\n    {line}")
        out.write("\n")
        for w in r.warnings:
            out.write(f"    Warnung: {w}\n")
    if not results:
        out.write("- keine Website ausgewählt\n")


__all__ = ["Options", "Runner", "SiteResult", "Status", "UnknownSiteError", "exit_code"]
