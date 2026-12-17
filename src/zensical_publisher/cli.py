"""Einstiegspunkt ``zensical-publisher``: ``validate``, ``plan``, ``run``, ``preview``,
``rollback``, ``releases``, ``portal``, ``new``, ``migrate-blog`` und ``info``."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TextIO

from zensical_publisher import __version__, compare, history, legacy_import, portal
from zensical_publisher.alerts import (
    Alert,
    Alerter,
    EventId,
    Severity,
    default_alerter,
)
from zensical_publisher.config import Config, ConfigError, Mode, load_config
from zensical_publisher.discovery import discover
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.jobqueue import JobQueue
from zensical_publisher.logs import setup_logging
from zensical_publisher.migrate_blog import MigrationError, migrate
from zensical_publisher.publish import list_releases
from zensical_publisher.runner import (
    Options,
    Runner,
    UnknownSiteError,
    exit_code,
    print_report,
    summarize,
    summary_alert,
)
from zensical_publisher.runtime import LOCK_FILE, LockError, RunLock
from zensical_publisher.scaffold import ScaffoldError, create_area
from zensical_publisher.siteconfig import SiteConfigError, load_defaults
from zensical_publisher.watchdog import check_scheduler

CONFIG_ENV = "ZENSICAL_PUBLISHER_CONFIG"
WINDOWS_DEFAULT_CONFIG = r"C:\ProgramData\zensical-publisher\config.yaml"


def default_config_path() -> str:
    """Pfad der Konfiguration: Umgebungsvariable, sonst Standardort je Betriebssystem."""
    if env := os.environ.get(CONFIG_ENV):
        return env
    return WINDOWS_DEFAULT_CONFIG if os.name == "nt" else "config.yaml"


def zensical_version() -> str:
    """Installierte Zensical-Version oder ``"nicht installiert"``."""
    try:
        return version("zensical")
    except PackageNotFoundError:
        return "nicht installiert"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zensical-publisher",
        description="Markdown-Ordner mit Zensical bauen und als Websites veröffentlichen.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help=f"Konfigurationsdatei (Vorgabe: ${CONFIG_ENV} oder {default_config_path()})",
    )
    sub = parser.add_subparsers(dest="command", metavar="BEFEHL")
    sub.add_parser("info", help="Versionen von zensical-publisher und Zensical anzeigen")
    sub.add_parser("validate", help="Konfiguration prüfen, ohne etwas zu bauen")
    plan = sub.add_parser("plan", help="bauen und zeigen, was sich ändern würde (ändert nichts)")
    run = sub.add_parser("run", help="bauen und veröffentlichen")
    for p in (plan, run):
        p.add_argument("--site", metavar="NAME", help="nur diese Website (Name oder slug)")
    run.add_argument(
        "--queued",
        action="store_true",
        help="Aufträge aus dem Portal abarbeiten (statt selbst Websites auszuwählen)",
    )
    run.add_argument(
        "--wait",
        type=float,
        default=60.0,
        metavar="MINUTEN",
        help="mit --queued: so lange auf einen laufenden Lauf warten (Vorgabe: 60)",
    )
    run.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="auch veröffentlichen, wenn der Löschschutz anschlägt",
    )
    run.add_argument(
        "--force",
        action="store_true",
        help="auch bauen, wenn sich die Quelle seit dem letzten Lauf nicht geändert hat",
    )
    preview = sub.add_parser(
        "preview", help="Vorschau unter _vorschau/<slug>/ bauen (nur für Bearbeiter sichtbar)"
    )
    preview.add_argument("--site", metavar="NAME", required=True, help="Website oder Eintrag")
    back = sub.add_parser("rollback", help="Website auf eine frühere Version zurückschalten")
    back.add_argument("--site", metavar="NAME", required=True, help="Website (Name oder slug)")
    back.add_argument("--release", metavar="ID", help="Version (Vorgabe: die vorige)")
    rel = sub.add_parser("releases", help="ausgelieferte und frühere Versionen einer Website")
    rel.add_argument("--site", metavar="SLUG", required=True, help="slug der Website")
    portal_cmd = sub.add_parser("portal", help="Portal-Datenbank und Zeitsteuerung")
    portal_sub = portal_cmd.add_subparsers(dest="portal_command", metavar="BEFEHL", required=True)
    portal_sub.add_parser("init-db", help="portal.db anlegen oder auf den Stand bringen")
    check = portal_sub.add_parser(
        "check-scheduler", help="Zeitsteuerung des Portals prüfen (Ereignis 2010 bei Problemen)"
    )
    check.add_argument("--max-age", type=float, default=15.0, metavar="MIN")
    check.add_argument("--max-wait", type=float, default=30.0, metavar="MIN")
    ensure = portal_sub.add_parser(
        "ensure-schedule",
        help="tägliche Zeitpläne für alle Websites anlegen, falls es keine gibt (Umzug ins Portal)",
    )
    ensure.add_argument(
        "--time", required=True, action="append", metavar="HH:MM", help="Uhrzeit, mehrfach möglich"
    )
    ensure.add_argument("--disabled", action="store_true", help="Zeitpläne ausgeschaltet anlegen")
    imp = sub.add_parser(
        "import",
        help="Bereiche der Vorgängerlösung übernehmen (erst Plan, dann --apply ins Portal)",
    )
    imp.add_argument(
        "projekte",
        type=Path,
        nargs="?",
        help="Ordner mit den alten Projektordnern (sync.config.json)",
    )
    imp.add_argument("--plan", type=Path, metavar="DATEI", help="Plan (JSON) hierhin schreiben")
    imp.add_argument(
        "--workspace",
        type=Path,
        metavar="ORDNER",
        help="Arbeitsordner der alten Lösung für relative Pfade (Vorgabe: über PROJEKTE)",
    )
    imp.add_argument(
        "--apply", type=Path, metavar="DATEI", help="geprüften Plan ins Portal übernehmen"
    )
    cmp_ = sub.add_parser(
        "compare",
        help="Parallelbetrieb: neuen Stand (publish.root) mit den alten Ordnern vergleichen",
    )
    cmp_.add_argument("--old-root", type=Path, metavar="ORDNER", help="Wurzel der alten Site")
    cmp_.add_argument(
        "--plan", type=Path, metavar="DATEI", help="Plan von 'import' (alte Zielordner je slug)"
    )
    cmp_.add_argument("--site", metavar="SLUG", help="nur diese Website")
    new = sub.add_parser("new", help="neuen Bereich aus der Vorlage anlegen")
    new.add_argument("ziel", type=Path, help="neuer oder leerer Ordner")
    new.add_argument("--name", required=True, help="Titel des Bereichs")
    new.add_argument("--blog", action="store_true", help="mit Blog und Beispielbeitrag")
    mig = sub.add_parser(
        "migrate-blog",
        help="Blog des Vorgängerprojekts aufs Blog-Plugin umstellen (Quelle bleibt unverändert)",
    )
    mig.add_argument("quelle", type=Path, help="Ordner des Bereichs mit blog/posts")
    mig.add_argument("ziel", type=Path, help="neuer Ordner für das Ergebnis")
    return parser


def cmd_info(out: TextIO) -> ExitCode:
    out.write(f"zensical-publisher {__version__}\n")
    out.write(f"Zensical {zensical_version()}\n")
    out.write(f"Python {sys.version.split()[0]}\n")
    return ExitCode.OK


def cmd_new(target: Path, name: str, blog: bool, out: TextIO) -> ExitCode:
    created = create_area(target, name, blog=blog)
    out.write(f"Bereich '{name}' angelegt in {created.path} ({len(created.files)} Dateien)\n")
    out.write("Eintrag für die Konfiguration (sites:):\n")
    out.write(f"  - name: {name}\n    path: {created.path}\n    slug: {created.slug}\n")
    return ExitCode.OK


def cmd_migrate_blog(source: Path, target: Path, out: TextIO) -> ExitCode:
    report = migrate(source, target)
    out.write(f"Kopie mit umgestelltem Blog: {target}\n")
    for change in report.changes:
        out.write(f"- {change}\n")
    for warning in report.warnings:
        out.write(f"! {warning}\n")
    out.write(
        "Ergebnis prüfen (z. B. mit 'plan'), dann den alten Ordner durch den neuen ersetzen.\n"
    )
    return ExitCode.WARNINGS if report.warnings else ExitCode.OK


def cmd_without_config(args: argparse.Namespace, out: TextIO) -> ExitCode:
    """Befehle, die ohne Konfiguration auskommen (``new``, ``migrate-blog``)."""
    try:
        if args.command == "new":
            return cmd_new(args.ziel, args.name, args.blog, out)
        return cmd_migrate_blog(args.quelle, args.ziel, out)
    except (ScaffoldError, MigrationError) as exc:
        out.write(f"Fehler: {exc}\n")
        return ExitCode.ABORTED


def cmd_validate(config: Config, out: TextIO) -> ExitCode:
    load_defaults(config.zensical.defaults_file)
    area_errors: list[str] = []
    if config.portal is not None:
        areas = portal.with_areas(config)
        out.write(f"Portal: {config.portal.database} ({len(areas.ids)} Bereich/Bereiche)\n")
        config, area_errors = areas.config, areas.errors
        for error in area_errors:
            out.write(f"! {error}\n")
    out.write(f"Konfiguration in Ordnung: {len(config.sites)} Eintrag/Einträge\n")
    out.write(f"Ziel: {config.publish.root} (Versionen in {config.publish.releases_dir}, ")
    out.write(f"Zugriffsregeln: {config.publish.access})\n")
    if config.zensical.mermaid_js is None:
        out.write("Diagramme: Mermaid wird aus dem Internet geladen (zensical.mermaid_js fehlt)\n")
    elif not config.zensical.mermaid_js.is_file():
        raise ConfigError(f"zensical.mermaid_js nicht gefunden: {config.zensical.mermaid_js}")
    enabled = [s for s in config.sites if s.enabled]
    targets, problems = discover(config, enabled)
    for entry in config.sites:
        state = "" if entry.enabled else " [ausgeschaltet]"
        groups = ", ".join(entry.read_groups) or "alle angemeldeten Benutzer"
        out.write(f"- {entry.name} ({entry.mode}){state}\n    Quelle: {entry.path}\n")
        out.write(f"    Lesen: {groups}\n")
        for target in (t for t in targets if t.entry is entry):
            if entry.mode is Mode.SUBFOLDERS:
                out.write(f"    → {target.name} ({target.slug})\n")
        for problem in (p for p in problems if p.entry is entry):
            out.write(f"    ! {problem.label}: {problem.message}\n")
    return ExitCode.WARNINGS if problems or area_errors else ExitCode.OK


def load_areas(config: Config, out: TextIO, alerter: Alerter) -> portal.Areas:
    """Bereiche aus dem Portal dazuladen; fehlerhafte melden (Ereignis 2006)."""
    areas = portal.with_areas(config)
    for error in areas.errors:
        out.write(f"! {error}\n")
        alerter.send(Alert(Severity.ERROR, EventId.SITE_INVALID, error))
    return areas


def cmd_run(config: Config, options: Options, out: TextIO, alerter: Alerter) -> ExitCode:
    setup_logging(config.runtime.log_dir, console=False)
    try:
        with RunLock(config.runtime.state_dir / LOCK_FILE):
            areas = load_areas(config, out, alerter)
            results = Runner(areas.config, options, out, alerter).run()
    except LockError as exc:
        alerter.send(Alert(Severity.WARNING, EventId.RUN_ABORTED, str(exc)))
        out.write(f"Fehler: {exc}\n")
        return ExitCode.ABORTED
    print_report(results, out)
    code = exit_code(results)
    if areas.errors:  # fehlerhafte Bereiche werden nicht veröffentlicht
        code = max(code, ExitCode.PARTIAL_FAILURE)
    if not options.dry_run:
        kind = portal.JobKind.PREVIEW if options.preview else portal.JobKind.RUN
        if not options.preview:
            alerter.send(summary_alert(results, code))
        history.record(
            areas.config,
            kind=kind,
            trigger="cli",
            selection=options.site,
            results=results,
            code=code,
            summary=summarize(results, code),
            area_ids=areas.ids,
        )
    return code


def cmd_rollback(
    config: Config, site: str, release: str | None, out: TextIO, alerter: Alerter
) -> ExitCode:
    setup_logging(config.runtime.log_dir, console=False)
    try:
        with RunLock(config.runtime.state_dir / LOCK_FILE):
            areas = load_areas(config, out, alerter)
            result = Runner(areas.config, Options(site=site), out, alerter).rollback(release)
    except LockError as exc:
        out.write(f"Fehler: {exc}\n")
        return ExitCode.ABORTED
    print_report([result], out)
    code = exit_code([result])
    history.record(
        areas.config,
        kind=portal.JobKind.ROLLBACK,
        trigger="cli",
        selection=site,
        results=[result],
        code=code,
        summary=result.message,
        area_ids=areas.ids,
    )
    return code


def cmd_releases(config: Config, slug: str, out: TextIO) -> ExitCode:
    found = list_releases(config.publish.root, config.publish.releases_dir, slug)
    if not found:
        out.write(f"Keine Versionen von '{slug}' unter {config.publish.root}\n")
        return ExitCode.WARNINGS
    for release in found:
        state = "online" if release.live else "vorrätig"
        out.write(f"{release.id}  {state:9} {release.published or ''}\n")
    return ExitCode.OK


def cmd_portal(config: Config, args: argparse.Namespace, out: TextIO, alerter: Alerter) -> ExitCode:
    if config.portal is None:
        raise ConfigError("Abschnitt 'portal' mit 'database' fehlt in der Konfiguration")
    if args.portal_command == "init-db":
        version = portal.init_db(config.portal.database)
        out.write(f"Portal-Datenbank bereit: {config.portal.database} (Schema {version})\n")
        return ExitCode.OK
    if args.portal_command == "ensure-schedule":
        with portal.connect(config.portal.database) as conn:
            created = portal.ensure_full_schedule(
                conn, args.time, enabled=not args.disabled, user=getpass.getuser()
            )
        state = "ausgeschaltet" if args.disabled else "eingeschaltet"
        out.write(
            f"Zeitplan für alle Websites angelegt: täglich {', '.join(args.time)} ({state})\n"
            if created
            else "Es gibt schon einen Zeitplan für alle Websites; nichts geändert.\n"
        )
        return ExitCode.OK
    setup_logging(config.runtime.log_dir, console=False)
    code, problems = check_scheduler(config, alerter, max_age=args.max_age, max_wait=args.max_wait)
    for problem in problems:
        out.write(f"! {problem}\n")
    if not problems:
        out.write("Zeitsteuerung in Ordnung\n")
    return code


def _print_candidates(candidates: list[legacy_import.Candidate], out: TextIO) -> None:
    for c in candidates:
        out.write(f"[{c.status}] {c.name} -> /{c.slug}/  ({c.path})\n")
        for note in c.notes:
            out.write(f"    - {note}\n")


def cmd_import(config: Config, args: argparse.Namespace, out: TextIO) -> ExitCode:
    if args.apply is not None:
        if args.projekte is not None or args.plan is not None:
            raise ConfigError("--apply nur allein angeben (ohne PROJEKTE und --plan)")
        if config.portal is None:
            raise ConfigError(
                "'import --apply' braucht den Abschnitt 'portal' in der Konfiguration"
            )
        plan = legacy_import.read_plan(args.apply)
        with portal.connect(config.portal.database) as conn:
            result = legacy_import.apply(config, conn, plan, getpass.getuser())
        for line in result.skipped:
            out.write(f"übersprungen: {line}\n")
        for line in result.errors:
            out.write(f"Fehler: {line}\n")
        if result.errors:
            out.write("Nichts übernommen. Plan korrigieren und erneut ausführen.\n")
            return ExitCode.ABORTED
        out.write(
            f"{len(result.created)} Bereich(e) ausgeschaltet im Portal angelegt. "
            "Im Portal prüfen und einschalten.\n"
        )
        return ExitCode.OK
    if args.projekte is None or args.plan is None:
        raise ConfigError("PROJEKTE und --plan angeben (oder --apply DATEI)")
    workspace = args.workspace or args.projekte.resolve().parent
    if config.portal is not None and config.portal.database.is_file():
        with portal.connect(config.portal.database) as conn:
            existing = legacy_import.existing_entries(config, conn)
    else:
        existing = legacy_import.existing_entries(config, None)
    candidates = legacy_import.scan(args.projekte, workspace, config, existing)
    legacy_import.write_plan(args.plan, candidates)
    _print_candidates(candidates, out)
    counts = {s: sum(c.status == s for c in candidates) for s in ("neu", "vorhanden", "Problem")}
    out.write(
        f"{len(candidates)} Projekt(e): {counts['neu']} neu, {counts['vorhanden']} vorhanden, "
        f"{counts['Problem']} mit Problem. Plan: {args.plan}\n"
    )
    return ExitCode.WARNINGS if counts["Problem"] else ExitCode.OK


def cmd_compare(config: Config, args: argparse.Namespace, out: TextIO) -> ExitCode:
    if args.old_root is None and args.plan is None:
        raise ConfigError("--old-root oder --plan angeben")
    targets = compare.old_targets(args.plan) if args.plan is not None else {}
    results = compare.compare(config.publish.root, args.old_root, targets, args.site)
    if not results:
        out.write(f"Keine Websites unter {config.publish.root}\n")
        return ExitCode.WARNINGS
    for line in compare.report(results):
        out.write(line + "\n")
    bad = sum(not r.ok for r in results)
    out.write(f"{len(results)} Website(s), {bad} zu prüfen\n")
    return ExitCode.WARNINGS if bad else ExitCode.OK


def cmd_queued(config: Config, wait: float, out: TextIO, alerter: Alerter) -> ExitCode:
    if config.portal is None:
        raise ConfigError("'run --queued' braucht den Abschnitt 'portal' in der Konfiguration")
    setup_logging(config.runtime.log_dir, console=False)
    return JobQueue(config, out, alerter).process(wait=wait)


def dispatch(config: Config, args: argparse.Namespace, out: TextIO, alerter: Alerter) -> ExitCode:
    """Befehle, die eine Konfiguration brauchen."""
    simple = {
        "validate": lambda: cmd_validate(config, out),
        "portal": lambda: cmd_portal(config, args, out, alerter),
        "import": lambda: cmd_import(config, args, out),
        "compare": lambda: cmd_compare(config, args, out),
        "releases": lambda: cmd_releases(config, args.site, out),
        "rollback": lambda: cmd_rollback(config, args.site, args.release, out, alerter),
    }
    if args.command in simple:
        return simple[args.command]()
    if args.command == "run" and args.queued:
        if args.site:
            raise ConfigError("--queued und --site schließen sich aus")
        return cmd_queued(config, args.wait * 60, out, alerter)
    options = Options(
        dry_run=args.command == "plan",
        preview=args.command == "preview",
        allow_mass_delete=getattr(args, "allow_mass_delete", False),
        force=getattr(args, "force", False),
        site=args.site,
    )
    return cmd_run(config, options, out, alerter)


def main(
    argv: Sequence[str] | None = None,
    out: TextIO | None = None,
    alerter: Alerter | None = None,
) -> int:
    out = out or sys.stdout
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "info":
        return cmd_info(out)
    if args.command is None:
        parser.print_help(out)
        return ExitCode.ABORTED
    if args.command in {"new", "migrate-blog"}:
        return cmd_without_config(args, out)

    config_path: Path = args.config or Path(default_config_path())
    try:
        config = load_config(config_path)
        return dispatch(config, args, out, alerter or default_alerter())
    except (
        ConfigError,
        SiteConfigError,
        UnknownSiteError,
        portal.PortalError,
        legacy_import.LegacyImportError,
    ) as exc:
        out.write(f"Fehler: {exc}\n")
        if alerter is None and args.command in {"run", "rollback"}:
            default_alerter().send(Alert(Severity.ERROR, EventId.RUN_ABORTED, str(exc)))
        return ExitCode.ABORTED
