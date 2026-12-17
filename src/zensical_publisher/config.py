"""Konfiguration ``config.yaml`` laden und prüfen.

Relative Pfade gelten relativ zum Ordner der Konfigurationsdatei. Die Datei enthält
keine Geheimnisse. Aufbau und Regeln: docs/architecture.md.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$"
RESERVED_SLUGS = frozenset({"_releases", "_vorschau", "assets", "search"})
DEFAULT_IGNORE = (".obsidian", ".trash", ".git", "*.tmp", "~$*", "Thumbs.db", "desktop.ini")


class ConfigError(Exception):
    """Konfiguration fehlt, ist kein gültiges YAML oder verletzt eine Regel."""


class Mode(StrEnum):
    FOLDER = "folder"
    """Der Ordner wird genau eine Website."""
    SUBFOLDERS = "subfolders"
    """Jeder Unterordner der ersten Ebene wird eine eigene Website."""


class Access(StrEnum):
    WEBCONFIG = "webconfig"
    """Lesegruppen als ``web.config`` mit IIS-URL-Autorisierung in jede Website schreiben."""
    NONE = "none"
    """Keine Zugriffsregeln erzeugen (z. B. Rechte per NTFS oder ein anderer Webserver)."""


SUBFOLDER = "{subfolder}"
GROUP_PATTERN = r"^[^,<>\"&]+$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ZensicalSettings(_Strict):
    defaults_file: Path | None = None
    """TOML-Datei mit Vorgaben für alle Websites (Abschnitt ``[project]`` wie zensical.toml)."""
    base_url: str | None = None
    """Adresse der IIS-Site; ``site_url`` einer Website ist ``base_url/slug/``."""
    mermaid_js: Path | None = None
    """Lokale ``mermaid.min.js``: Diagramme laden dann nichts aus dem Internet."""


class PublishSettings(_Strict):
    root: Path
    """Wurzel der IIS-Site, darunter je Website ein Ordner ``<slug>``."""
    releases_dir: str = "_releases"
    keep_releases: Annotated[int, Field(ge=1, le=50)] = 3
    """Wie viele frühere Versionen je Website für ein Rollback liegen bleiben."""
    access: Access = Access.WEBCONFIG


class RuntimeSettings(_Strict):
    work_dir: Path = Path("work")
    """Arbeitsordner für Kopie der Quelle und Build (wird bei jedem Lauf neu befüllt)."""
    state_dir: Path = Path("state")
    """Zustand (Fingerabdrücke) und Sperrdatei."""
    log_dir: Path = Path("logs")
    """Logdateien (JSON-Zeilen, täglich rotiert)."""


class PortalSettings(_Strict):
    database: Path
    """``portal.db`` des Portals: Bereiche, Aufträge, Zeitpläne, Verlauf."""
    preview_groups: tuple[Annotated[str, Field(pattern=GROUP_PATTERN)], ...] = ()
    """Gruppen, die jede Vorschau sehen dürfen (z. B. die Admins des Portals)."""


class Defaults(_Strict):
    ignore: tuple[str, ...] = DEFAULT_IGNORE
    """Datei- und Ordnernamen (``*``, ``?``), die nicht mitveröffentlicht werden."""
    max_delete_ratio: Annotated[float, Field(ge=0, le=1)] = 0.3
    delete_guard_min_files: Annotated[int, Field(ge=0)] = 10
    strict: bool = False
    """``true``: Warnungen von Zensical (z. B. tote Links) verhindern die Veröffentlichung."""


class SiteEntry(_Strict):
    name: Annotated[str, Field(min_length=1)]
    """Titel der Website (``site_name``)."""
    path: Path
    """Quellordner auf dem Fileserver."""
    mode: Mode = Mode.FOLDER
    slug: str | None = None
    """Ordner- und URL-Name der Website. Pflicht bei ``folder``; bei ``subfolders`` optional
    mit ``{subfolder}`` (Vorgabe: der Unterordnername, in Kleinbuchstaben)."""
    exclude: tuple[str, ...] = ()
    """Nur ``subfolders``: Unterordner, die keine Website werden (``*`` und ``?`` erlaubt)."""
    read_groups: tuple[Annotated[str, Field(pattern=GROUP_PATTERN)], ...] = ()
    """Gruppen mit Leserecht (z. B. ``FIRMA\\Wissen-Vertrieb-Lesen``); leer = alle
    angemeldeten Benutzer."""
    edit_groups: tuple[Annotated[str, Field(pattern=GROUP_PATTERN)], ...] = ()
    """Gruppen der Bearbeiter: dürfen die Vorschau sehen (und im Portal veröffentlichen)."""
    description: str | None = None
    ignore: tuple[str, ...] | None = None
    max_delete_ratio: Annotated[float, Field(ge=0, le=1)] | None = None
    delete_guard_min_files: Annotated[int, Field(ge=0)] | None = None
    strict: bool | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode is Mode.FOLDER:
            if self.slug is None:
                raise ValueError("slug fehlt (Pflicht im Modus folder)")
            if SUBFOLDER in self.name or SUBFOLDER in self.slug:
                raise ValueError("{subfolder} gibt es nur im Modus subfolders")
            if self.exclude:
                raise ValueError("exclude gibt es nur im Modus subfolders")
            check_slug(self.slug)
        else:
            if SUBFOLDER not in self.name:
                raise ValueError("name braucht {subfolder} im Modus subfolders")
            if self.slug is not None:
                if SUBFOLDER not in self.slug:
                    raise ValueError("slug braucht {subfolder} im Modus subfolders")
                check_slug(self.slug.replace(SUBFOLDER, "x"))
        return self

    def slug_template(self) -> str:
        return self.slug if self.slug is not None else SUBFOLDER


def check_slug(slug: str) -> None:
    if not re.match(SLUG_PATTERN, slug):
        raise ValueError(
            f"slug '{slug}': nur Kleinbuchstaben, Ziffern und '-', höchstens 64 Zeichen"
        )
    if slug in RESERVED_SLUGS:
        raise ValueError(f"slug '{slug}' ist reserviert")


class Config(_Strict):
    zensical: ZensicalSettings = ZensicalSettings()
    publish: PublishSettings
    runtime: RuntimeSettings = RuntimeSettings()
    defaults: Defaults = Defaults()
    portal: PortalSettings | None = None
    sites: tuple[SiteEntry, ...] = ()

    @model_validator(mode="after")
    def _check_sites(self) -> Self:
        seen_slugs: dict[str, str] = {}
        seen_names: set[str] = set()
        for site in self.sites:
            if site.slug is None or site.mode is Mode.SUBFOLDERS:
                continue
            if site.slug in seen_slugs:
                raise ValueError(
                    f"slug '{site.slug}' doppelt ('{seen_slugs[site.slug]}' und '{site.name}')"
                )
            seen_slugs[site.slug] = site.name
            if site.name.casefold() in seen_names:
                raise ValueError(f"name '{site.name}' doppelt")
            seen_names.add(site.name.casefold())
        for site in self.sites:
            if site.mode is Mode.SUBFOLDERS and site.name.casefold() in seen_names:
                raise ValueError(f"name '{site.name}' doppelt")
            seen_names.add(site.name.casefold())
        if self.publish.releases_dir in seen_slugs:
            raise ValueError(f"slug '{self.publish.releases_dir}' ist der Ordner für Versionen")
        paths = [(s.name, _norm(s.path)) for s in self.sites]
        for i, (name_a, path_a) in enumerate(paths):
            for name_b, path_b in paths[i + 1 :]:
                if _overlaps(path_a, path_b):
                    raise ValueError(
                        f"Quellordner von '{name_a}' und '{name_b}' überschneiden sich"
                    )
        return self

    def site_value(self, site: SiteEntry, field: str) -> Any:
        """Wert eines Eintrags, sonst die Vorgabe aus ``defaults``."""
        value = getattr(site, field)
        return getattr(self.defaults, field) if value is None else value


def _norm(path: Path) -> str:
    return str(path).replace("\\", "/").rstrip("/").casefold() + "/"


def _overlaps(a: str, b: str) -> bool:
    return a.startswith(b) or b.startswith(a)


def _resolve(base: Path, path: Path) -> Path:
    return path if path.is_absolute() or str(path).startswith("\\\\") else base / path


def _format_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(Datei)"
        msg = re.sub(r"^Value error, ", "", err["msg"])
        lines.append(f"  {loc}: {msg}")
    return "\n".join(lines)


def parse_config(data: object, base_dir: Path) -> Config:
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("Die Konfiguration muss ein YAML-Objekt (Schlüssel: Wert) sein.")
    try:
        config = Config.model_validate(data)
    except ValidationError as exc:
        raise ConfigError("Konfiguration fehlerhaft:\n" + _format_error(exc)) from exc
    defaults_file = config.zensical.defaults_file
    mermaid_js = config.zensical.mermaid_js
    return config.model_copy(
        update={
            "zensical": config.zensical.model_copy(
                update={
                    "defaults_file": _resolve(base_dir, defaults_file) if defaults_file else None,
                    "mermaid_js": _resolve(base_dir, mermaid_js) if mermaid_js else None,
                }
            ),
            "publish": config.publish.model_copy(
                update={"root": _resolve(base_dir, config.publish.root)}
            ),
            "runtime": RuntimeSettings(
                work_dir=_resolve(base_dir, config.runtime.work_dir),
                state_dir=_resolve(base_dir, config.runtime.state_dir),
                log_dir=_resolve(base_dir, config.runtime.log_dir),
            ),
            "portal": (
                config.portal.model_copy(
                    update={"database": _resolve(base_dir, config.portal.database)}
                )
                if config.portal
                else None
            ),
            "sites": tuple(
                s.model_copy(update={"path": _resolve(base_dir, s.path)}) for s in config.sites
            ),
        }
    )


def load_config(path: Path) -> Config:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"Konfiguration nicht gefunden: {path}") from exc
    except OSError as exc:
        raise ConfigError(f"Konfiguration nicht lesbar: {path} ({exc})") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Konfiguration ist kein gültiges YAML: {exc}") from exc
    return parse_config(data, path.parent.resolve())
