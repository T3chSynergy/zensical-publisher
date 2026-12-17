"""Einstiegspunkt ``zensical-publisher``.

Im Gerüst gibt es nur ``--version`` und ``info``. Die Befehle ``validate``, ``plan`` und
``run`` kommen mit Schritt 2 (siehe docs/architecture.md).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from typing import TextIO

from zensical_publisher import __version__
from zensical_publisher.exitcodes import ExitCode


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
    sub = parser.add_subparsers(dest="command", metavar="BEFEHL")
    sub.add_parser("info", help="Versionen von zensical-publisher und Zensical anzeigen")
    return parser


def cmd_info(out: TextIO) -> ExitCode:
    out.write(f"zensical-publisher {__version__}\n")
    out.write(f"Zensical {zensical_version()}\n")
    out.write(f"Python {sys.version.split()[0]}\n")
    return ExitCode.OK


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "info":
        return cmd_info(out)
    parser.print_help(out)
    return ExitCode.ABORTED
