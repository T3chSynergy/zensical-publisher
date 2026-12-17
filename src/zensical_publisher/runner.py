"""Ablauf von ``plan`` und ``run``: je Website kopieren, bauen, prüfen, veröffentlichen."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TextIO

from zensical_publisher import __version__, content
from zensical_publisher.build import run_build
from zensical_publisher.config import Config, SiteEntry
from zensical_publisher.exitcodes import ExitCode
from zensical_publisher.obsidian import check_settings
from zensical_publisher.publish import (
    Diff,
    PublishError,
    compare,
    delete_guard,
    new_release_id,
    publish,
)
from zensical_publisher.siteconfig import (
    SiteConfigError,
    build_site_config,
    load_defaults,
    write_site_config,
)
from zensical_publisher.stage import StageError, stage


class Status(StrEnum):
    PUBLISHED = "veröffentlicht"
    PLANNED = "bereit (nicht veröffentlicht)"
    UNCHANGED = "unverändert"
    GUARDED = "Löschschutz"
    FAILED = "fehlgeschlagen"


@dataclass
class SiteResult:
    site: SiteEntry
    status: Status
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    diff: Diff | None = None

    @property
    def failed(self) -> bool:
        return self.status in {Status.FAILED, Status.GUARDED}


@dataclass(frozen=True)
class Options:
    dry_run: bool = False
    """Nur bauen und vergleichen (``plan``), nichts veröffentlichen."""
    allow_mass_delete: bool = False
    site: str | None = None
    """Nur diese Website (Name oder slug)."""


class UnknownSiteError(Exception):
    pass


def select_sites(config: Config, name: str | None) -> list[SiteEntry]:
    if name is None:
        return [s for s in config.sites if s.enabled]
    wanted = name.casefold()
    found = [s for s in config.sites if wanted in {s.slug, s.name.casefold()}]
    if not found:
        raise UnknownSiteError(f"Website '{name}' ist nicht konfiguriert")
    return found


class Runner:
    def __init__(self, config: Config, options: Options, out: TextIO) -> None:
        self.config = config
        self.options = options
        self.out = out

    def _log(self, site: SiteEntry, text: str) -> None:
        self.out.write(f"[{site.slug}] {text}\n")
        self.out.flush()

    def run(self) -> list[SiteResult]:
        defaults = load_defaults(self.config.zensical.defaults_file)
        return [
            self.run_site(site, defaults) for site in select_sites(self.config, self.options.site)
        ]

    def run_site(  # noqa: PLR0911 - eine Rückgabe je Abbruchgrund ist lesbarer
        self, site: SiteEntry, defaults: dict[str, object]
    ) -> SiteResult:
        cfg = self.config
        work = cfg.runtime.work_dir / site.slug
        warnings: list[str] = []
        try:
            self._log(site, f"Quelle einlesen: {site.path}")
            staged = stage(site.path, work / "docs", cfg.site_value(site, "ignore"))
            warnings += [f"Verknüpfung übersprungen: {p}" for p in staged.skipped_links]
            warnings += [f"Nicht lesbar: {p}" for p in staged.unreadable]
            warnings += check_settings(site.path)
            warnings += [str(f) for f in content.transform(work / "docs")]
            write_site_config(work / "zensical.toml", build_site_config(cfg, site, defaults))
        except (StageError, SiteConfigError, OSError) as exc:
            return SiteResult(site, Status.FAILED, str(exc), warnings)

        strict: bool = cfg.site_value(site, "strict")
        self._log(site, f"Bauen ({staged.files} Dateien){' im strikten Modus' if strict else ''}")
        build = run_build(work, strict=strict)
        warnings += [str(w) for w in build.warnings]
        if not build.ok:
            msg = f"Build fehlgeschlagen (Exit-Code {build.exit_code})"
            if strict and build.warnings:
                msg += ": strikter Modus, Warnungen verhindern die Veröffentlichung"
            return SiteResult(site, Status.FAILED, f"{msg}\n{build.tail()}", warnings)

        site_out = work / "site"
        live = cfg.publish.root / site.slug
        try:
            diff = compare(site_out, live)
        except OSError as exc:
            return SiteResult(site, Status.FAILED, f"Ziel nicht lesbar: {exc}", warnings)
        self._log(site, f"Gebaut in {build.seconds:.1f} s, Änderungen: {diff.summary()}")

        if diff.live_exists and not (diff.added or diff.changed or diff.removed):
            return SiteResult(site, Status.UNCHANGED, "Website ist bereits aktuell", warnings, diff)
        guard = delete_guard(
            diff,
            cfg.site_value(site, "max_delete_ratio"),
            cfg.site_value(site, "delete_guard_min_files"),
        )
        if guard and not self.options.allow_mass_delete:
            return SiteResult(site, Status.GUARDED, guard, warnings, diff)
        if self.options.dry_run:
            return SiteResult(site, Status.PLANNED, f"Ziel: {live}", warnings, diff)

        try:
            result = publish(
                site_out,
                root=cfg.publish.root,
                slug=site.slug,
                releases_dir=cfg.publish.releases_dir,
                keep_releases=cfg.publish.keep_releases,
                release_id=new_release_id(),
                meta={"publisher": __version__},
            )
        except PublishError as exc:
            return SiteResult(site, Status.FAILED, str(exc), warnings, diff)
        if result.method == "mirror":
            warnings.append("Umschalten nicht möglich (Datei gesperrt?), stattdessen gespiegelt")
        msg = f"Version {result.release_id} unter {live}"
        if result.previous_release:
            msg += f" (vorher {result.previous_release})"
        return SiteResult(site, Status.PUBLISHED, msg, warnings, diff)


def exit_code(results: Sequence[SiteResult]) -> ExitCode:
    if any(r.failed for r in results):
        return ExitCode.PARTIAL_FAILURE
    if any(r.warnings for r in results):
        return ExitCode.WARNINGS
    return ExitCode.OK


def print_report(results: Sequence[SiteResult], out: TextIO) -> None:
    out.write("\nZusammenfassung\n")
    for r in results:
        out.write(f"- {r.site.name} ({r.site.slug}): {r.status}")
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


__all__ = ["Options", "Runner", "SiteResult", "Status", "exit_code"]
