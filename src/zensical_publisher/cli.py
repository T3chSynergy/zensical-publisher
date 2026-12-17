"""Einstiegspunkt ``zensical-publisher`` mit den Befehlen ``validate``, ``plan``, ``run``,
``new``, ``migrate-blog`` und ``info``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TextIO

from zensical_publisher import __version__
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
from zensical_publisher.logs import setup_logging
from zensical_publisher.migrate_blog import MigrationError, migrate
from zensical_publisher.runner import (
    Options,
    Runner,
    SiteResult,
    UnknownSiteError,
    exit_code,
    print_report,
)
from zensical_publisher.runtime import LOCK_FILE, LockError, RunLock
from zensical_publisher.scaffold import ScaffoldError, create_area
from zensical_publisher.siteconfig import SiteConfigError, load_defaults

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
        "--allow-mass-delete",
        action="store_true",
        help="auch veröffentlichen, wenn der Löschschutz anschlägt",
    )
    run.add_argument(
        "--force",
        action="store_true",
        help="auch bauen, wenn sich die Quelle seit dem letzten Lauf nicht geändert hat",
    )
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
    return ExitCode.WARNINGS if problems else ExitCode.OK


_SUMMARY = {
    ExitCode.OK: (Severity.INFO, EventId.RUN_OK, "Lauf erfolgreich"),
    ExitCode.WARNINGS: (Severity.WARNING, EventId.RUN_WARNINGS, "Lauf mit Warnungen"),
    ExitCode.PARTIAL_FAILURE: (
        Severity.ERROR,
        EventId.RUN_FAILED,
        "Mindestens eine Website wurde nicht veröffentlicht",
    ),
}


def summarize(results: list[SiteResult], code: ExitCode) -> str:
    counts: dict[str, int] = {}
    for r in results:
        counts[str(r.status)] = counts.get(str(r.status), 0) + 1
    detail = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
    return f"{_SUMMARY[code][2]}: {detail or 'keine Website'}"


def cmd_run(config: Config, options: Options, out: TextIO, alerter: Alerter) -> ExitCode:
    setup_logging(config.runtime.log_dir, console=False)
    try:
        with RunLock(config.runtime.state_dir / LOCK_FILE):
            results = Runner(config, options, out, alerter).run()
    except LockError as exc:
        alerter.send(Alert(Severity.WARNING, EventId.RUN_ABORTED, str(exc)))
        out.write(f"Fehler: {exc}\n")
        return ExitCode.ABORTED
    print_report(results, out)
    code = exit_code(results)
    if not options.dry_run:
        severity, event, _ = _SUMMARY[code]
        alerter.send(Alert(severity, event, summarize(results, code)))
    return code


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
        if args.command == "validate":
            return cmd_validate(config, out)
        options = Options(
            dry_run=args.command == "plan",
            allow_mass_delete=getattr(args, "allow_mass_delete", False),
            force=getattr(args, "force", False),
            site=args.site,
        )
        return cmd_run(config, options, out, alerter or default_alerter())
    except (ConfigError, SiteConfigError, UnknownSiteError) as exc:
        out.write(f"Fehler: {exc}\n")
        if alerter is None and args.command == "run":
            default_alerter().send(Alert(Severity.ERROR, EventId.RUN_ABORTED, str(exc)))
        return ExitCode.ABORTED
