"""Einstiegspunkt ``zensical-publisher`` mit den Befehlen ``validate``, ``plan``, ``run``
und ``info``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TextIO

from zensical_publisher import __version__
from zensical_publisher.config import Config, ConfigError, load_config
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.runner import (
    Options,
    Runner,
    UnknownSiteError,
    exit_code,
    print_report,
)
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
    return parser


def cmd_info(out: TextIO) -> ExitCode:
    out.write(f"zensical-publisher {__version__}\n")
    out.write(f"Zensical {zensical_version()}\n")
    out.write(f"Python {sys.version.split()[0]}\n")
    return ExitCode.OK


def cmd_validate(config: Config, out: TextIO) -> ExitCode:
    load_defaults(config.zensical.defaults_file)
    out.write(f"Konfiguration in Ordnung: {len(config.sites)} Website(s)\n")
    out.write(f"Ziel: {config.publish.root} (Versionen in {config.publish.releases_dir})\n")
    code = ExitCode.OK
    for site in config.sites:
        state = "" if site.enabled else " [ausgeschaltet]"
        reachable = site.path.is_dir()
        out.write(f"- {site.name} ({site.slug}){state}\n    Quelle: {site.path}")
        out.write("\n" if reachable else "  ← nicht erreichbar\n")
        if not reachable and site.enabled:
            code = ExitCode.WARNINGS
    return code


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "info":
        return cmd_info(out)
    if args.command is None:
        parser.print_help(out)
        return ExitCode.ABORTED

    config_path: Path = args.config or Path(default_config_path())
    try:
        config = load_config(config_path)
        if args.command == "validate":
            return cmd_validate(config, out)
        options = Options(
            dry_run=args.command == "plan",
            allow_mass_delete=getattr(args, "allow_mass_delete", False),
            site=args.site,
        )
        results = Runner(config, options, out).run()
    except (ConfigError, SiteConfigError, UnknownSiteError) as exc:
        out.write(f"Fehler: {exc}\n")
        return ExitCode.ABORTED
    print_report(results, out)
    return exit_code(results)
